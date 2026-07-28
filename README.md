# Failure Forensics Tool for AI Pipelines

This repository is the isolated local implementation workspace for BASWE
Project 3. It implements the authorized local core and phases 5–6 on the
`feature/local-forensics-core` branch.

The approved scope is deliberately offline and synthetic:

- Python 3.11 with a `src/` package layout
- Pydantic v2 typed pipeline contracts
- four hand-authored synthetic document fixtures
- a deterministic generator for 50 clearly labelled synthetic demo documents
- ten documented single-step fault scenarios spanning all five local categories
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
telemetry, REST APIs, cloud deployment, or public output.

Run the verified local suite with:

```bash
.venv/bin/pytest -q
```

Run the deterministic Project 3 portfolio demo with:

```bash
PYTHONPATH=src .venv/bin/python -m failure_forensics.demo
```

The command replaces only ignored `var/portfolio-demo/`, generates 50
synthetic documents, runs all 50 through the normal local pipeline, then runs
10 one-step fault examples through that same pipeline and the deterministic
analyzer. It writes 60 canonical traces, a rebuildable SQLite index, and JSON
and Markdown reports. The verified deterministic summary is
[docs/portfolio-demo-evidence.md](docs/portfolio-demo-evidence.md); the
scenario definitions are
[fixtures/demo_scenarios.json](fixtures/demo_scenarios.json).

The corpus and summary reports reproduce byte-for-byte. Trace IDs, timestamps,
and local timing values are fresh runtime evidence and therefore vary between
runs. No demo path selects Ollama or another provider.

GitHub Actions runs the locked Python 3.11 test, compile, import, and Docker
build checks for pull requests and pushes to `main` and `feature/**`. The
workflow has read-only repository permissions and does not publish artifacts,
images, releases, or deployments.

Build and run the packaged Streamlit process in strict offline health-smoke
mode:

```bash
docker build --tag failure-forensics:local .
docker volume create failure-forensics-var
docker run --detach --name failure-forensics --init \
  --network none \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --mount type=volume,source=failure-forensics-var,target=/app/var \
  --cap-drop ALL --security-opt no-new-privileges=true \
  failure-forensics:local
docker inspect --format '{{.State.Health.Status}}' failure-forensics
docker rm --force failure-forensics
```

The image installs the already-declared `ui` extra from `uv.lock` at build time
because Streamlit is the only existing long-running local entry point. It
performs no dependency download at runtime. With `--network none`, the process
and its internal health check run without a host or external route, so this
mode intentionally does not expose a browser port. Future browser or Ollama
access requires a deliberately separate network topology and endpoint/security
design; it is not part of this offline container mode. See the runbook for
logs, health inspection, data persistence, and cleanup.

Runtime traces, feedback, eval cases, and regression reports belong under the
ignored `var/` directory. The repository demo evidence is intentionally
limited to a small deterministic summary; generated corpus files, traces, the SQLite
index, and runtime reports remain ignored. Nothing in the demo is a production,
external-provider, real-document, human-data, or LLM-judgement claim. See the
runbook for exact deterministic and local-Ollama commands.

See [docs/architecture.md](docs/architecture.md) for the implemented component
and evidence boundaries, [docs/runbook.md](docs/runbook.md) for verified local
operation, [docs/design.md](docs/design.md) for the approved design, and
[docs/superpowers/plans/2026-07-27-failure-forensics.md](docs/superpowers/plans/2026-07-27-failure-forensics.md)
for the test-first implementation sequence.
