from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from enum import StrEnum
from time import perf_counter
from typing import Any, Literal, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from .models import (
    ClassificationOutput,
    ExtractionOutput,
    IntakeOutput,
    StrictModel,
    SummaryOutput,
)


class TraceStatus(StrEnum):
    SUCCESS = "success"
    DEGRADED = "degraded"
    FAILURE = "failure"


class SpanStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    FAILURE = "failure"


class ProviderFieldsProvenance(StrEnum):
    UNAVAILABLE = "unavailable"


class ConfidenceProvenance(StrEnum):
    DETERMINISTIC_RULE = "deterministic_rule"


class LocalError(StrictModel):
    error_type: str = Field(min_length=1)
    message: str = Field(min_length=1)


class Span(StrictModel):
    span_id: UUID
    trace_id: UUID
    sequence: int = Field(ge=0)
    step_name: Literal[
        "intake", "extraction", "classification", "summarization"
    ]
    status: SpanStatus
    started_at: datetime
    ended_at: datetime
    latency_ms: float = Field(ge=0)
    input: dict[str, Any]
    output: dict[str, Any] | None
    prompt: None = None
    raw_response: None = None
    token_count: None = None
    provider_fields_provenance: ProviderFieldsProvenance = (
        ProviderFieldsProvenance.UNAVAILABLE
    )
    confidence: int = Field(ge=1, le=5)
    confidence_provenance: ConfidenceProvenance = (
        ConfidenceProvenance.DETERMINISTIC_RULE
    )
    error: LocalError | None = None


class Trace(StrictModel):
    trace_id: UUID
    created_at: datetime
    status: TraceStatus
    spans: list[Span]
    final_output: dict[str, Any] | None
    final_score: int = Field(ge=1, le=5)


CapturedModel = TypeVar("CapturedModel", bound=BaseModel)

_EXPECTED_OUTPUT_TYPES: dict[str, type[BaseModel]] = {
    "intake": IntakeOutput,
    "extraction": ExtractionOutput,
    "classification": ClassificationOutput,
    "summarization": SummaryOutput,
}


def _json_object(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return {
        key: (
            item.model_dump(mode="json")
            if isinstance(item, BaseModel)
            else item
        )
        for key, item in value.items()
    }


def _deterministic_confidence(output: BaseModel) -> int:
    if isinstance(output, ClassificationOutput):
        return output.confidence
    return 5


class Tracer:
    _DEGRADED_BELOW = 3

    def __init__(self) -> None:
        self.trace_id = uuid4()
        self.created_at = datetime.now(timezone.utc)
        self.spans: list[Span] = []

    def capture(
        self,
        step_name: Literal[
            "intake", "extraction", "classification", "summarization"
        ],
        typed_input: BaseModel | dict[str, Any],
        operation: Callable[[], CapturedModel],
    ) -> CapturedModel:
        started_at = datetime.now(timezone.utc)
        started_counter = perf_counter()
        try:
            output = operation()
            expected_output_type = _EXPECTED_OUTPUT_TYPES[step_name]
            if not isinstance(output, expected_output_type):
                raise TypeError(
                    f"{step_name} returned {type(output).__name__}; "
                    f"expected {expected_output_type.__name__}"
                )
            confidence = _deterministic_confidence(output)
            serialized_output = output.model_dump(mode="json")
        except Exception as exc:
            ended_at = datetime.now(timezone.utc)
            self.spans.append(
                Span(
                    span_id=uuid4(),
                    trace_id=self.trace_id,
                    sequence=len(self.spans),
                    step_name=step_name,
                    status=SpanStatus.FAILURE,
                    started_at=started_at,
                    ended_at=ended_at,
                    latency_ms=(perf_counter() - started_counter) * 1000,
                    input=_json_object(typed_input),
                    output=None,
                    confidence=1,
                    error=LocalError(
                        error_type=type(exc).__name__,
                        message=str(exc) or type(exc).__name__,
                    ),
                )
            )
            raise

        ended_at = datetime.now(timezone.utc)
        status = (
            SpanStatus.DEGRADED
            if confidence < self._DEGRADED_BELOW
            else SpanStatus.HEALTHY
        )
        self.spans.append(
            Span(
                span_id=uuid4(),
                trace_id=self.trace_id,
                sequence=len(self.spans),
                step_name=step_name,
                status=status,
                started_at=started_at,
                ended_at=ended_at,
                latency_ms=(perf_counter() - started_counter) * 1000,
                input=_json_object(typed_input),
                output=serialized_output,
                confidence=confidence,
            )
        )
        return output

    def finish(self, final_output: BaseModel | None) -> Trace:
        if any(span.status is SpanStatus.FAILURE for span in self.spans):
            status = TraceStatus.FAILURE
        elif any(span.status is SpanStatus.DEGRADED for span in self.spans):
            status = TraceStatus.DEGRADED
        else:
            status = TraceStatus.SUCCESS

        return Trace(
            trace_id=self.trace_id,
            created_at=self.created_at,
            status=status,
            spans=self.spans,
            final_output=(
                final_output.model_dump(mode="json")
                if final_output is not None
                else None
            ),
            final_score=min(
                (span.confidence for span in self.spans),
                default=1,
            ),
        )
