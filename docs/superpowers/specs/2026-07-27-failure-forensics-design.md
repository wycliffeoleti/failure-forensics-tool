# Failure Forensics Tool Design Specification

The approved design is defined in [../../design.md](../../design.md), with
schema, taxonomy, and dataset details in the neighboring documents. This
specification records that the authoritative BASWE pages 9–11 are implemented
through the user's finalized local-only decisions:

- Python 3.11, `src/` layout, Pydantic v2, pytest, stdlib JSON/SQLite;
- optional Streamlit UI and no other runtime framework;
- four hand-authored synthetic fixtures;
- deterministic typed pipeline with one named injection per failure scenario;
- injection metadata confined to the fixture oracle boundary;
- custom spans, canonical JSON evidence, and a rebuildable SQLite index;
- blinded deterministic backward analysis;
- human-confirmed JSONL feedback cases, regression tracking, analytics;
- local documentation and runbook only.

Deferred or prohibited scope is external-provider integration, external network
calls, LLM-as-judge, LangChain, OpenTelemetry SDK/export, REST, Docker, CI,
remotes, pushes, deployment, and public output. A later authorization adds only
an opt-in Ollama summarization adapter fixed to `127.0.0.1:11434`; it does not
change the default deterministic runtime or the other prohibitions.
