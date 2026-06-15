# Data Query Agent Autoresearch

Isolated scaffold for turning the notebook agent into an autoresearch-style setup.

## Current contents

- `candidate_agent.py` is the script version of `agent_v2.ipynb` and is the future mutable candidate file.
- `prepare.py` is the fixed verifier harness for autoresearch runs.
- `expected_answers.json` is the fixed expected-answer fixture derived from `answers.md` and the screenshot answers.
- `program.md` is the first autoresearch operating protocol.
- `parquet_files/` is a local copied data snapshot used by DuckDB.
- `domain_knowledge.md` is copied locally so the candidate does not depend on the original repo.
- `pyproject.toml`, `uv.lock`, and `.python-version` mirror the current project environment.

## Setup

```bash
UV_CACHE_DIR=.uv-cache uv sync --frozen
```

AWS credentials still need to be available through the normal AWS credential chain or a local `.env`.

Optional `.env` values:

```bash
AWS_REGION=us-west-2
AWS_PROFILE=your-profile-name
```

For unattended autoresearch runs, start Codex from this isolated repo with git-write, GitHub push, and network access. `workspace-write` with `--ask-for-approval never` can block `.git`, `uv`, and Bedrock with no chance to recover.

```bash
cd ~/Desktop/Data-query-agent-autoresearch
codex --sandbox danger-full-access --ask-for-approval never
```

The experiment protocol publishes the fresh `autoresearch-<tag>` branch to `origin` immediately, then pushes only candidate commits that survive the keep/discard checks.

## Traces

`candidate_agent.py` uses the same combined Markdown trace style as `agent_v2.ipynb`. Each CLI invocation writes one `eval_traces/eval_trace_YYYYMMDD_HHMMSS.md` file containing the run header, model list, question list, metadata table, answer, and captured trace for every question/run.


## Verifier

Run the fixed verifier against all expected-answer cases:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py
```

Run repeated stochastic trials per question:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py -n 3
```

Run one targeted case while debugging:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case latest_maple_inspections_2026
```

`prepare.py` prints a parseable summary and writes a JSON scorecard under `results/`. The primary score is an LLM expected-answer match against `expected_answer_markdown`; `required_constants` are retained only as diagnostics, and independent factual claims are verified in parallel as penalties. Official scoring always uses the fixed expected-answer fixture and claim audit. Candidate SQL is re-run by `prepare.py`, so verifier evidence comes from the fixed harness rather than candidate-produced tool-result payloads.

## Run

```bash
UV_CACHE_DIR=.uv-cache uv run candidate_agent.py "How many mainline assets do I have?"
```

Run multiple questions by passing each question as a separate quoted argument:

```bash
UV_CACHE_DIR=.uv-cache uv run candidate_agent.py \
  "How many mainline assets do I have?" \
  "What are the latest inspections on Maple - 10th to 13th in 2026?" \
  "Which mainline assets had deposit observations in the last year?"
```
Repeat each question multiple times with `-n` / `--runs`:

```bash
UV_CACHE_DIR=.uv-cache uv run candidate_agent.py -n 3 \
  "What are the latest inspections on Maple - 10th to 13th in 2026?"
```
