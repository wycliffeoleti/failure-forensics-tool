# Local Runbook

## Verified environment

This checkout was verified with Python 3.11 and the existing local `.venv`.
The current environment contains Pydantic and pytest. Streamlit is declared as
the optional `ui` extra and present in `uv.lock`, but it is not installed in
the current `.venv`; therefore a browser/server launch is not claimed as
verified here.

Docker client 29.6.2 is present, but this session cannot access the configured
daemon socket (`/var/run/docker.sock`). The image build and container
build/run/health/log lifecycle are therefore not claimed as verified here.

The local Ollama health endpoint returned HTTP 200 with
`qwen3.5:9b-64k` available, and one integration run over the committed synthetic
contract completed successfully. Normal automated tests use a fake transport
and do not require Ollama.

The deterministic commands require no provider, credential, network, REST
service, container, cloud resource, or remote Git operation. The optional
adapter talks only to an already installed local Ollama process over loopback.

## Run the verified checks

From the repository root:

```bash
.venv/bin/pytest -q
.venv/bin/python -m compileall -q src
PYTHONPATH=src .venv/bin/python -c \
  'import failure_forensics.analytics; import failure_forensics.evals; import failure_forensics.feedback; import failure_forensics.ui.app; import failure_forensics.ui.view_model'
git diff --check
```

## Deterministic/offline runtime (default)

No runtime configuration is needed. `run_pipeline(document)` uses all four
deterministic steps. Passing a transport does not activate it; only an explicit
`ollama` selection can do that. This is the reliable fallback when Ollama is
stopped, unavailable, or not wanted.

## Optional local Ollama summarization

Prerequisites are an already installed Ollama executable and the approved local
model. Installation is outside this repository. Starting or pulling a model
may consume local compute, disk, and (for a pull) network bandwidth; do those
steps only when authorized:

```bash
ollama serve
ollama pull qwen3.5:9b-64k
ollama list
curl --noproxy '*' --fail --silent \
  http://127.0.0.1:11434/api/tags
```

Confirm that the tags response includes the exact name `qwen3.5:9b-64k` before
an integration run. In a second shell from the repository root, use only a
synthetic fixture:

```bash
PYTHONPATH=src .venv/bin/python - <<'PY'
from pathlib import Path

from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from failure_forensics.runtime import RuntimeAdapter, RuntimeConfig

document = RawDocument.model_validate_json(
    Path("fixtures/documents/healthy_contract.json").read_text()
)
trace = run_pipeline(
    document,
    runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
)
print(trace.status.value)
print(trace.final_output)
PY
```

Only summarization is model-backed; intake, extraction, and classification stay
deterministic. The adapter first checks `/api/tags`, then calls `/api/generate`
with JSON mode, `think=false`, temperature 0, and seed 0. The endpoint and model
cannot be redirected through configuration, proxies are disabled, and no API
key is used. If health, model availability, protocol, or strict `SummaryOutput`
validation fails, the summary span fails; there is no silent fallback after an
explicit Ollama selection. Rerun without `runtime=` for deterministic fallback.

Local model output can still vary, omit facts, or produce plausible errors.
Schema validation proves shape only. Prompt and raw response are retained in
the in-memory trace and will be saved with that trace, so do not use real or
confidential documents.

The app import is intentionally valid without Streamlit. The renderer imports
the optional package only inside `run_app()`.

`uv run` was not used for final verification because the managed environment
does not permit uv to write its default cache. This is an environment
constraint, not a test failure.

## Local runtime layout

Use `var/` as the explorer root:

```text
var/
├── traces/<trace-id>.json
├── trace-index.sqlite3
├── feedback.jsonl
├── eval-cases.jsonl
└── regression-runs.jsonl
```

The directory is ignored by Git. Do not place real, personal, employer,
customer, or confidential documents there under the current dataset policy.

## Write and inspect a local trace

The repository does not include an authorized Task 7 demo or seed command.
Call the local service layer from Python code or a test, then save the returned
trace:

```python
from pathlib import Path

from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from failure_forensics.storage import TraceStore

document = RawDocument.model_validate_json(
    Path("fixtures/documents/healthy_contract.json").read_text()
)
trace = run_pipeline(document)
TraceStore(Path("var")).save(trace)
```

Repeatedly saving the same trace ID is rejected. A new pipeline call creates a
new trace ID.

## Review workflow

1. Load a trace from `TraceStore`.
2. Obtain a `Diagnosis` by calling `analyze(trace, reviewed_expected)`.
3. Optionally call `LocalExplorer.flag(...)`; this appends feedback only.
4. Call `LocalExplorer.review(...)` with `confirmed=True` to accept the
   diagnosis, or `confirmed=False` plus an explicit step/category override.
5. Supply the complete corrected output for the reviewed step. Partial or
   structurally invalid JSON is rejected.
6. Call `LocalExplorer.run_regressions()` to rerun all saved eval cases through
   the current pipeline.
7. Call `LocalExplorer.analytics()` for the local aggregate snapshot.

All review writes are append-only. To correct an accidental runtime record,
stop and preserve the JSONL file for audit before making any manual local
change; there is no delete or edit API.

## Optional Streamlit renderer

If the declared `ui` extra has already been installed from approved local
artifacts, start the renderer with:

```bash
PYTHONPATH=src .venv/bin/streamlit run \
  src/failure_forensics/ui/app.py
```

The page reads and writes only `var/` by default. Do not expose the process to
a public interface. Installation and browser launch were intentionally not
performed in the current restricted checkout, so this command is documented
as the declared entry point rather than a verified launch result.

## Offline Docker renderer health smoke

The image packages the existing Streamlit entry point and installs the
already-declared `ui` extra from `uv.lock` during the build. This is
intentionally larger than the deterministic core environment; no new project
dependency was added. Building needs access to the pinned image and locked
Python package sources. Running the completed image performs no downloads and
contacts no provider.

From the repository root:

```bash
docker build --tag failure-forensics:local .
docker volume create failure-forensics-var
docker run --detach --name failure-forensics --init \
  --network none \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --mount type=volume,source=failure-forensics-var,target=/app/var \
  --cap-drop ALL --security-opt no-new-privileges=true \
  failure-forensics:local
```

No port is published: `--network none` leaves only the container's own loopback
interface for Streamlit and its health check. The process runs as numeric
UID/GID `10001`, the root filesystem is read-only, `/tmp` is an ephemeral
restricted filesystem, all Linux capabilities are dropped, and persistent
explorer data stays in the named volume. Check the process and internal
Streamlit health status:

```bash
docker inspect --format '{{json .State.Health}}' failure-forensics
docker logs failure-forensics
```

This strict offline topology intentionally provides no route from a host
browser and no route to a host or sidecar Ollama service. Future interactive
browser or Ollama access requires a deliberately separate network topology and
endpoint/security design; it is not part of this offline container mode.

Stop and remove the container:

```bash
docker rm --force failure-forensics
```

The named volume is retained deliberately. After confirming its local
synthetic records are no longer needed, remove it separately:

```bash
docker volume rm failure-forensics-var
```

## Recovery and diagnostics

If the SQLite index is missing or stale, canonical trace JSON is still the
evidence source:

```python
from pathlib import Path
from failure_forensics.storage import TraceStore

count = TraceStore(Path("var")).rebuild_index()
print(count)
```

Malformed, non-canonical, missing, or mismatched artifacts raise explicit
storage errors. Malformed JSONL raises an explicit eval-store error rather than
silently skipping evidence.

An unchanged regression report has the same content-derived ID. Appending it
again is rejected; this prevents identical local states from appearing as new
history.
