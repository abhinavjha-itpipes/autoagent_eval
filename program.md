# autoresearch

This is an experiment to have the LLM do its own research on a data-query agent.

The setup is adapted from Karpathy's `autoresearch`: one fixed evaluator, one mutable candidate file, one printed metric, and a keep/discard loop. The domain is different: instead of improving `train.py` to lower `val_bpb`, the agent improves `candidate_agent.py` to raise verified answer quality and reduce false/unsupported claims.

## Setup

Before starting, make sure the process has the permissions needed for unattended experiments:

- It must be able to write inside this repo, including `.git`, because the loop depends on branches, commits, and resets.
- It must have authenticated push access to the `origin` remote so the experiment branch and kept commits are visible on GitHub.
- It must have outbound network access to AWS Bedrock.
- It should use a project-local uv cache by prefixing eval commands with `UV_CACHE_DIR=.uv-cache`.

For unattended Codex runs from this isolated repo, launch with enough permissions for git writes and Bedrock calls. For example:

```bash
cd ~/Desktop/Data-query-agent-autoresearch
codex --sandbox danger-full-access --ask-for-approval never
```

Do not launch unattended autoresearch with `--sandbox workspace-write --ask-for-approval never`: that mode can block `.git` writes, `uv` cache writes outside the workspace, and Bedrock network calls with no way to request approval.

To set up a new experiment:

1. **Choose a run tag**: use a tag based on today's date (e.g. `jun15`). If the user supplied a tag, use that. The branch `autoresearch-<tag>` must not already exist. This is a fresh run.
2. **Create the branch**: `git checkout -b autoresearch-<tag>` from the current base branch.
3. **Publish the branch**: `git push -u origin autoresearch-<tag>`. If this fails, stop. The human expects to see the active experiment branch on GitHub.
4. **Read the in-scope files**. The repo is small. Read these files for full context:
   - `README.md` - repository context.
   - `prepare.py` - fixed verifier, verifier-side SQL re-execution, expected-answer matching, claim audit, scoring. Do not modify.
   - `expected_answers.json` - fixed expected-answer fixture. Do not modify.
   - `candidate_agent.py` - the file you modify. Prompts, tool descriptions, tool behavior, SQL policy, answer behavior.
   - `domain_knowledge.md` - fixed domain context. Do not modify.
5. **Verify data exists**: check that `parquet_files/` contains `ml_assets.parquet`, `ml_inspections.parquet`, `ml_observations.parquet`, and `media_map.parquet`. If not, tell the human the isolated data snapshot is incomplete.
6. **Initialize results.tsv**: create `results.tsv` with just the header row if it does not exist. The baseline will be recorded after the first run.
7. **Run preflight checks**:

```bash
UV_CACHE_DIR=.uv-cache uv run python -m py_compile candidate_agent.py prepare.py
UV_CACHE_DIR=.uv-cache uv run prepare.py --help
UV_CACHE_DIR=.uv-cache uv run python -c "import socket; socket.getaddrinfo('bedrock-runtime.us-west-2.amazonaws.com', 443); print('bedrock dns ok')"
```

The Bedrock DNS preflight catches sandbox/network blocks before an expensive eval run. It does not prove credentials or model permissions. The first real baseline validates Bedrock invocation; credential-chain, permission, DNS, network, or sandbox failures there are hard blockers.

8. **Go**: if the user explicitly asked to kick off an experiment, do not ask for another confirmation after setup succeeds.

If branch creation, GitHub push, commits, uv execution, local data loading, or Bedrock network access is blocked, stop immediately and report the blocker. Do not continue on `main`, do not run unofficial baselines, and do not make candidate edits until the environment can run the real loop.

## Experimentation

Each experiment runs the candidate data agent against a fixed verifier. The command is:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py
```

For focused question-wise work, use a single case and repeated runs as needed:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <case_id> -n 3 > run.log 2>&1
```

Repeated runs estimate stochastic performance for the same question before and after a candidate change. Use more repeats when the signal is noisy or the expected improvement is subtle; do not pay that cost mechanically for every idea.

**What you CAN do:**

- Modify `candidate_agent.py` only. Everything in this file is fair game: system prompt, tool descriptions, tool schemas, tool implementations, introducing new tools, SQL guardrails, domain-context policy, model config, trace handling, answer formatting, and control flow.

**What you CANNOT do:**

- Modify `prepare.py`. It is read-only. It contains the fixed verifier, verifier-side SQL re-execution, and score.
- Modify `expected_answers.json`. It is read-only. It contains the expected answers.
- Modify `domain_knowledge.md` or files in `parquet_files/`.
- Install new packages or add dependencies. Use what is already in `pyproject.toml`.
- Hardcode answers to specific eval questions.
- Bypass tools, fabricate traces, fabricate SQL evidence, or change score output.
- Add or use evaluator-bypass flags that change the expected-answer fixture, disable claim audit, change the verifier model, or lower the claim-audit cap for official keep/discard decisions.

**The goal is simple: get the highest score.** Higher is better. The score is printed by `prepare.py` and is based on expected-answer matching minus false/unsupported claim penalties. The official scoring rubric is fixed by `prepare.py`; use focus flags to choose what to run, not to change how answers are judged. Candidate SQL is re-run by `prepare.py` before scoring, so verifier evidence comes from the fixed harness rather than candidate-produced tool-result payloads.

**Cost and latency** are soft constraints for now. Do not optimize for cheapness at the expense of correctness. Still avoid obviously wasteful changes, because expensive candidates will be harder to evaluate repeatedly.

**Simplicity criterion**: All else being equal, simpler is better. A small improvement that adds brittle prompt bloat or special-case logic is not worth it. Conversely, removing prompt/code while keeping equal or better score is a great outcome. An improvement of approximately zero with a much simpler candidate can be kept if it does not create new failure modes.

**The first run**: Your very first run should establish the baseline. Start with one focused question or a small focused group. Run an unchanged second baseline only when the first baseline looks noisy, surprising, or too close to the threshold for the change you intend to test.

## Output format

Once `prepare.py` finishes it prints a summary like this:

```text
---
score:            7.5000
expected_match:   8.5000
constants_diag:   6.0000
claim_penalty:    -1.0000
false_claims:     1
unsupported:      2
ambiguous:        0
runs:             6
total_seconds:    310.2
trace_path:       eval_traces/eval_trace_20260615_140000.md
scorecard_path:   results/scorecard_20260615_140000.json
```

Extract the key metric from the log file:

```bash
grep -E "^(score:|expected_match:|constants_diag:|claim_penalty:|false_claims:|unsupported:|ambiguous:|trace_path:|scorecard_path:)" run.log
```

## Logging results

When an experiment is done, log it to `results.tsv` (tab-separated, not comma-separated; commas break descriptions).

The TSV has a header row and 9 columns:

```text
commit	case_id	runs	score	expected_match	claim_penalty	false_claims	status	description
```

1. git commit hash (short, 7 chars)
2. case id, or `all` for full-suite runs
3. number of repeated runs
4. score achieved; use `0.0000` for crashes
5. expected_match score; use `0.0000` for crashes
6. claim_penalty; use `0.0000` for crashes
7. false_claims count; use `0` for crashes
8. status: `keep`, `discard`, or `crash`
9. short text description of what this experiment tried

Example:

```text
commit	case_id	runs	score	expected_match	claim_penalty	false_claims	status	description
a1b2c3d	latest_maple_inspections_2026	6	7.5000	8.5000	-1.0000	1	keep	baseline
b2c3d4e	latest_maple_inspections_2026	6	8.3333	8.3333	0.0000	0	keep	label asset and pipe-segment counts separately
c3d4e5f	latest_maple_inspections_2026	6	6.0000	7.0000	-1.0000	1	discard	force full table output
```

Do not commit `results.tsv`; leave it untracked.

## Focused Experiment Loop

The experiment runs on a dedicated branch (e.g. `autoresearch-jun15`). Do not run experiments directly on `main`.

Prefer focused experiments over broad, unfocused edits. A focused experiment can be one question, a small group of related questions, or a regression check. Do not read a large pile of traces and then make many unrelated changes at once. If multiple traces suggest different problems, pick one hypothesis to test first.

Default workflow:

1. Pick a focus: one case id from `expected_answers.json`, or a small related set if the proposed change should affect a shared behavior.
2. Establish a focused baseline:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <case_id> -n 3 > baseline.log 2>&1
```

3. Inspect the Markdown trace and JSON scorecard. Identify the single most important behavior to improve. Do not edit before reading the evidence.
4. If the baseline is noisy, surprising, or the proposed change is small enough that variance could hide it, run the same baseline again or increase repeats:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <case_id> -n 6 > baseline_confirm.log 2>&1
```

5. Write a brief hypothesis in your working notes. It can be short, but it must connect a trace-observed behavior to one coherent change.
6. Tune `candidate_agent.py` with one coherent idea. Prefer general behavior fixes over question-specific patches.
7. Commit the change locally before running eval. Do not push this candidate commit yet. Candidate commits are only pushed after they are kept.
8. Run the same focus again, using roughly the same repeat count as the baseline:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <case_id> -n 3 > run.log 2>&1
```

9. Read the summary and scorecard:

```bash
grep -E "^(score:|expected_match:|constants_diag:|claim_penalty:|false_claims:|unsupported:|ambiguous:|trace_path:|scorecard_path:)" run.log
```

10. Record the result in `results.tsv`.
11. If the result is clearly better, keep the commit provisionally.
12. If the result is close, noisy, or trades one failure for another, confirm with more repeats before deciding:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <case_id> -n 6 > run_confirm.log 2>&1
```

13. If the new result is equal or worse, or it introduces serious false claims, log `discard`, reset back to the previous best commit, and do not push the discarded candidate commit.
14. Once a change looks good for the focused case, run a small regression check on previously completed cases or a small mixed set:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py --case <previous_case_id> -n 2 > regression.log 2>&1
```

15. If regressions are acceptable, push the kept commit with `git push origin HEAD`, then move to the next focus. If not, revert or refine before pushing.
16. A discard is not a stopping point. After resetting to the previous best commit, immediately inspect the failed trace/scorecard, form a new hypothesis, and continue with another candidate change.

The idea is that you are an autonomous researcher trying things out. If they work, keep. If they do not, discard. Advance the branch only through verified improvements.

GitHub visibility rule: the remote experiment branch shows the current best kept state. Discarded candidate commits are intentionally not pushed and will not appear on GitHub. Use `results.tsv`, local logs, traces, and scorecards to see discarded attempts during a live run.

## Full-Suite Checks

Run the whole suite periodically, not after every tiny change:

```bash
UV_CACHE_DIR=.uv-cache uv run prepare.py -n 1 > full_suite.log 2>&1
```

Use full-suite checks to catch broad regressions. Do not overfit the candidate to a single question at the expense of the rest of the suite.

## Timeout

A focused repeated run may take several minutes because each question calls Bedrock multiple times and the verifier also calls Bedrock. If a focused run exceeds a reasonable bound or appears stuck, kill it and treat it as a crash for that experiment.

## Crashes

If a run crashes, inspect the tail of the log:

```bash
tail -n 80 run.log
```

If it is a dumb/easy bug such as a typo or missing import, fix it and rerun. If the experimental idea is fundamentally broken, log `crash`, discard it, and move on.

## Research Principles

Use these principles when proposing candidate changes:

1. **Calibrate instructions to the right altitude.** Prefer clear, direct instructions that give the agent concrete behavioral signals without turning the prompt into brittle if-else logic. Avoid both extremes: hardcoded procedural scripts that overfit to known cases, and vague high-level guidance that assumes shared context the model may not have.

2. **Keep context minimal, but complete.** Only add information that meaningfully changes agent behavior. Minimal does not mean short; it means the smallest sufficient set of instructions, examples, schemas, tool outputs, and prior context needed for the agent to perform reliably.

3. **Add instructions in response to observed failures.** Start from the simplest prompt/tool/context design that could work, test it on realistic tasks, then add targeted guidance only when traces show a concrete failure mode. Do not add rules because they sound useful in theory.

4. **Use canonical examples, not edge-case dumps.** Prefer a small set of diverse, representative examples that demonstrate the desired behavior. Do not stuff the prompt with a laundry list of edge cases; if many edge cases share the same underlying rule, distill that rule or provide one strong canonical example.

5. **Design tools around agent workflows, not backend APIs.** Prefer a few high-impact tools that map to natural task subdivisions the agent actually needs. Do not expose raw API-shaped tools merely because the backend has those endpoints.

6. **Consolidate repeated multi-step behavior into tools.** When traces show the agent repeatedly chaining the same operations, consider replacing that chain with one higher-level tool that performs the workflow and returns the relevant synthesized context. Keep higher-level tools inspectable: they should return enough evidence and metadata to audit what happened.

7. **Make tool boundaries and names unambiguous.** Each tool should have a clear, distinct purpose. Avoid overlapping tools where even a human would hesitate about which one to use. Use consistent namespacing when multiple services, resources, or domains are available.

8. **Return high-signal tool context.** Tool outputs should prioritize information that helps the agent decide what to do next. Prefer semantic names, relevant summaries, interpretable identifiers, and actionable metadata. Avoid dumping low-level implementation details unless they are required for downstream tool calls.

9. **Control tool response verbosity.** Use concise defaults, filtering, pagination, truncation, or response-format options when outputs can become large. Detailed responses should be available when the agent needs IDs, raw fields, or follow-up-call metadata, but they should not be the default when a concise answer is enough.

10. **Make errors useful instead of hiding them.** Failed actions, invalid tool calls, stack traces, and bad observations can help the agent recover. Do not erase wrong turns from the trace when they provide evidence that helps the model avoid repeating the same mistake. Keep recovery evidence visible to the agent and verifier; do not dump irrelevant internals into the final user answer.

11. **Avoid repetitive context that traps the agent in imitation.** Agents copy patterns from their context. If previous action-observation pairs are too uniform, the agent may keep repeating stale behavior even when the situation changes. Prefer diverse examples and avoid overloading the context with near-duplicate traces.

12. **Treat every proposed change as an eval hypothesis.** A candidate change should state what failure mode it targets, why the change should affect that behavior, and how the improvement should be checked in traces or evaluations. Do not optimize for elegance; optimize for observed agent reliability.

13. **Prefer enforcement outside the prompt when possible.** If a behavior can be enforced by tool design, SQL validation, answer schema, or verifier checks, prefer that over adding another prompt rule. Use the prompt to guide judgment; use tools and verifier logic to enforce invariants.

## Experiment Hypothesis Format

Before editing `candidate_agent.py`, write a short hypothesis in your working notes. This is not a bureaucratic format; it is a guardrail against making a pile of unrelated changes after staring at many traces.

```text
targeted_failure_mode: <what trace/score failure is being attacked>
proposed_change: <what will change in candidate_agent.py>
why_it_should_help: <mechanism, not vibes>
expected_signal: <what should improve in scorecard/traces>
regression_risk: <what might get worse>
```

Then make one coherent change and run the focused eval. If the trace suggests several independent fixes, split them into separate experiments unless one change is required to make the other testable.

## NEVER STOP

Once the experiment loop has begun (after the initial setup), do NOT pause to ask the human if you should continue. Do NOT ask "should I keep going?" or "is this a good stopping point?". The human might be asleep, or gone from a computer and expects you to continue working indefinitely until you are manually stopped. You are autonomous. A failed, discarded, or crashing candidate experiment is normal and is not a reason to stop. Reset or fix as appropriate, record the result, and continue with the next hypothesis. If you run out of ideas, think harder. Re-read the traces, scorecards, expected answers, and candidate code. Try simplification, ablation, or a different failure cluster. The loop runs until the human interrupts you.

Exception: if the environment cannot create branches/commits, cannot run `uv`, cannot access local parquet data, or cannot reach Bedrock, this is not a research failure. Stop and report the environment blocker instead of pretending to continue.

As an example use case, a user might leave you running while they sleep. If each experiment takes you ~5 minutes then you can run approx 12/hour, for a total of about 100 over the duration of the average human sleep. The user then wakes up to experimental results, all completed by you while they slept!
