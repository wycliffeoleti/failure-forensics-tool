# Local Failure Forensics Architecture

## Scope and claim boundary

This repository is a deterministic-by-default simulation of failure forensics
for a four-step AI-style document pipeline. It demonstrates typed contracts,
local trace evidence, blinded rule-based diagnosis, human review, regression
tracking, and a thin local explorer. An explicitly selected adapter can use one
Ollama model on the fixed loopback endpoint for the summarization step only.

It has no external provider, production traffic, remote tracing, autonomous
evaluator, REST service, cloud storage, or public deployment. All committed
documents are hand-authored synthetic fixtures. Timing values measure local
execution, including local Ollama latency when that adapter is selected.

## Component flow

```text
synthetic RawDocument
        |
        v
intake -> extraction -> classification -> summarization
                                    deterministic (default)
                                      or local Ollama (explicit)
        | one custom local span per completed/failed step
        v
canonical trace JSON  <---->  rebuildable SQLite query index
        |
        +---- reviewed ExpectedOutcome -> blinded deterministic Diagnosis
                                              |
                         +--------------------+--------------------+
                         |                                         |
                         v                                         v
                append-only flag                       confirm or override
                feedback JSONL                          with typed correction
                                                                  |
                                                                  v
                                                     append-only eval JSONL
                                                                  |
                                                                  v
                                                   current pipeline rerun
                                                                  |
                                                                  v
                                                deterministic regression JSONL
                                                                  |
                                                                  v
                                                       aggregate analytics
```

The portfolio-demo evidence path reuses the same components:

```text
deterministic generator -> 50 labelled synthetic RawDocuments
                                  |
                                  +-> 50 normal run_pipeline traces
                                  |
10 one-step scenario overrides --+-> 10 faulted run_pipeline traces
                                                      |
typed baseline expectation + blinded trace ----------+-> analyze
                                                               |
                                                               v
                                              deterministic JSON/Markdown report
```

The demo stores all 60 traces in the same canonical trace store. It does not
create feedback, human-confirmed eval cases, provider calls, or model
judgements.

The optional Streamlit renderer uses `LocalExplorer` for every read and write.
Trace-node construction, colors, and evidence mapping live in a
UI-independent view model and are covered without a browser.

## Evidence and storage

`TraceStore` writes each trace as sorted, compact canonical JSON under
`<root>/traces/`. SQLite contains only query fields and the relative artifact
path. Canonical JSON remains authoritative; the index can be rebuilt from
those artifacts.

Deterministic spans retain unavailable provider fields. A successful local
Ollama summary span retains its prompt, response text, token count when Ollama
reports both counts, `local_ollama` provenance, and a conservative confidence
of 3 based only on schema validation. This confidence is not a quality score.

Flags are append-only `FeedbackRecord` lines. A flag does not become evaluation
data. A confirmation or explicit override becomes an `EvalCase` only when it
has a non-blank reviewer and a non-empty correction that validates as the
affected step's typed output.

Evaluation case IDs are SHA-256-derived from the source trace, reviewed step,
reviewed category, and normalized corrected output. Human reviewer and
timestamp do not change identity. This makes a repeated equivalent review a
detectable duplicate.

Regression evaluation reruns the current unmodified deterministic pipeline
with the original synthetic `RawDocument`. It compares the full affected-step
JSON object with the reviewed correction. The outcome is `resolved` only for
an exact typed match; a changed rationale or any other field remains
`still_failing`. Cases and results are sorted by stable case ID, and report IDs
are content-derived.

Analytics count:

- trace status and mean deterministic final score;
- human-reviewed cases by confirmed category and affected step;
- resolved and still-failing results across the supplied stored regression
  reports.

The aggregate regression rate is historical across stored unique report
states, not a claim about production quality or model accuracy.

## Diagnosis and view semantics

The analyzer receives a trace and a reviewed expected outcome. Neither model
accepts fault-injection metadata. Rules walk backward-compatible observable
evidence in pipeline order and return the earliest meaningful divergence.

The explorer maps the four known steps as follows:

- green: observed before the earliest divergence;
- red: earliest divergence, or an earlier explicit failed span;
- amber: observed downstream of the earliest divergence, or degraded;
- gray: not run.

These colors communicate deterministic local analysis, not probabilistic model
confidence.

## Local trust boundary and limitations

Generated runtime files belong below ignored `var/` by convention. Stores do
not redact inputs; only synthetic data is authorized by the current governance
policy. JSONL appends are intended for one local reviewer process. They use
append writes and duplicate checks but do not implement multi-process
transactions or access control.

`RuntimeConfig()` selects deterministic operation and performs no I/O. Ollama
must be selected explicitly; its stdlib HTTP transport rejects every URL except
`http://127.0.0.1:11434/api/tags` and `/api/generate`, disables proxy use, and
accepts only `qwen3.5:9b-64k`. The adapter checks model availability before
generation. Failure is recorded rather than silently changing backends. The
model output is nondeterministic in practice despite temperature 0 and seed 0,
and typed JSON validity does not establish factual correctness.

The Streamlit page can reuse a diagnosis embedded in an existing eval case. For
an unreviewed trace, the reviewer pastes a local expected-outcome JSON object;
the strict model rejects extra fields such as fault labels. The page then
supports flag, confirm, override, regression, and aggregate views using local
files only.
