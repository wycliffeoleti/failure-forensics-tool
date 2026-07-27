from __future__ import annotations

from pathlib import Path

from failure_forensics.models import ClassificationOutput, DocumentType, RawDocument
from failure_forensics.pipeline import StepOverrides, run_pipeline
from failure_forensics.tracing import (
    ConfidenceProvenance,
    ProviderFieldsProvenance,
    SpanStatus,
    TraceStatus,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "documents"


def load_document(name: str = "healthy_contract.json") -> RawDocument:
    return RawDocument.model_validate_json((FIXTURES / name).read_text())


def test_run_pipeline_captures_four_ordered_typed_local_spans() -> None:
    trace = run_pipeline(load_document())

    assert trace.status is TraceStatus.SUCCESS
    assert [span.step_name for span in trace.spans] == [
        "intake",
        "extraction",
        "classification",
        "summarization",
    ]
    assert [span.sequence for span in trace.spans] == [0, 1, 2, 3]
    assert all(span.trace_id == trace.trace_id for span in trace.spans)
    assert all(span.status is SpanStatus.HEALTHY for span in trace.spans)
    assert all(span.latency_ms >= 0 for span in trace.spans)
    assert all(span.started_at <= span.ended_at for span in trace.spans)

    for span in trace.spans:
        assert span.prompt is None
        assert span.raw_response is None
        assert span.token_count is None
        assert (
            span.provider_fields_provenance
            is ProviderFieldsProvenance.UNAVAILABLE
        )
        assert span.confidence == 5
        assert (
            span.confidence_provenance
            is ConfidenceProvenance.DETERMINISTIC_RULE
        )
        assert span.error is None

    assert trace.spans[0].input["document_id"] == "doc-healthy-contract"
    assert trace.spans[0].output["char_count"] == 213
    assert trace.spans[1].input == trace.spans[0].output
    assert trace.spans[2].input["accepted"] == trace.spans[0].output
    assert trace.spans[2].input["entities"] == trace.spans[1].output
    assert trace.final_output == trace.spans[-1].output
    assert trace.final_score == 5


def test_low_deterministic_confidence_degrades_span_and_trace() -> None:
    def uncertain_classification(*_args: object) -> ClassificationOutput:
        return ClassificationOutput(
            document_type=DocumentType.CONTRACT,
            confidence=2,
            rationale="Deterministic test override.",
        )

    trace = run_pipeline(
        load_document(),
        StepOverrides(classification=uncertain_classification),
    )

    assert trace.status is TraceStatus.DEGRADED
    assert trace.spans[2].status is SpanStatus.DEGRADED
    assert trace.spans[2].confidence == 2
    assert trace.final_score == 2
    assert len(trace.spans) == 4


def test_caught_step_error_is_normalized_and_stops_later_steps() -> None:
    def broken_extraction(*_args: object) -> None:
        raise ValueError("synthetic local extraction failure")

    trace = run_pipeline(
        load_document(),
        StepOverrides(extraction=broken_extraction),
    )

    assert trace.status is TraceStatus.FAILURE
    assert [span.step_name for span in trace.spans] == ["intake", "extraction"]
    assert trace.spans[-1].status is SpanStatus.FAILURE
    assert trace.spans[-1].confidence == 1
    assert trace.spans[-1].output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "ValueError"
    assert trace.spans[-1].error.message == "synthetic local extraction failure"
    assert trace.final_output is None
    assert trace.final_score == 1


def test_invalid_intake_return_is_normalized_and_stops_later_steps() -> None:
    def invalid_intake(*_args: object) -> None:
        return None

    trace = run_pipeline(
        load_document(),
        StepOverrides(intake=invalid_intake),
    )

    assert trace.status is TraceStatus.FAILURE
    assert [span.step_name for span in trace.spans] == ["intake"]
    assert trace.spans[-1].status is SpanStatus.FAILURE
    assert trace.spans[-1].confidence == 1
    assert trace.spans[-1].output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "TypeError"
    assert trace.final_output is None
    assert trace.final_score == 1


def test_invalid_later_step_return_is_normalized_at_that_step() -> None:
    def invalid_extraction(*_args: object) -> RawDocument:
        return load_document()

    trace = run_pipeline(
        load_document(),
        StepOverrides(extraction=invalid_extraction),
    )

    assert trace.status is TraceStatus.FAILURE
    assert [span.step_name for span in trace.spans] == ["intake", "extraction"]
    assert trace.spans[-1].status is SpanStatus.FAILURE
    assert trace.spans[-1].confidence == 1
    assert trace.spans[-1].output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "TypeError"
    assert trace.final_output is None
    assert trace.final_score == 1


def test_invalid_classification_return_is_normalized_at_that_step() -> None:
    def invalid_classification(*_args: object) -> RawDocument:
        return load_document()

    trace = run_pipeline(
        load_document(),
        StepOverrides(classification=invalid_classification),
    )

    assert trace.status is TraceStatus.FAILURE
    assert [span.step_name for span in trace.spans] == [
        "intake",
        "extraction",
        "classification",
    ]
    assert trace.spans[-1].status is SpanStatus.FAILURE
    assert trace.spans[-1].output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "TypeError"
    assert trace.final_output is None
    assert trace.final_score == 1


def test_invalid_summarization_return_is_normalized_at_that_step() -> None:
    def invalid_summarization(*_args: object) -> ClassificationOutput:
        return ClassificationOutput(
            document_type=DocumentType.CONTRACT,
            confidence=5,
            rationale="Wrong typed return for regression coverage.",
        )

    trace = run_pipeline(
        load_document(),
        StepOverrides(summarization=invalid_summarization),
    )

    assert trace.status is TraceStatus.FAILURE
    assert [span.step_name for span in trace.spans] == [
        "intake",
        "extraction",
        "classification",
        "summarization",
    ]
    assert trace.spans[-1].status is SpanStatus.FAILURE
    assert trace.spans[-1].output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "TypeError"
    assert trace.final_output is None
    assert trace.final_score == 1
