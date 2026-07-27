# Failure Forensics Tool for AI Pipelines

This repository is the isolated local implementation workspace for BASWE
Project 3. The initial commit contains design documentation only. Executable
behavior is implemented and verified on a local feature branch.

The approved scope is deliberately offline and synthetic:

- Python 3.11 with a `src/` package layout
- Pydantic v2 typed pipeline contracts
- four hand-authored synthetic document scenarios
- custom local traces stored as canonical JSON with a SQLite index
- deterministic backward analysis and human-confirmed evaluation cases
- an optional local Streamlit explorer

Provider calls, provider SDKs, credentials, LLM-as-judge scoring, remote
telemetry, REST APIs, Docker, CI, deployment, and public output are out of
scope.

See [docs/design.md](docs/design.md) for the approved design and
[docs/superpowers/plans/2026-07-27-failure-forensics.md](docs/superpowers/plans/2026-07-27-failure-forensics.md)
for the test-first implementation sequence.
