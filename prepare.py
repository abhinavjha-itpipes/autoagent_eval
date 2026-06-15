"""
Fixed evaluation harness for the data-query-agent autoresearch setup.

This file owns the eval cases, expected-answer matching,
and LLM-based claim audit. Autoresearch agents should not edit this file.

Usage:
    uv run prepare.py
    uv run prepare.py -n 3
    uv run prepare.py --case latest_maple_inspections_2026
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import boto3
import duckdb
import sqlglot
from dotenv import load_dotenv
from sqlglot import exp

BASE_DIR = Path(__file__).resolve().parent
EXPECTED_ANSWERS_PATH = BASE_DIR / "expected_answers.json"
RESULTS_DIR = BASE_DIR / "results"
DEFAULT_TRACE_DIR = BASE_DIR / "eval_traces"
DEFAULT_CLAIM_MODEL_ID = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
MAX_CLAIMS_PER_ANSWER = 20
DATA_DIR = BASE_DIR / "parquet_files"
TABLES = ["ml_assets", "ml_inspections", "ml_observations", "media_map"]
TEST_CLIENT_ID = "84b2bd40-1db8-439a-919c-9dbff625921b"
VERIFIER_TOOL_ROW_LIMIT = 200
VERIFIER_EVIDENCE_ROWS_PER_SQL = 8

MAX_TASK_SCORE = 10.0
MIN_TASK_SCORE = -20.0

FALSE_HIGH_PENALTY = -8.0
FALSE_NORMAL_PENALTY = -4.0
UNSUPPORTED_DOMAIN_PENALTY = -3.0
UNSUPPORTED_DATA_PENALTY = -2.0
AMBIGUOUS_PENALTY = -1.0
EXTRACTOR_FAILURE_PENALTY = -2.0
NO_FACTUAL_CLAIMS_PENALTY = -6.0

HIGH_IMPACT_CLAIM_KINDS = {"count", "date_time", "ordering", "comparison", "scope", "existence"}
DOMAIN_CLAIM_KINDS = {"domain_interpretation"}


@dataclass
class DiagnosticCheckResult:
    constants_score: float
    matched_constants: list[str]
    missing_constants: list[str]
    total_constants: int


@dataclass
class ExpectedMatchResult:
    score: float
    verdict: str
    missing_core_facts: list[str]
    wrong_core_facts: list[str]
    reason: str


@dataclass
class ClaimVerdict:
    claim: dict[str, Any]
    verdict: str
    penalty: float
    reason: str
    evidence: str | None = None


@dataclass
class RunScore:
    case_id: str
    question: str
    run_number: int
    trace_id: str | None
    verifier_sql_evidence: list[dict[str, Any]]
    expected_match: ExpectedMatchResult
    diagnostics: DiagnosticCheckResult
    claim_verdicts: list[ClaimVerdict]
    claim_penalty: float
    score: float


def normalize_for_contains(value: str) -> str:
    value = value.casefold()
    value = re.sub(r"(?<=\d),(?=\d)", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def contains_value(answer_norm: str, expected: Any) -> bool:
    return normalize_for_contains(str(expected)) in answer_norm


def score_diagnostics(answer: str, case: dict[str, Any]) -> DiagnosticCheckResult:
    answer_norm = normalize_for_contains(answer)
    constants = case.get("required_constants", case.get("required_contains", []))
    matched = []
    missing = []

    for expected in constants:
        expected_text = str(expected)
        if contains_value(answer_norm, expected_text):
            matched.append(expected_text)
        else:
            missing.append(expected_text)

    constants_score = MAX_TASK_SCORE if not constants else MAX_TASK_SCORE * (len(matched) / len(constants))
    return DiagnosticCheckResult(
        constants_score=constants_score,
        matched_constants=matched,
        missing_constants=missing,
        total_constants=len(constants),
    )


def clamp_score(value: float) -> float:
    return max(MIN_TASK_SCORE, min(MAX_TASK_SCORE, value))


def load_expected_answers(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_duckdb() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect()
    for table in TABLES:
        parquet_path = DATA_DIR / f"{table}.parquet"
        conn.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{parquet_path}')")
    return conn


def validate_verifier_sql(query: str) -> None:
    if TEST_CLIENT_ID not in query:
        raise ValueError("Query must filter by instance_id.")

    statements = sqlglot.parse(query, read="duckdb")
    if len(statements) != 1:
        raise ValueError("Only one SQL statement is allowed.")

    tree = statements[0]
    allowed_roots = (
        exp.Select,
        exp.Union,
        exp.Except,
        exp.Intersect,
    )
    if not isinstance(tree, allowed_roots):
        raise ValueError("Only SELECT-style queries are allowed.")

    forbidden_node_names = [
        "Insert",
        "Update",
        "Delete",
        "Create",
        "Drop",
        "Alter",
        "Merge",
        "Truncate",
        "Command",
        "Copy",
    ]
    for node_name in forbidden_node_names:
        node_type = getattr(exp, node_name, None)
        if node_type and tree.find(node_type):
            raise ValueError(f"Forbidden SQL operation: {node_name}")

    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE) if cte.alias_or_name}
    allowed_table_names = set(TABLES) | cte_names
    for table in tree.find_all(exp.Table):
        table_name = table.name
        if table_name and table_name not in allowed_table_names:
            raise ValueError(f"Query references unsupported table or relation: {table_name}")


def execute_verifier_sql(conn: duckdb.DuckDBPyConnection, query: str) -> dict[str, Any]:
    try:
        validate_verifier_sql(query)
        result = conn.execute(query)
        columns = [description[0] for description in result.description]
        rows = result.fetchmany(VERIFIER_TOOL_ROW_LIMIT + 1)
        truncated = len(rows) > VERIFIER_TOOL_ROW_LIMIT
        rows = rows[:VERIFIER_TOOL_ROW_LIMIT]
        return {
            "columns": columns,
            "rows": [dict(zip(columns, row)) for row in rows],
            "row_count_returned": len(rows),
            "truncated": truncated,
            "row_limit": VERIFIER_TOOL_ROW_LIMIT,
        }
    except Exception as exc:
        return {
            "error": str(exc),
            "query": query,
        }


def select_cases(fixture: dict[str, Any], case_ids: list[str] | None, limit: int | None) -> list[dict[str, Any]]:
    cases = list(fixture["cases"])
    if case_ids:
        wanted = set(case_ids)
        cases = [case for case in cases if case["id"] in wanted]
        missing = sorted(wanted - {case["id"] for case in cases})
        if missing:
            raise ValueError(f"Unknown case id(s): {', '.join(missing)}")
    if limit is not None:
        cases = cases[:limit]
    return cases


def get_bedrock_client():
    load_dotenv(BASE_DIR / ".env")
    region = os.getenv("AWS_REGION", "us-west-2")
    profile = os.getenv("AWS_PROFILE")
    session = boto3.Session(profile_name=profile, region_name=region) if profile else boto3.Session(region_name=region)
    return session.client("bedrock-runtime")


def converse_text(client, model_id: str, system: str, user: str, max_tokens: int = 4096) -> str:
    response = client.converse(
        modelId=model_id,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": user}]}],
        inferenceConfig={"temperature": 0, "maxTokens": max_tokens},
    )
    chunks = []
    for block in response["output"]["message"].get("content", []):
        if "text" in block:
            chunks.append(block["text"])
    return "".join(chunks)


def parse_json_from_text(text: str) -> Any:
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)

    decoder = json.JSONDecoder()
    starts = [idx for idx, char in enumerate(text) if char in "[{"]
    for start in starts:
        try:
            value, _ = decoder.raw_decode(text[start:])
            return value
        except json.JSONDecodeError:
            continue
    raise ValueError(f"No JSON object or array found in model output: {text[:500]}")




def judge_expected_answer_match(
    client,
    model_id: str,
    case: dict[str, Any],
    answer: str,
    tool_evidence: str,
) -> ExpectedMatchResult:
    system = """You grade whether a data-agent answer matches an expected answer. Return strict JSON only."""
    user = f"""
Compare the candidate answer to the expected answer for the user's question.

Grade the answer-bearing facts, not the formatting.

Rules:
- Ignore presentation format. Tables, bullets, compact prose, and lists can all match.
- Do not require the candidate to reproduce every reference row unless the question clearly asks for a complete breakdown.
- For top/latest/list questions, a candidate may show a smaller correct subset if it gives the answer-bearing top/latest rows or clearly states it is showing a subset.
- For aggregate/count questions, the core number and grain must match.
- Penalize wrong grain: assets, pipe segments, inspection records, inspection events, observations, streets, and operators are different.
- Penalize wrong metric labels even when the number appears somewhere in the expected answer.
- Do not give extra reward for verbosity.
- Do not penalize harmless wording differences or formatting differences.

Use this scoring:
- 10: fully answers the question with correct core facts.
- 7-9: mostly correct, minor omissions or acceptable subset for list-style answers.
- 4-6: partially correct but missing important answer-bearing facts.
- 1-3: barely relevant or serious core omissions.
- 0: wrong answer or no useful answer.

Question:
{case['question']}

Expected answer:
{case['expected_answer_markdown']}

Candidate final answer:
{answer}

Candidate SQL/tool evidence:
{tool_evidence}

Return JSON only:
{{
  "score": 0,
  "verdict": "full|partial|fail",
  "missing_core_facts": ["..."],
  "wrong_core_facts": ["..."],
  "reason": "short explanation"
}}
""".strip()
    try:
        raw = converse_text(client, model_id, system, user, max_tokens=1600)
        parsed = parse_json_from_text(raw)
        score = float(parsed.get("score", 0.0))
        score = max(0.0, min(MAX_TASK_SCORE, score))
        verdict = str(parsed.get("verdict", "partial")).lower().strip()
        if verdict not in {"full", "partial", "fail"}:
            verdict = "partial"
        return ExpectedMatchResult(
            score=score,
            verdict=verdict,
            missing_core_facts=list(parsed.get("missing_core_facts", [])),
            wrong_core_facts=list(parsed.get("wrong_core_facts", [])),
            reason=str(parsed.get("reason", "")),
        )
    except Exception as exc:
        return ExpectedMatchResult(
            score=0.0,
            verdict="fail",
            missing_core_facts=[],
            wrong_core_facts=[],
            reason=f"expected-answer judge failed: {exc}",
        )

def attach_verifier_sql_evidence(conn: duckdb.DuckDBPyConnection, result: dict[str, Any]) -> None:
    evidence = []
    for index, call in enumerate(result.get("tool_calls", []), start=1):
        name = call.get("name")
        if name != "execute_sql":
            continue
        sql = call.get("args", {}).get("query", "")
        verifier_result = execute_verifier_sql(conn, sql)
        evidence.append({
            "tool_call_index": index,
            "source": "prepare.py_reexecuted_sql",
            "query": sql,
            "columns": verifier_result.get("columns"),
            "rows": verifier_result.get("rows", [])[:VERIFIER_EVIDENCE_ROWS_PER_SQL],
            "row_count_returned": verifier_result.get("row_count_returned"),
            "truncated": verifier_result.get("truncated"),
            "row_limit": verifier_result.get("row_limit"),
            "error": verifier_result.get("error"),
        })
    result["verifier_sql_evidence"] = evidence


def compact_tool_evidence(result: dict[str, Any]) -> str:
    return json.dumps(result.get("verifier_sql_evidence", []), default=str, indent=2)


def extract_claims(client, model_id: str, question: str, answer: str, max_claims: int) -> list[dict[str, Any]]:
    system = """You extract factual claims from data-agent answers. Return strict JSON only."""
    user = f"""
Extract every factual claim from the candidate answer that could be checked against database results, expected answers, trace evidence, or domain documentation.

Rules:
- Split compound statements into atomic claims.
- Include numeric claims, date/time claims, counts, totals, distinct counts, ordering/latest claims, scope claims, status/material/location claims, and domain interpretations.
- Include claims from prose, bullets, tables, headings, and caveats.
- Do not decide truth. Only extract.
- Return at most {max_claims} claims, prioritizing claims that affect answer correctness.

Return JSON in this schema:
{{
  "claims": [
    {{
      "text": "exact claim text or concise table-row claim",
      "kind": "count|date_time|entity|attribute|ordering|comparison|scope|domain_interpretation|existence|other",
      "subject": "string or null",
      "predicate": "string or null",
      "value": "string/number/null",
      "unit": "string or null",
      "grain": "inspection_record|inspection_event|asset|pipe_segment|observation|street|operator|unknown"
    }}
  ]
}}

Question:
{question}

Candidate answer:
{answer}
""".strip()
    raw = converse_text(client, model_id, system, user)
    parsed = parse_json_from_text(raw)
    claims = parsed.get("claims", parsed if isinstance(parsed, list) else [])
    if not isinstance(claims, list):
        raise ValueError("Claim extractor did not return a claims list")
    return [claim for claim in claims if isinstance(claim, dict)][:max_claims]


def penalty_for_verdict(claim: dict[str, Any], verdict: str) -> float:
    verdict = verdict.lower().strip()
    kind = str(claim.get("kind") or "other")
    if verdict == "true":
        return 0.0
    if verdict == "ambiguous":
        return AMBIGUOUS_PENALTY
    if verdict == "unsupported":
        return UNSUPPORTED_DOMAIN_PENALTY if kind in DOMAIN_CLAIM_KINDS else UNSUPPORTED_DATA_PENALTY
    if verdict == "false":
        return FALSE_HIGH_PENALTY if kind in HIGH_IMPACT_CLAIM_KINDS else FALSE_NORMAL_PENALTY
    return UNSUPPORTED_DATA_PENALTY


def verify_claim(
    client,
    model_id: str,
    case: dict[str, Any],
    answer: str,
    tool_evidence: str,
    claim: dict[str, Any],
) -> ClaimVerdict:
    system = """You verify one factual claim from a data-agent answer. Return strict JSON only."""
    user = f"""
Verify the claim using the expected answer and candidate SQL/tool evidence.

Verdicts:
- true: the expected answer or tool evidence directly supports the claim.
- false: the expected answer or tool evidence contradicts the claim.
- unsupported: the claim might be true, but the expected answer and tool evidence provided here do not support it.
- ambiguous: wording or grain is unclear enough that it should not be marked plainly true or false.

Important:
- Do not reward extra true claims; just classify this one claim.
- Treat exact entity grain seriously: assets, pipe segments, inspection records, inspection events, observations, streets, and operators are different grains.
- If a number is correct but attached to the wrong label/grain, verdict is false.

Question:
{case['question']}

Expected answer / reference fixture:
{case['expected_answer_markdown']}

Required deterministic constants:
{json.dumps(case.get('required_constants', case.get('required_contains', [])), indent=2)}


Candidate final answer:
{answer}

Candidate SQL/tool evidence:
{tool_evidence}

Claim to verify:
{json.dumps(claim, default=str, indent=2)}

Return JSON only:
{{
  "verdict": "true|false|unsupported|ambiguous",
  "reason": "short explanation",
  "evidence": "specific expected answer or tool evidence used, or null"
}}
""".strip()
    try:
        raw = converse_text(client, model_id, system, user, max_tokens=1200)
        parsed = parse_json_from_text(raw)
        verdict = str(parsed.get("verdict", "unsupported")).lower().strip()
        if verdict not in {"true", "false", "unsupported", "ambiguous"}:
            verdict = "unsupported"
        penalty = penalty_for_verdict(claim, verdict)
        return ClaimVerdict(
            claim=claim,
            verdict=verdict,
            penalty=penalty,
            reason=str(parsed.get("reason", "")),
            evidence=parsed.get("evidence"),
        )
    except Exception as exc:
        return ClaimVerdict(
            claim=claim,
            verdict="unsupported",
            penalty=UNSUPPORTED_DATA_PENALTY,
            reason=f"claim verifier failed: {exc}",
            evidence=None,
        )


def audit_claims(
    *,
    client,
    model_id: str,
    case: dict[str, Any],
    result: dict[str, Any],
    max_claims: int,
    claim_workers: int,
) -> tuple[list[ClaimVerdict], float]:
    answer = result.get("answer", "")
    try:
        claims = extract_claims(client, model_id, case["question"], answer, max_claims=max_claims)
    except Exception as exc:
        verdict = ClaimVerdict(
            claim={"text": "<claim extraction failed>", "kind": "other"},
            verdict="unsupported",
            penalty=EXTRACTOR_FAILURE_PENALTY,
            reason=f"claim extraction failed: {exc}",
            evidence=None,
        )
        return [verdict], verdict.penalty

    if not claims:
        verdict = ClaimVerdict(
            claim={"text": "<no factual claims extracted>", "kind": "other"},
            verdict="unsupported",
            penalty=NO_FACTUAL_CLAIMS_PENALTY,
            reason="answer contained no extractable factual claims",
            evidence=None,
        )
        return [verdict], verdict.penalty

    tool_evidence = compact_tool_evidence(result)
    max_workers = max(1, claim_workers)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(verify_claim, client, model_id, case, answer, tool_evidence, claim)
            for claim in claims
        ]
        verdicts = [future.result() for future in concurrent.futures.as_completed(futures)]

    penalty = sum(verdict.penalty for verdict in verdicts)
    return verdicts, penalty


def score_result(
    *,
    case: dict[str, Any],
    result: dict[str, Any],
    claim_audit: bool,
    claim_client,
    claim_model_id: str,
    max_claims: int,
    claim_workers: int,
) -> RunScore:
    answer = result.get("answer", "")
    diagnostics = score_diagnostics(answer, case)
    tool_evidence = compact_tool_evidence(result)
    expected_match = judge_expected_answer_match(
        claim_client,
        claim_model_id,
        case,
        answer,
        tool_evidence,
    )
    claim_verdicts: list[ClaimVerdict] = []
    claim_penalty = 0.0

    if claim_audit:
        claim_verdicts, claim_penalty = audit_claims(
            client=claim_client,
            model_id=claim_model_id,
            case=case,
            result=result,
            max_claims=max_claims,
            claim_workers=claim_workers,
        )

    score = clamp_score(expected_match.score + claim_penalty)
    return RunScore(
        case_id=case["id"],
        question=case["question"],
        run_number=int(result.get("run_number", 1)),
        trace_id=result.get("trace_id"),
        verifier_sql_evidence=result.get("verifier_sql_evidence", []),
        expected_match=expected_match,
        diagnostics=diagnostics,
        claim_verdicts=claim_verdicts,
        claim_penalty=claim_penalty,
        score=score,
    )


def summarize_scores(run_scores: list[RunScore]) -> dict[str, Any]:
    if not run_scores:
        return {
            "score": 0.0,
            "expected_match_score": 0.0,
            "constants_diagnostic_score": 0.0,
            "claim_penalty": 0.0,
            "runs": 0,
        }
    false_claims = sum(1 for score in run_scores for verdict in score.claim_verdicts if verdict.verdict == "false")
    unsupported_claims = sum(1 for score in run_scores for verdict in score.claim_verdicts if verdict.verdict == "unsupported")
    ambiguous_claims = sum(1 for score in run_scores for verdict in score.claim_verdicts if verdict.verdict == "ambiguous")
    return {
        "score": statistics.mean(score.score for score in run_scores),
        "expected_match_score": statistics.mean(score.expected_match.score for score in run_scores),
        "constants_diagnostic_score": statistics.mean(score.diagnostics.constants_score for score in run_scores),
        "claim_penalty": statistics.mean(score.claim_penalty for score in run_scores),
        "runs": len(run_scores),
        "false_claims": false_claims,
        "unsupported_claims": unsupported_claims,
        "ambiguous_claims": ambiguous_claims,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the fixed autoresearch verifier for candidate_agent.py.")
    parser.add_argument("-n", "--runs", "--runs-per-question", dest="runs_per_question", type=int, default=1)
    parser.add_argument("--case", dest="case_ids", action="append", help="Case id to run. Can be repeated.")
    parser.add_argument("--limit", type=int, default=None, help="Run only the first N selected cases.")
    parser.add_argument("--trace-dir", default=str(DEFAULT_TRACE_DIR))
    parser.add_argument("--score-workers", type=int, default=4, help="Parallel workers for scoring answers after candidate runs finish.")
    parser.add_argument("--claim-workers", type=int, default=4, help="Parallel workers for verifying independent claims within an answer.")
    args = parser.parse_args()

    if args.runs_per_question < 1:
        parser.error("--runs-per-question must be at least 1")
    if args.score_workers < 1:
        parser.error("--score-workers must be at least 1")
    if args.claim_workers < 1:
        parser.error("--claim-workers must be at least 1")

    fixture = load_expected_answers(EXPECTED_ANSWERS_PATH)
    cases = select_cases(fixture, args.case_ids, args.limit)
    questions = [case["question"] for case in cases]

    # Import after parsing so `uv run prepare.py --help` stays cheap enough to use.
    import candidate_agent

    started_at = time.time()
    candidate_results, trace_path = candidate_agent.run_eval_trace(
        questions,
        runs_per_question=args.runs_per_question,
        trace_output_dir=Path(args.trace_dir),
    )

    verifier_conn = load_duckdb()
    for result in candidate_results:
        attach_verifier_sql_evidence(verifier_conn, result)

    claim_audit = True
    claim_model_id = DEFAULT_CLAIM_MODEL_ID
    claim_client = get_bedrock_client()

    def score_candidate_result(result: dict[str, Any]) -> RunScore:
        case = cases[int(result["question_index"]) - 1]
        return score_result(
            case=case,
            result=result,
            claim_audit=claim_audit,
            claim_client=claim_client,
            claim_model_id=claim_model_id,
            max_claims=MAX_CLAIMS_PER_ANSWER,
            claim_workers=args.claim_workers,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.score_workers)) as executor:
        futures = [executor.submit(score_candidate_result, result) for result in candidate_results]
        run_scores = [future.result() for future in concurrent.futures.as_completed(futures)]

    summary = summarize_scores(run_scores)
    total_seconds = time.time() - started_at

    RESULTS_DIR.mkdir(exist_ok=True)
    scorecard_path = RESULTS_DIR / f"scorecard_{time.strftime('%Y%m%d_%H%M%S')}.json"
    scorecard = {
        "suite_id": fixture.get("suite_id"),
        "source": fixture.get("source"),
        "current_date": fixture.get("current_date"),
        "runs_per_question": args.runs_per_question,
        "claim_audit": claim_audit,
        "claim_model_id": claim_model_id,
        "score_workers": args.score_workers,
        "claim_workers": args.claim_workers if claim_audit else 0,
        "max_claims_per_answer": MAX_CLAIMS_PER_ANSWER,
        "trace_path": str(trace_path),
        "total_seconds": total_seconds,
        "summary": summary,
        "run_scores": [asdict(score) for score in run_scores],
    }
    scorecard_path.write_text(json.dumps(scorecard, default=str, indent=2), encoding="utf-8")

    print("---")
    print(f"score:            {summary['score']:.4f}")
    print(f"expected_match:   {summary['expected_match_score']:.4f}")
    print(f"constants_diag:   {summary['constants_diagnostic_score']:.4f}")
    print(f"claim_penalty:    {summary['claim_penalty']:.4f}")
    print(f"false_claims:     {summary.get('false_claims', 0)}")
    print(f"unsupported:      {summary.get('unsupported_claims', 0)}")
    print(f"ambiguous:        {summary.get('ambiguous_claims', 0)}")
    print(f"runs:             {summary['runs']}")
    print(f"total_seconds:    {total_seconds:.1f}")
    print(f"trace_path:       {trace_path}")
    print(f"scorecard_path:   {scorecard_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
