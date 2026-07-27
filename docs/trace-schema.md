# Trace Schema

The canonical artifact is one JSON object per pipeline run.

## Trace

- `trace_id`: UUID
- `created_at`: timezone-aware UTC timestamp
- `status`: `success`, `degraded`, or `failure`
- `spans`: exactly the completed ordered spans
- `final_output`: structured summary or null after an exception
- `final_score`: deterministic integer quality signal from 1 through 5

## Span

- `span_id`: UUID
- `trace_id`: parent UUID
- `sequence`: zero-based step order
- `step_name`: intake, extraction, classification, or summarization
- `status`: healthy, degraded, or failure
- `started_at`, `ended_at`: timezone-aware UTC timestamps
- `latency_ms`: non-negative measured local elapsed time
- `input`, `output`: JSON-compatible typed values
- `prompt`, `raw_response`, `token_count`: null in local deterministic mode
- `provider_fields_provenance`: `unavailable`
- `confidence`: deterministic integer quality signal from 1 through 5
- `confidence_provenance`: `deterministic_rule`
- `error`: normalized local error details or null

JSON is emitted with sorted keys and stable compact separators. Volatile IDs
and timing values naturally differ between runs; typed pipeline values and
analysis results are deterministic for the same inputs and step overrides.

SQLite is a disposable query index containing trace ID, timestamp, status,
final score, and canonical artifact path. It is not the evidence source.
