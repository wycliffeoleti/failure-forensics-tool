# Failure Forensics Tool for AI Pipelines

This repository is the isolated local implementation workspace for BASWE
Project 3. It implements the authorized local core and phases 5–6 on the
`feature/local-forensics-core` branch.

The approved scope is deliberately offline and synthetic:

- Python 3.11 with a `src/` package layout
- Pydantic v2 typed pipeline contracts
- four hand-authored synthetic document scenarios
- custom local traces stored as canonical JSON with a SQLite index
- deterministic backward analysis
- append-only flags and human-confirmed or explicitly overridden eval cases
- deterministic current-pipeline regressions and local analytics
- an optional local Streamlit explorer over a UI-independent view model
- an opt-in Ollama summarization adapter fixed to
  `http://127.0.0.1:11434` and `qwen3.5:9b-64k`

The default remains fully deterministic and offline. No socket is opened unless
callers explicitly pass `RuntimeConfig(adapter=RuntimeAdapter.OLLAMA)`. The
project has no API keys, external providers, LLM-as-judge scoring, remote
telemetry, REST APIs, Docker, CI, deployment, or public output.

Run the verified local suite with:

```bash
.venv/bin/pytest -q
```

Runtime traces, feedback, eval cases, and regression reports belong under the
ignored `var/` directory. The current checkout contains no Task 7 demo harness
and makes no production, external-provider, or real-world dataset claim. See
the runbook for explicit deterministic and local-Ollama commands.

See [docs/architecture.md](docs/architecture.md) for the implemented component
and evidence boundaries, [docs/runbook.md](docs/runbook.md) for verified local
operation, [docs/design.md](docs/design.md) for the approved design, and
[docs/superpowers/plans/2026-07-27-failure-forensics.md](docs/superpowers/plans/2026-07-27-failure-forensics.md)
for the test-first implementation sequence.
