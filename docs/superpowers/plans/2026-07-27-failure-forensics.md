# Failure Forensics Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify the complete local deterministic failure-forensics workflow described in the approved design.

**Architecture:** A Pydantic-typed four-step pipeline emits custom local spans.
Canonical JSON is the evidence store and SQLite is a rebuildable index.
Blinded deterministic analysis feeds a human-confirmed JSONL evaluation and
regression loop, with a thin optional Streamlit explorer.

**Tech Stack:** Python 3.11, Pydantic v2, pytest, stdlib `json` and `sqlite3`,
optional Streamlit, uv-managed local environment.

## Global Constraints

- Use exactly four hand-authored synthetic fixtures.
- Give every failure fixture exactly one named fault injection.
- Never serialize fault metadata into traces or pass it to the analyzer.
- Keep all generated runtime data below ignored `var/`.
- Add no credentials, provider SDKs, external network calls, LLM-as-judge,
  LangChain, OpenTelemetry SDK/exporter, REST API, Docker, CI, remote,
  deployment, or public output. A later authorization permits only the
  explicitly selected Ollama adapter on `127.0.0.1:11434`; deterministic
  operation remains the default.
- Write each behavior test first, observe the expected failure, implement the
  minimum production behavior, and rerun both the narrow and accumulated suite.
- Commit meaningful vertical slices on a local feature branch; do not merge or
  push.

---

### Task 1: Project contract and typed healthy pipeline

**Files:** `pyproject.toml`, `.python-version`, `.gitignore`,
`src/failure_forensics/models.py`, `src/failure_forensics/pipeline.py`,
`tests/test_pipeline.py`, and four `fixtures/documents/*.json` files.

**Interfaces:** `run_pipeline(document: RawDocument, overrides:
StepOverrides | None = None) -> Trace`; isolated intake, extraction,
classification, and summarization functions return Pydantic models.

- [ ] Write a failing test that loads the healthy contract and asserts all four
  typed outputs.
- [ ] Run `uv run pytest tests/test_pipeline.py -v` and retain the expected
  import/missing-feature failure.
- [ ] Add minimal metadata, models, deterministic functions, and fixture.
- [ ] Rerun the narrow test and accumulated suite.
- [ ] Add the remaining three hand-authored document fixtures and typed expected
  values, with exactly one oracle-only injection name per failure.
- [ ] Commit the verified slice.

### Task 2: Custom trace capture and fault harness

**Files:** `src/failure_forensics/tracing.py`,
`src/failure_forensics/synthetic_faults.py`, `tests/test_tracing.py`,
`tests/test_synthetic_scenarios.py`, `fixtures/oracles/*.json`.

**Interfaces:** `Tracer.capture(step_name, typed_input, operation)`;
`fault_override(name: str) -> StepOverrides`; trace inputs contain no injection
metadata.

- [ ] Write failing tests for four ordered spans, degraded/error status, nullable
  provider fields, and absence of fault labels.
- [ ] Observe the expected failures.
- [ ] Implement minimal trace capture and the three named one-step overrides.
- [ ] Rerun narrow and accumulated tests.
- [ ] Commit the verified slice.

### Task 3: Canonical JSON and SQLite query index

**Files:** `src/failure_forensics/storage.py`, `tests/test_storage.py`.

**Interfaces:** `TraceStore(root: Path)`, `save`, `load`, `list`,
`rebuild_index`; JSON remains authoritative.

- [ ] Write and run failing persistence, duplicate, filter, missing-artifact,
  malformed-JSON, and rebuild tests.
- [ ] Implement atomic sorted JSON writes and parameterized SQLite operations.
- [ ] Rerun narrow and accumulated tests.
- [ ] Commit the verified slice.

### Task 4: Blinded backward analyzer

**Files:** `src/failure_forensics/analysis.py`,
`src/failure_forensics/taxonomy.py`, `tests/test_analysis.py`.

**Interfaces:** `analyze(trace: Trace, expected: ExpectedOutcome) -> Diagnosis`;
neither argument has a fault-injection field.

- [ ] Write and run failing tests for earliest divergence and all five taxonomy
  categories.
- [ ] Implement source-grounded hallucination checks, expected-type checks, and
  later-step loss/transformation rules.
- [ ] Assert determinism and that fault names cannot affect the result.
- [ ] Rerun narrow and accumulated tests.
- [ ] Commit the verified slice.

### Task 5: Human feedback, JSONL evals, and regressions

**Files:** `src/failure_forensics/feedback.py`,
`src/failure_forensics/evals.py`, `tests/test_feedback.py`,
`tests/test_evals.py`.

**Interfaces:** `record_feedback(...) -> EvalCase`; `run_regressions(cases) ->
RegressionReport`.

- [ ] Write and observe failing confirmation, override, validation, duplicate,
  append, and resolved/still-failing tests.
- [ ] Implement stable case IDs, human-confirmed provenance, append-only JSONL,
  and current-pipeline comparisons.
- [ ] Rerun narrow and accumulated tests.
- [ ] Commit the verified slice.

### Task 6: Analytics and local explorer

**Files:** `src/failure_forensics/analytics.py`,
`src/failure_forensics/ui/view_model.py`,
`src/failure_forensics/ui/app.py`, `tests/test_analytics.py`,
`tests/test_ui_data.py`.

**Interfaces:** `build_analytics(traces, cases, regression_runs) ->
AnalyticsSnapshot`; `build_trace_view(trace, diagnosis) -> TraceView`.

- [ ] Write and observe failing aggregate and node-color/view-model tests.
- [ ] Implement deterministic metrics and UI-independent view data.
- [ ] Add a main-guarded Streamlit renderer using only local stores and service
  functions.
- [ ] Rerun narrow and accumulated tests plus an offline import smoke check.
- [ ] Commit the verified slice.

### Task 7: End-to-end harness, runbook, and final audit

**Files:** `src/failure_forensics/demo.py`, `docs/runbook.md`,
`docs/architecture.md`, final `README.md`, tests for end-to-end behavior and
socket blocking.

**Interfaces:** `run_demo(project_root: Path) -> DemoReport` writes runtime
artifacts only below `var/`.

- [ ] Write and observe a failing end-to-end test for four traces, three
  diagnoses, feedback/eval creation, regressions, and analytics.
- [ ] Implement the minimum local harness.
- [ ] Rerun narrow and accumulated tests.
- [ ] Document only commands and behavior verified in this checkout.
- [ ] Run fresh tests, format, lint, type, build/import, offline Streamlit,
  socket-blocked execution, prohibited-source/dependency audits, and Git checks.
- [ ] Commit documentation and any final verified corrections without merging
  the feature branch.
