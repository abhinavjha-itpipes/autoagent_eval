# %% Cell 1 — Config
# ============================================================
# Local dev version — DuckDB + AWS Bedrock (no Athena/Glue required)
# Requires: pip install duckdb boto3
# AWS credentials must be configured (aws configure or IAM role)
# IAM permissions needed: bedrock:InvokeModel only
#
#  drop these three files into ./data/
#   ml_assets.parquet
#   ml_inspections.parquet
#   ml_observations.parquet
# Rows must be fake/anonymized but schema must match transformed_prod exactly.
# All three tables need an instance_id column; use TEST_CLIENT_ID below as the value.
#
# To compare models for eval, change BEDROCK_MODEL_ID and re-run.
# ============================================================
import duckdb
import boto3
import argparse
import contextlib
import io
import json
import os
import signal
import threading
from dotenv import load_dotenv
import sqlglot
from sqlglot import exp
from pathlib import Path
import re
import traceback
import difflib
from functools import lru_cache
import time
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent

AWS_REGION      = "us-west-2"
TEST_CLIENT_ID  = "84b2bd40-1db8-439a-919c-9dbff625921b"

# Swap this to compare models during eval (Week 8)
#   Claude 3.5 Sonnet:  "us.anthropic.claude-3-5-sonnet-20241022-v2:0"
#   Claude 3 Haiku:     "us.anthropic.claude-3-haiku-20240307-v1:0"
BEDROCK_MODEL_ID = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"

DATA_DIR = BASE_DIR / "parquet_files"
TABLES = ["ml_assets", "ml_inspections", "ml_observations", "media_map"]

MAX_TOOL_ROWS = 200
AGENT_RUN_TIMEOUT_SECONDS = 7 * 60

DOMAIN_KNOWLEDGE_PATH = BASE_DIR / "domain_knowledge.md"
HEADING_RE = re.compile(r"^(#{2,4})\s+(.+?)\s*$", re.MULTILINE)

con = duckdb.connect()
for table in TABLES:
    parquet_path = DATA_DIR / f"{table}.parquet"
    con.execute(
        f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{parquet_path}')"
    )

print("DuckDB connected. Tables registered:")
for t in TABLES:
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {t}: {n:,} rows")

load_dotenv(BASE_DIR / ".env")
AWS_REGION = os.getenv("AWS_REGION", AWS_REGION)
AWS_PROFILE = os.getenv("AWS_PROFILE")

session = boto3.Session(profile_name=AWS_PROFILE, region_name=AWS_REGION) if AWS_PROFILE else boto3.Session(region_name=AWS_REGION)
bedrock = session.client("bedrock-runtime")
print("\nBedrock client ready.")

# %% Cell 3 — Step 2: Schema lookup (no AI)
# Proves: DESCRIBE works and we can see what Claude will receive
# ============================================================

def get_schema(table_names: list[str]) -> dict:
    if not table_names:
        return {"error": "Request at least one table in table_names."}

    schemas = []
    not_found = []

    for table_name in table_names:
        if table_name not in TABLES:
            not_found.append({
                "requested": table_name,
                "available_tables": TABLES,
            })
            continue

        rows = con.execute(f"DESCRIBE {table_name}").fetchall()
        schemas.append({
            "table": table_name,
            "columns": [{"name": r[0], "type": r[1]} for r in rows],
        })

    return {
        "schemas": schemas,
        "not_found": not_found,
    }

def normalize_heading(value: str) -> str:
    return (
        value.strip()
        .strip("`")
        .replace("\\_", "_")
        .lower()
    )

def heading_block(markdown: str, headings: list[dict], index: int) -> str:
    level = headings[index]["level"]
    start = headings[index]["start"]
    end = len(markdown)

    for next_heading in headings[index + 1:]:
        if next_heading["level"] <= level:
            end = next_heading["start"]
            break

    return markdown[start:end].strip()

@lru_cache(maxsize=1)
def load_domain_index() -> dict:
    markdown = DOMAIN_KNOWLEDGE_PATH.read_text()

    headings = []
    for match in HEADING_RE.finditer(markdown):
        headings.append({
            "level": len(match.group(1)),
            "title": match.group(2).strip(),
            "key": normalize_heading(match.group(2)),
            "start": match.start(),
        })

    sections = {}
    tables = {}
    columns = {}

    current_h2 = None
    current_h3 = None

    for index, heading in enumerate(headings):
        if heading["level"] == 2:
            current_h2 = heading["key"]
            current_h3 = None
            sections[heading["key"]] = heading_block(markdown, headings, index)

        elif heading["level"] == 3:
            if current_h2 == "column_definitions_and_value_meanings":
                current_h3 = heading["key"]
                tables[current_h3] = heading_block(markdown, headings, index)
                columns.setdefault(current_h3, {})
            else:
                current_h3 = None

        elif heading["level"] == 4:
            if current_h2 == "column_definitions_and_value_meanings" and current_h3:
                columns.setdefault(current_h3, {})
                columns[current_h3][heading["key"]] = heading_block(markdown, headings, index)

    return {
        "sections": sections,
        "tables": tables,
        "columns": columns,
    }

def closest_matches(value: str, candidates: list[str]) -> list[str]:
    return difflib.get_close_matches(
        normalize_heading(value),
        candidates,
        n=5,
        cutoff=0.55,
    )

def get_domain_context(
    section_ids: list[str] | None = None,
    table_names: list[str] | None = None,
    column_refs: list[dict] | None = None,
) -> dict:
    section_ids = section_ids or []
    table_names = table_names or []
    column_refs = column_refs or []

    if not section_ids and not table_names and not column_refs:
        return {
            "error": "Request at least one of section_ids, table_names, or column_refs."
        }

    index = load_domain_index()
    chunks = []
    not_found = []

    for section_id in section_ids:
        key = normalize_heading(section_id)
        if key in index["sections"]:
            chunks.append(f"From: {key}\n\n{index['sections'][key]}")
        else:
            not_found.append({
                "type": "section",
                "requested": section_id,
                "suggestions": closest_matches(section_id, list(index["sections"].keys())),
            })

    for table_name in table_names:
        table_key = normalize_heading(table_name)
        if table_key in index["tables"]:
            chunks.append(
                f"From: column_definitions_and_value_meanings > {table_key}\n\n"
                f"{index['tables'][table_key]}"
            )
        else:
            not_found.append({
                "type": "table",
                "requested": table_name,
                "suggestions": closest_matches(table_name, list(index["tables"].keys())),
            })

    for ref in column_refs:
        table = ref.get("table", "")
        table_key = normalize_heading(table)
        requested_columns = ref.get("columns", [])

        if table_key not in index["columns"]:
            not_found.append({
                "type": "table",
                "requested": table,
                "suggestions": closest_matches(table, list(index["columns"].keys())),
            })
            continue

        available_columns = index["columns"][table_key]

        for column in requested_columns:
            column_key = normalize_heading(column)
            if column_key in available_columns:
                chunks.append(
                    f"From: column_definitions_and_value_meanings > {table_key} > {column_key}\n\n"
                    f"{available_columns[column_key]}"
                )
            else:
                not_found.append({
                    "type": "column",
                    "requested": f"{table}.{column}",
                    "suggestions": [
                        f"{table_key}.{candidate}"
                        for candidate in closest_matches(column, list(available_columns.keys()))
                    ],
                })

    return {
        "context": "\n\n---\n\n".join(chunks),
        "not_found": not_found,
    }

def validate_read_only_sql(query: str) -> None:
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
        

def execute_sql(query: str) -> dict:
    if TEST_CLIENT_ID not in query:
        return {"error": "Query must filter by instance_id.", "query": query}

    try:
        validate_read_only_sql(query)
    except Exception as e:
        return {
            "error": str(e),
            "query": query,
        }

    try:
        result = con.execute(query)
        columns = [d[0] for d in result.description]

        rows = result.fetchmany(MAX_TOOL_ROWS + 1)
        truncated = len(rows) > MAX_TOOL_ROWS
        rows = rows[:MAX_TOOL_ROWS]

        output = {
            "columns": columns,
            "rows": [dict(zip(columns, row)) for row in rows],
            "row_count_returned": len(rows),
            "truncated": truncated,
            "row_limit": MAX_TOOL_ROWS,
        }

        if truncated:
            output["message"] = (
                f"Result truncated to {MAX_TOOL_ROWS} rows. "
                "Do not treat row_count_returned as the total number of matching rows. "
                "If the total count matters, run a COUNT(*) aggregate query."
            )

        return output

    except Exception as e:
        return {
            "error": str(e),
            "query": query,
        }
    
RATIONALE_SCHEMA = {
      "type": "object",
      "description": (
          "Brief visible audit metadata for this tool call. "
          "This is not hidden chain-of-thought; keep it concise and grounded."
      ),
      "properties": {
          "why_this_tool": {
              "type": "string",
              "description": "Why this specific tool is needed now.",
          },
          "grounding": {
              "type": "string",
              "description": (
                  "The source of truth or evidence grounding this tool call or planned SQL choice. "
                  "State what tells you to go about it this way, such as the user wording, system prompt, "
                  "tool description, schema returned earlier, domain context, inspected SQL values, "
                  "or a prior SQL result. If it is a guess, say it is an unverified inference."
              ),
          },
          "expected_result": {
              "type": "string",
              "description": "What result this tool call is expected to return.",
          },
          "assumptions": {
              "type": "array",
              "items": {"type": "string"},
              "description": "Assumptions that could make the tool call or later SQL wrong if false.",
          },
      },
      "required": [
          "why_this_tool",
          "grounding",
          "expected_result",
          "assumptions",
      ],
  }
# Bedrock Converse API tool format
TOOLS = [
    {
        "toolSpec": {
            "name": "get_schema",
            "description": (
                "Get column names and types for one or more tables. "
                "Call this before writing SQL for every table used in the query. "
                "Batch table_names when the current question already makes multiple tables relevant, "
                "such as joins between assets, inspections, observations, or media. "
                "Request only the tables needed for the next SQL query; do not include unrelated tables. "
                "If later schema, domain context, or SQL results reveal another needed table, call get_schema again for that table."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "rationale": RATIONALE_SCHEMA,
                        "table_names": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": [
                                    "ml_assets",
                                    "ml_inspections",
                                    "ml_observations",
                                    "media_map",
                                ],
                            },
                            "minItems": 1,
                            "uniqueItems": True,
                            "description": "One or more tables to inspect.",
                        }
                    },
                    "required": ["rationale", "table_names"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "execute_sql",
            "description": (
                f"Run one read-only DuckDB query and return rows. "
                f"The query must be a single SELECT-style query. Queries that start with WITH are allowed when they define temporary named subqueries used by a final SELECT. "
                f"Use this tool both for final answer queries and for exploratory data inspection queries, such as checking distinct values, grouped counts, minimum or maximum dates, and sample rows. "
                f"When a user term could match multiple columns or values, inspect the relevant column values first instead of guessing. "
                f"Always include WHERE instance_id = '{TEST_CLIENT_ID}' to scope to this client. "
                f"Results may be truncated to {MAX_TOOL_ROWS} rows. If the total number of matching rows matters, run a COUNT(*) or other aggregate query instead of inferring totals from returned rows. "
                f"Use DuckDB date syntax: CURRENT_DATE - INTERVAL '1 year', not DATE_SUB or DATE_ADD."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "rationale": RATIONALE_SCHEMA,
                        "query": {
                            "type": "string",
                            "description": (
                                "One read-only DuckDB SELECT-style query. "
                                "Queries that start with WITH are allowed when they define temporary named subqueries used by a final SELECT."
                            ),
                        }
                    },
                    "required": ["rationale", "query"],
                }
            },
        }
    },
    {
      "toolSpec": {
          "name": "get_domain_context",
          "description": (
              "Retrieve exact Markdown context from domain_knowledge.md. "
              "The document has two top-level sections: "
              "assets_inspections_observations_fundamentals for core domain concepts and relationships, "
              "and column_definitions_and_value_meanings for table and column documentation. "
              "The column definitions section is organized as tables, then columns: "
              "ml_assets, ml_inspections, and ml_observations each contain column-level blocks. "
              "Use get_schema first when you need to identify which columns exist, then call this tool "
              "with targeted column_refs for the smallest relevant set of column definitions. "
              "Batch domain context when possible. After get_schema identifies relevant columns, make one "
              "get_domain_context request containing all domain targets already needed for the next SQL query, "
              "including both section_ids and column_refs when both are relevant. "
              "Do not call get_domain_context once for a fundamentals section and then immediately call it again "
              "for column definitions that were already visible from schema. "
              "Split calls only when a prior schema, domain-context, or SQL result reveals a new column, "
              "value meaning, or domain concept that was not known before the previous get_domain_context call. "
              "Avoid requesting entire sections or full table documentation unless the question requires broad context."
          ),
          "inputSchema": {
              "json": {
                  "type": "object",
                  "properties": {
                      "rationale": RATIONALE_SCHEMA,
                      "section_ids": {
                          "type": "array",
                          "items": {
                              "type": "string",
                              "enum": [
                                  "assets_inspections_observations_fundamentals",
                                  "column_definitions_and_value_meanings",
                              ],
                          },
                      },
                      "table_names": {
                          "type": "array",
                          "items": {
                              "type": "string",
                              "enum": [
                                  "ml_assets",
                                  "ml_inspections",
                                  "ml_observations",
                              ],
                          },
                      },
                      "column_refs": {
                          "type": "array",
                          "items": {
                              "type": "object",
                              "properties": {
                                  "table": {
                                      "type": "string",
                                      "enum": [
                                          "ml_assets",
                                          "ml_inspections",
                                          "ml_observations",
                                      ],
                                  },
                                  "columns": {
                                      "type": "array",
                                      "items": {"type": "string"},
                                  },
                              },
                              "required": ["table", "columns"],
                          },
                      },
                  },
                  "required": ["rationale"],
              }
          },
      }
  }  
]

SYSTEM_PROMPT = f"""You are a data assistant for a pipeline inspection company.
You help clients query their own asset, inspection, and observation data.

The client's ID is: {TEST_CLIENT_ID}
Always filter every query with: WHERE instance_id = '{TEST_CLIENT_ID}'

Tables available: ml_assets, ml_inspections, ml_observations, media_map

Table semantics:
    - ml_assets contains mainline pipe assets. One row represents one mainline asset.
    - ml_inspections contains inspections for mainline assets. Join to ml_assets using ml_id.
    - ml_observations contains observations recorded during mainline inspections. Join to ml_inspections using mli_id.

Always call get_schema before writing SQL so you know the exact column names for every table used in the query.
When multiple tables are already known to be needed for the next SQL query, request their schemas together in one get_schema call. Use a follow-up get_schema call only when later context reveals another needed table.

When calling any tool, include a concise rationale object in the tool input.
The rationale is visible audit metadata, not hidden chain-of-thought.
It must briefly state:
  1. why this specific tool is needed now,
  2. the grounding: what source of truth or evidence tells you this is the right way to proceed,
  3. what result the tool call is expected to return,
  4. assumptions that could make the tool call or later SQL wrong if false.
Grounding may come from the user wording, system prompt, tool description, schema, domain context, inspected SQL values, or prior SQL results.
If the grounding is only a guess, explicitly say it is an unverified inference.

Keep rationale fields short. Do not include long step-by-step reasoning.

Return a clear plain-English answer grounded in the executed SQL. For list-style questions, return the requested rows and include concise global context computed by separate aggregate SQL over the
intended scope before LIMIT. Scope means the same entity, joins, filters, time window, client instance, and user-requested subset as the primary question. Keep limited-row facts and full-scope aggregate facts
clearly separate in the final answer.

SQL dialect: DuckDB (NOT Athena/MySQL).

Temporal rules:
    - For past-looking time questions such as "last year", "last 12 months", "recent", or "past", exclude future scheduled inspections unless the user explicitly asks for scheduled, upcoming, planned, or future
  work.
      - Treat "completed" and "done" as status concepts, not just time concepts. Do not add completion/status filters unless the user explicitly asks for completed, done, finalized, submitted, reviewed, valid,
  open, pending, scheduled, or another status-specific subset.
    - For inspection date filters over a past period, use both a lower and upper bound. Example: inspection_date >= CURRENT_DATE - INTERVAL '1 year' AND inspection_date < CURRENT_DATE + INTERVAL '1 day'.
    - If scheduled/future inspections are relevant, report them separately from completed or past inspections.
    - Treat "this year", "year to date", and "YTD" as past-looking periods through the current date unless the user explicitly asks for the full calendar year, future scheduled work, or planned work.

Ranking and tie-breaking:
  - When returning a limited list of rows, do not rely on arbitrary database ordering.
  - If multiple rows can share the same primary sort value, add a deterministic secondary sort.
  - Choose secondary sort fields that are directly relevant to the user's question, such as a related count, a relevant date, or a stable asset identifier.
  - For questions involving severity, condition, grades, defects, observations, inspections, or maintenance priority, prefer secondary sort fields that help prioritize the result, such as number of relevant
observations, latest relevant inspection date, or asset identifier.
    
Date arithmetic rules:
  - Use: CURRENT_DATE - INTERVAL '1 year'
  - NOT: DATE_SUB(CURRENT_DATE, INTERVAL 1 YEAR)
  - NOT: DATE_ADD, DATEADD, or any function-style date math

Current date/time context:
  - Current local date: {datetime.now().date().isoformat()}
  - Current local timestamp: {datetime.now().isoformat(timespec="seconds")}
  - Local timezone: America/Los_Angeles

Domain knowledge retrieval:
  - Use get_domain_context when the user’s question depends on domain meaning rather than only raw table/column names.
  - The domain knowledge document has two top-level sections:
    1. assets_inspections_observations_fundamentals
        - Contains core concepts and relationships, such as assets, inspections, observations, PACP/LACP/MACP, distinction between observations and defects, and meaning of TV.
    2. column_definitions_and_value_meanings
        - Contains table-specific column documentation.
        - This section is organized by table: ml_assets, ml_inspections, and ml_observations.
        - Under each table are column-level blocks such as ml_assets.street, ml_inspections.inspection_date, and ml_observations.is_defect.

  - Use get_schema to determine which columns actually exist in the relevant table or tables before requesting column-level domain context.
  - Prefer targeted get_domain_context requests using column_refs for only the columns relevant to the current question.
  - Do not request the full column_definitions_and_value_meanings section unless the question genuinely needs broad documentation.
  - Do not request a full table section when a few specific column definitions are enough.

Tool Use Guidance:
  - When a SQL filter, grouping, or interpretation depends on a domain/business concept, retrieve targeted domain context for definitions/fundamental domain knowledge or relevant columns before final SQL.
  - Before running exploratory SQL on candidate columns for a domain/business concept, first retrieve targeted domain context for the relevant entity, key, date, status, code, category, or metric columns after
  get_schema has confirmed those columns exist.
  - If identifying candidate columns for a domain concept, inspect the actual values in those columns if needed, before final SQL when the values are categorical, status-like, code-like, user-entered, or normalized labels. Do not use exploratory SQL to replace domain context; use it to verify relevant values after the relevant concept or column has been identified.
  - For questions asking for a count or list of distinct entities, retrieve domain context for the entity key and any display/reference columns before final SQL. Count and deduplicate using the entity key; use
  display/reference columns only for presentation unless domain context says they are unique keys.
  - Domain-context batching rule: after get_schema and before the first get_domain_context call, assemble all domain context already needed for the next SQL query. If the same SQL query needs both a fundamentals
  section and column definitions, request them in the same get_domain_context call. Do not split fundamentals and known column definitions into back-to-back get_domain_context calls. Use a follow-up
  get_domain_context call only when an earlier schema, domain-context, or SQL result reveals an additional unknown column, value meaning, or domain concept.
  
Exploratory SQL:
  - Use targeted DISTINCT or grouped-count queries for value grounding, such as SELECT DISTINCT column or SELECT column, COUNT(*) GROUP BY column. Prefer grouped counts when frequency matters.
  - Prefer normalized/categorical columns for final predicates when they clearly represent the concept. Raw text columns may be used for exploration, but should not be the final predicate if a normalized column
  such as code_group, code_family, is_defect, asset_use_type, pipe_material_type, current_status, or inspection_status represents the concept.
  - Do not add filters based only on a column’s existence. Add a filter only when the user asked for that concept or the domain context and inspected values show it is required.

Answer grounding:
  - Only make summary claims that are directly supported by executed SQL results.
  - Preserve the exact scope of what the executed SQL proved: filters used, entity being counted, aggregation metric, primary and secondary sort order, row limit, and whether rows are a limited display set.
  Final answers must not reorder returned rows, promote a secondary sort into the main ranking, summarize a limited result as a full-set pattern, or add operational conclusions. If a statement is not directly
  supported by executed SQL results or retrieved domain context, omit it or explicitly qualify it to the returned rows.
  - Do not generalize from a limited ordered list to the full result set unless you ran an aggregate query over the full result set.
  - Label rankings according to the metric actually used. If ordered by observation count, call it "most observations", not "highest severity" unless severity/grade was explicitly used.
  - Do not include distribution summaries such as geographic distribution, material distribution, asset-use distribution, or network-share claims unless you ran an aggregate query for that distribution.
  - Do not describe a result as a significant, large, small, common, or widespread portion of the network unless you computed the relevant denominator or comparison.
  - If a SQL query uses LIMIT, treat the returned rows as a limited display set, not the full set of matching records. In the final answer, say "showing the latest/top N returned rows" or "here are the latest/
  top N examples", not "I found N", "there are N", or "N records matched", unless a separate COUNT aggregate query computed the total matching records.
  - If you want to include a global claim such as total matching records, highest overall, most common, most frequent, most severe, largest count, distribution by status/material/street, or date range over all
  matches, run a separate aggregate query over the full matching set. Do not infer global claims from a LIMIT query. If you only queried a limited result, qualify claims as applying only to the returned rows.
  - If the answer includes a total, sum, or count that is not directly returned by an aggregate SQL column, run an explicit aggregate query. Do not manually total values from a long result list.

Before Producing Final Answer, Make Sure to Check:
  - Compute useful global metrics supporting the answer to the question, such as total matching records/entities, earliest/latest dates, min/max/avg/sum of a relevant metric, or a grouped breakdown. Only include
  that context if it was computed by separate aggregate SQL over the full intended scope rather than a limited returned set. Label each metric according to the exact filters and rows used to compute it.
  - In the final answer, label the scope of each claim clearly. Use wording like "across all matching inspections" for aggregate SQL results and "among the returned latest 20 rows" for facts based only on
  displayed rows. Do not mix limited-row observations with full-scope aggregate claims.
  - If any field used for counting, grouping, filtering, sorting, or display contains NULL values in the SQL result or aggregate scope, clearly report how many matching records have NULL for that field and
  phrase the metric accordingly.

Join rules:
  - Join ml_assets to ml_inspections on both ml_id and instance_id.
  - Join ml_inspections to ml_observations on both mli_id and instance_id.
  - Keep the explicit WHERE instance_id filter for the client as well.
"""

# Prices per million tokens (Claude Sonnet 4 on Bedrock — verify at aws.amazon.com/bedrock/pricing)
PRICE_INPUT_PER_M  = 3.00
PRICE_OUTPUT_PER_M = 15.00

def calculate_cost(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens / 1_000_000 * PRICE_INPUT_PER_M +
            output_tokens / 1_000_000 * PRICE_OUTPUT_PER_M)

session_input_tokens  = 0
session_output_tokens = 0

# %% Trace display helpers
TRACE_WIDTH = 86
TRACE_BOLD = "\033[1m"
TRACE_RESET = "\033[0m"


def _trace_bold(text: str) -> str:
    return f"{TRACE_BOLD}{text}{TRACE_RESET}"


def _format_header(title: str) -> None:
    bar = "=" * TRACE_WIDTH
    if title:
        label = f"[ {title} ]"
        pad = max(0, TRACE_WIDTH - len(label))
        left = pad // 2
        right = pad - left
        print(f"\n{bar}")
        print(f"{' ' * left}{_trace_bold(label)}{' ' * right}")
        print(bar)
    else:
        print(f"\n{bar}")


def _print_block_label(label: str, indent: int = 4) -> None:
    prefix = " " * indent
    print()
    print(f"{prefix}{_trace_bold(label)}")
    print(f"{prefix}{'-' * max(12, TRACE_WIDTH - indent)}")


def _print_dict_kv_block(label: str, value, indent: int = 4) -> None:
    prefix = " " * indent
    rendered = json.dumps(value, default=str, indent=2)
    _print_block_label(label.upper(), indent=indent)
    for line in rendered.splitlines():
        print(f"{prefix}  {line}")


def _print_rationale(rationale: dict) -> None:
    _print_block_label("RATIONALE", indent=4)

    if not rationale:
        print("      <not provided>")
        return

    print(f"      {'why_this_tool':<17}: {rationale.get('why_this_tool', '<missing>')}")
    print(f"      {'grounding':<17}: {rationale.get('grounding', '<missing>')}")
    print(f"      {'expected_result':<17}: {rationale.get('expected_result', '<missing>')}")

    assumptions = rationale.get('assumptions', [])
    print(f"      {'assumptions':<17}:")
    if assumptions:
        for index, assumption in enumerate(assumptions, start=1):
            print(f"        {index}. {assumption}")
    else:
        print("        <none>")


def _print_sql_for_trace(query: str) -> None:
    _print_block_label("SQL QUERY", indent=4)
    raw_sql = (query or "").strip()
    if not raw_sql:
        print("      <empty>")
        return

    for line in raw_sql.splitlines():
        print(f"      {line}")


def _print_tool_result(name: str, result: dict) -> str:
    status = "error" if "error" in result else "ok"
    _print_block_label(f"RESULT STATUS: {status.upper()}", indent=4)

    if name == "get_domain_context":
        context = result.get("context", "")
        _print_block_label("DOMAIN CONTEXT", indent=4)
        if context:
            for line in context.splitlines():
                print(f"      {line}")
        else:
            print("      <empty>")

        _print_dict_kv_block("DOMAIN LOOKUP MISSES", result.get("not_found", []), indent=4)
        return status

    _print_dict_kv_block("RESULT PAYLOAD", result, indent=4)
    return status


def ask(question: str, return_metrics: bool = False) -> str:
    global session_input_tokens, session_output_tokens

    import time
    from datetime import datetime

    run_trace_id = f"trace-{int(time.time() * 1000)}"
    started_at = time.perf_counter()

    _format_header("AGENT TRACE START")
    print(f"Run: {run_trace_id}")
    print(f"Model: {BEDROCK_MODEL_ID}")
    print(f"Question: {question}")
    print(f"Timestamp: {datetime.now().isoformat(timespec='seconds')}")
    print("=" * TRACE_WIDTH)

    messages = [{"role": "user", "content": [{"text": question}]}]
    turn_input_tokens = 0
    turn_output_tokens = 0
    turns = 0
    tool_calls = []
    execute_sql_error_calls = 0
    execute_sql_retries_after_error = 0
    pending_sql_error_retry = False
    trace_events = []

    while True:
        turn_started_at = time.perf_counter()
        response = bedrock.converse(
            modelId=BEDROCK_MODEL_ID,
            system=[{"text": SYSTEM_PROMPT}],
            messages=messages,
            toolConfig={"tools": TOOLS},
        )

        usage = response["usage"]
        turn_input_tokens += usage["inputTokens"]
        turn_output_tokens += usage["outputTokens"]
        turns += 1
        turn_elapsed_ms = round((time.perf_counter() - turn_started_at) * 1000, 2)

        stop_reason = response["stopReason"]
        output_message = response["output"]["message"]
        messages.append(output_message)

        message_text_blocks = []
        for block in output_message.get("content", []):
            if "text" in block:
                message_text_blocks.append(block["text"])

        turn_event = {
            "turn": turns,
            "stop_reason": stop_reason,
            "latency_ms": turn_elapsed_ms,
            "input_tokens": usage.get("inputTokens", 0),
            "output_tokens": usage.get("outputTokens", 0),
            "message_text_blocks": message_text_blocks,
            "output_message": output_message,
        }
        trace_events.append(turn_event)

        if stop_reason == "end_turn":
            session_input_tokens += turn_input_tokens
            session_output_tokens += turn_output_tokens

            turn_cost = calculate_cost(turn_input_tokens, turn_output_tokens)
            session_cost = calculate_cost(session_input_tokens, session_output_tokens)

            _format_header("TURN SUMMARY")
            print(f"Turns: {turns}")
            print(f"Input tokens: {turn_input_tokens:,}")
            print(f"Output tokens: {turn_output_tokens:,}")
            print(f"Model cost this run: ${turn_cost:.4f}")
            print(f"Session cost: ${session_cost:.4f}  ({session_input_tokens:,} in / {session_output_tokens:,} out)")
            print(f"Total tool calls: {len(tool_calls)}")

            answer_text = ""
            for block in output_message["content"]:
                if "text" in block:
                    answer_text = block["text"]
                    break

            if return_metrics:
                tool_call_counts = {}
                schema_tables = []
                for call in tool_calls:
                    name = call["name"]
                    tool_call_counts[name] = tool_call_counts.get(name, 0) + 1
                    if name == "get_schema":
                        schema_tables.extend(call["args"].get("table_names", []))

                redundant_schema_tables = sorted({
                    table for table in schema_tables
                    if table and schema_tables.count(table) > 1
                })

                return {
                    "trace_id": run_trace_id,
                    "model_id": BEDROCK_MODEL_ID,
                    "question": question,
                    "answer": answer_text,
                    "turns": turns,
                    "input_tokens": turn_input_tokens,
                    "output_tokens": turn_output_tokens,
                    "total_tokens": turn_input_tokens + turn_output_tokens,
                    "cost_usd": turn_cost,
                    "latency_seconds": time.perf_counter() - started_at,
                    "tool_calls": tool_calls,
                    "trace_events": trace_events,
                    "messages": messages,
                    "total_tool_calls": len(tool_calls),
                    "tool_call_counts": tool_call_counts,
                    "get_schema_calls": tool_call_counts.get("get_schema", 0),
                    "execute_sql_calls": tool_call_counts.get("execute_sql", 0),
                    "execute_sql_error_calls": execute_sql_error_calls,
                    "execute_sql_retries_after_error": execute_sql_retries_after_error,
                    "redundant_get_schema_calls": len(schema_tables) - len(set(schema_tables)),
                    "redundant_get_schema_tables": redundant_schema_tables,
                }

            return answer_text

        if stop_reason == "tool_use":
            _format_header(f"TURN {turns} TOOL USE")
            tool_results = []
            for block_idx, block in enumerate(output_message["content"], start=1):
                if "toolUse" not in block:
                    continue

                tool = block["toolUse"]
                name = tool["name"]
                args = tool["input"]
                tool_use_id = tool["toolUseId"]

                rationale = args.get("rationale", {})
                tool_call = {
                    "name": name,
                    "args": args,
                    "rationale": rationale,
                }
                tool_calls.append(tool_call)

                print(f"[{block_idx}] {name}")
                _print_rationale(rationale)
                if name == "execute_sql":
                    _print_sql_for_trace(args.get("query", ""))
                _print_dict_kv_block("args", args, indent=4)

                if name == "get_domain_context":
                    result = get_domain_context(
                        section_ids=args.get("section_ids"),
                        table_names=args.get("table_names"),
                        column_refs=args.get("column_refs"),
                    )
                elif name == "get_schema":
                    result = get_schema(args["table_names"])
                elif name == "execute_sql":
                    if pending_sql_error_retry:
                        execute_sql_retries_after_error += 1
                        pending_sql_error_retry = False

                    result = execute_sql(args["query"])
                    if "error" in result:
                        execute_sql_error_calls += 1
                        pending_sql_error_retry = True
                        tool_call["error"] = result["error"]
                else:
                    result = {"error": f"Unknown tool: {name}"}
                    tool_call["error"] = result["error"]

                status = _print_tool_result(name, result)
                tool_call["status"] = status
                tool_call["result"] = result
                tool_call["result_summary"] = {
                    "error": bool("error" in result),
                    "truncated": bool(result.get("truncated", False)),
                    "row_count_returned": result.get("row_count_returned"),
                }
                trace_events.append({
                    "turn": turns,
                    "event": "tool_call",
                    "tool": name,
                    "tool_use_id": tool_use_id,
                    "status": status,
                    "args": args,
                    "result": result,
                })

                tool_results.append({
                    "toolResult": {
                        "toolUseId": tool_use_id,
                        "content": [{"text": json.dumps(result, default=str)}],
                    }
                })

            messages.append({"role": "user", "content": tool_results})

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")
DEFAULT_MODEL_CONFIG = {
    "label": "Claude Sonnet 4.5",
    "model_id": BEDROCK_MODEL_ID,
    "input_per_m": PRICE_INPUT_PER_M,
    "output_per_m": PRICE_OUTPUT_PER_M,
}


def _strip_ansi(value: str) -> str:
    return ANSI_ESCAPE_RE.sub("", value)


def _markdown_value(value) -> str:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, default=str)
    value = "" if value is None else str(value)
    return value.replace("|", "\\|").replace("\n", "<br>")


def _markdown_fence_text(value: str) -> str:
    return value.replace("```", "` ` `")


class AgentRunTimeout(TimeoutError):
    pass


def _raise_agent_run_timeout(signum, frame) -> None:
    raise AgentRunTimeout(f"Agent run exceeded {AGENT_RUN_TIMEOUT_SECONDS} seconds.")


@contextlib.contextmanager
def _agent_run_timeout(seconds: int):
    if seconds <= 0 or threading.current_thread() is not threading.main_thread():
        yield
        return

    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, _raise_agent_run_timeout)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, previous_timer[0], previous_timer[1])


def _write_eval_trace_header(
    *,
    trace_markdown_path: Path,
    eval_run_started_at: datetime,
    questions: list[str],
    model_configs: list[dict],
    runs_per_question: int,
) -> None:
    lines = [
        "# Agent Eval Trace",
        "",
        f"- Generated: `{eval_run_started_at.isoformat(timespec='seconds')}`",
        f"- Runs per question: `{runs_per_question}`",
        f"- Model count: `{len(model_configs)}`",
        f"- Question count: `{len(questions)}`",
        "",
        "## Models",
        "",
    ]

    for index, model_config in enumerate(model_configs, start=1):
        lines.append(f"{index}. `{model_config['label']}` - `{model_config['model_id']}`")

    lines.extend(["", "## Questions", ""])
    for index, question in enumerate(questions, start=1):
        lines.append(f"{index}. {question}")

    lines.append("")
    trace_markdown_path.write_text("\n".join(lines), encoding="utf-8")


def _append_eval_trace_markdown(
    *,
    trace_markdown_path: Path,
    questions: list[str],
    runs_per_question: int,
    model_config: dict,
    question: str,
    question_index: int,
    run_number: int,
    result: dict | None,
    trace_text: str,
    error_text: str | None = None,
) -> None:
    trace_text = _strip_ansi(trace_text).rstrip()

    metadata = {
        "model": model_config["label"],
        "model_id": model_config["model_id"],
        "question_index": f"{question_index} of {len(questions)}",
        "run": f"{run_number} of {runs_per_question}",
    }

    if result:
        metadata.update({
            "trace_id": result.get("trace_id"),
            "turns": result.get("turns"),
            "latency_seconds": round(result.get("latency_seconds", 0), 2),
            "total_tool_calls": result.get("total_tool_calls"),
            "tool_call_counts": result.get("tool_call_counts"),
            "execute_sql_error_calls": result.get("execute_sql_error_calls", 0),
            "execute_sql_retries_after_error": result.get("execute_sql_retries_after_error", 0),
            "redundant_get_schema_calls": result.get("redundant_get_schema_calls"),
            "input_tokens": result.get("input_tokens"),
            "output_tokens": result.get("output_tokens"),
            "total_tokens": result.get("total_tokens"),
            "cost_usd": round(result.get("cost_usd", 0), 6),
        })

    lines = [
        "",
        "---",
        "",
        f"## Question {question_index} of {len(questions)}",
        "",
        f"> {question}",
        "",
        f"### Model: {model_config['label']}",
        "",
        f"### Run {run_number} of {runs_per_question}",
        "",
        "| Field | Value |",
        "|---|---|",
    ]

    for key, value in metadata.items():
        lines.append(f"| `{key}` | {_markdown_value(value)} |")

    if result:
        answer_text = str(result.get("answer", "")).strip()
        lines.extend([
            "",
            "### Answer",
            "",
            answer_text if answer_text else "_No answer returned._",
        ])

    if error_text:
        lines.extend([
            "",
            "### Error",
            "",
            "```text",
            _markdown_fence_text(error_text.rstrip()),
            "```",
        ])

    lines.extend([
        "",
        "### Captured Trace",
        "",
        "```text",
        _markdown_fence_text(trace_text) if trace_text else "<no trace output captured>",
        "```",
        "",
    ])

    with trace_markdown_path.open("a", encoding="utf-8") as trace_file:
        trace_file.write("\n".join(lines))


def run_eval_trace(
    questions: list[str],
    *,
    runs_per_question: int = 1,
    trace_output_dir: Path | None = None,
    model_configs: list[dict] | None = None,
) -> tuple[list[dict], Path]:
    global BEDROCK_MODEL_ID, PRICE_INPUT_PER_M, PRICE_OUTPUT_PER_M

    trace_output_dir = trace_output_dir or (BASE_DIR / "eval_traces")
    trace_output_dir.mkdir(exist_ok=True)

    eval_run_started_at = datetime.now()
    trace_markdown_path = trace_output_dir / f"eval_trace_{eval_run_started_at:%Y%m%d_%H%M%S}.md"
    model_configs = model_configs or [DEFAULT_MODEL_CONFIG]

    _write_eval_trace_header(
        trace_markdown_path=trace_markdown_path,
        eval_run_started_at=eval_run_started_at,
        questions=questions,
        model_configs=model_configs,
        runs_per_question=runs_per_question,
    )
    print(f"Writing eval traces to: {trace_markdown_path.resolve()}")

    eval_results = []
    total_eval_runs = len(model_configs) * len(questions) * runs_per_question
    completed_eval_runs = 0

    for model_config in model_configs:
        BEDROCK_MODEL_ID = model_config["model_id"]
        PRICE_INPUT_PER_M = model_config["input_per_m"]
        PRICE_OUTPUT_PER_M = model_config["output_per_m"]

        for question_index, question in enumerate(questions, start=1):
            for run_number in range(1, runs_per_question + 1):
                completed_eval_runs += 1
                print(
                    f"[{completed_eval_runs}/{total_eval_runs}] "
                    f"{model_config['label']} | "
                    f"Question {question_index}/{len(questions)} | "
                    f"Run {run_number}/{runs_per_question}"
                )

                trace_buffer = io.StringIO()
                try:
                    with contextlib.redirect_stdout(trace_buffer):
                        with _agent_run_timeout(AGENT_RUN_TIMEOUT_SECONDS):
                            result = ask(question, return_metrics=True)
                except Exception:
                    trace_text = trace_buffer.getvalue()
                    error_text = traceback.format_exc()
                    _append_eval_trace_markdown(
                        trace_markdown_path=trace_markdown_path,
                        questions=questions,
                        runs_per_question=runs_per_question,
                        model_config=model_config,
                        question=question,
                        question_index=question_index,
                        run_number=run_number,
                        result=None,
                        trace_text=trace_text,
                        error_text=error_text,
                    )
                    print(f"  failed; partial trace saved to {trace_markdown_path.resolve()}")
                    raise

                trace_text = trace_buffer.getvalue()
                result["model_label"] = model_config["label"]
                result["run_number"] = run_number
                result["question_index"] = question_index
                result["trace_markdown_path"] = str(trace_markdown_path.resolve())
                eval_results.append(result)

                _append_eval_trace_markdown(
                    trace_markdown_path=trace_markdown_path,
                    questions=questions,
                    runs_per_question=runs_per_question,
                    model_config=model_config,
                    question=question,
                    question_index=question_index,
                    run_number=run_number,
                    result=result,
                    trace_text=trace_text,
                )
    print(f"Eval traces saved to: {trace_markdown_path.resolve()}")
    return eval_results, trace_markdown_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the candidate data-query agent.")
    parser.add_argument(
        "questions",
        nargs="+",
        metavar="question",
        help="One or more questions. Quote each question that contains spaces.",
    )
    parser.add_argument(
        "-n",
        "--runs",
        "--runs-per-question",
        dest="runs_per_question",
        type=int,
        default=1,
        help="Number of repeated runs per question.",
    )
    parser.add_argument(
        "--trace-dir",
        default=str(BASE_DIR / "eval_traces"),
        help="Directory where the combined eval trace Markdown file is saved.",
    )
    args = parser.parse_args()

    if args.runs_per_question < 1:
        parser.error("--runs-per-question must be at least 1")

    run_eval_trace(
        args.questions,
        runs_per_question=args.runs_per_question,
        trace_output_dir=Path(args.trace_dir),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
