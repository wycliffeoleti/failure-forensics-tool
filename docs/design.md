# Local Failure Forensics Design

## Purpose and evidence boundary

This project implements the system described on pages 9–11 of the BASWE AI
Engineering Projects Guide as a local deterministic simulation. It is intended
to make multi-step pipeline failures inspectable without implying that an LLM,
provider telemetry, or remote observability backend participated.

Only explicitly labelled synthetic text is accepted by the fixture and demo
harnesses. The initial fixtures are hand-authored; the portfolio corpus has
separate deterministic-generator provenance. Prompt, raw-response, and token
fields remain nullable for deterministic spans. An explicit local Ollama
summary records these fields with local provenance. Confidence values are
rule/schema signals, not model self-assessments.

## Architecture

The core is a four-step typed pipeline:

1. intake normalizes a raw synthetic document;
2. extraction produces names, dates, monetary amounts, and key terms;
3. classification selects contract, invoice, report, or correspondence;
4. summarization produces a document-type-specific structured summary.

Every run creates one trace with four ordered custom spans. Each span retains
serialized typed input and output, timing, deterministic confidence, errors,
and explicit provider-field provenance. Full traces are written atomically as
canonical JSON. SQLite stores only query metadata and a path to the JSON
artifact, so the index can be rebuilt without losing evidence.

The backward analyzer receives a completed trace and a typed expected outcome.
It does not receive fault-injection names or fault metadata. It compares the
observable span outputs to source-grounded invariants and expected outcomes,
then reports the earliest meaningful divergence with a category and evidence
chain.

Human feedback confirms or overrides that diagnosis and supplies a corrected
output. Only records with a non-empty reviewer and correction become JSONL
evaluation cases. Regression evaluation reruns the current deterministic
pipeline and compares the affected step with the confirmed correction.

The Streamlit explorer is a thin local view over the service layer. UI data
preparation remains independent of Streamlit so it is testable without a
browser or server.

## Synthetic failures

There are four original hand-authored scenarios: one healthy contract and
three failure scenarios. The portfolio increment adds a deterministic
50-document corpus and 10 demo-only failures spanning the supported document
types, pipeline steps, and all five taxonomy categories. Each failure scenario
declares exactly one named fault injection in oracle metadata. The harness
converts that name into one step override. Neither the name nor the oracle
metadata is serialized into a trace or passed to the analyzer.

The taxonomy is:

- `extraction_hallucination`
- `misclassification`
- `propagation_error`
- `prompt_failure`
- `context_loss`

The three fixture failures exercise representative categories. Analyzer unit
tests and the 10 portfolio scenarios cover all five categories using
observable trace differences, without revealing injected fault labels to the
analyzer.

## Runtime data and safety

All generated traces, SQLite files, feedback JSONL, and regression reports live
under ignored `var/`. Committed fixtures contain synthetic content only.

The default application path uses no socket and makes no network call. The
optional Ollama adapter uses stdlib HTTP only after explicit selection, and its
allowlist is fixed to `127.0.0.1:11434`. There are no credentials, hardcoded
secrets, external provider SDKs/calls, LangChain, OpenTelemetry SDK/exporters,
REST endpoints, Docker assets, CI workflows, or deployment configuration.

## Errors and status

A span is healthy, degraded, or failed. A deterministic confidence below the
documented threshold marks a successful span degraded. A caught exception
marks the span failed and stops subsequent pipeline execution. The trace status
is failed if a step errors, degraded if any completed step is degraded, and
success otherwise.

Storage rejects duplicate trace IDs and malformed or missing canonical
artifacts. Feedback rejects blank reviewers, empty corrections, unconfirmed
diagnoses without an explicit override, and duplicate evaluation cases.

## Verification strategy

Implementation proceeds in vertical red-green slices. Each slice records the
targeted test command and expected missing-feature failure before production
code is written, then reruns the narrow test and full suite. Final verification
includes pytest, formatting, lint, type checking available through declared
local dependencies, package build/import checks, an offline Streamlit import,
a socket-blocked core execution, prohibited-dependency/source audits, Git
history, and remote configuration.
