from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from .analysis import Diagnosis, StepName
from .models import (
    ClassificationOutput,
    ExtractionOutput,
    IntakeOutput,
    RawDocument,
    StrictModel,
    SummaryOutput,
)
from .taxonomy import FailureCategory
from .tracing import Trace


class FeedbackAction(StrEnum):
    FLAGGED = "flagged"
    CONFIRMED = "confirmed"
    OVERRIDDEN = "overridden"


class FeedbackRecord(StrictModel):
    feedback_id: str = Field(pattern=r"^feedback_[0-9a-f]{24}$")
    created_at: datetime
    source_trace_id: UUID
    action: Literal[FeedbackAction.FLAGGED]
    reviewer: str = Field(min_length=1)
    note: str = Field(min_length=1)
    analyzer_diagnosis: Diagnosis


class EvalCase(StrictModel):
    case_id: str = Field(pattern=r"^eval_[0-9a-f]{24}$")
    created_at: datetime
    source_trace_id: UUID
    action: Literal[
        FeedbackAction.CONFIRMED,
        FeedbackAction.OVERRIDDEN,
    ]
    reviewer: str = Field(min_length=1)
    provenance: Literal["human_confirmed"] = "human_confirmed"
    original_input: RawDocument
    failing_step: StepName
    observed_output: dict[str, Any] | None
    corrected_output: dict[str, Any]
    confirmed_category: FailureCategory
    analyzer_diagnosis: Diagnosis


def _stable_id(prefix: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _reviewer(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("Reviewer must not be blank.")
    return normalized


def flag_diagnosis(
    trace: Trace,
    diagnosis: Diagnosis,
    *,
    reviewer: str,
    note: str,
) -> FeedbackRecord:
    normalized_reviewer = _reviewer(reviewer)
    normalized_note = note.strip()
    if not normalized_note:
        raise ValueError("Flag note must not be blank.")
    identity = {
        "source_trace_id": str(trace.trace_id),
        "action": FeedbackAction.FLAGGED.value,
        "reviewer": normalized_reviewer,
        "note": normalized_note,
        "analyzer_diagnosis": diagnosis.model_dump(mode="json"),
    }
    return FeedbackRecord(
        feedback_id=_stable_id("feedback", identity),
        created_at=datetime.now(timezone.utc),
        source_trace_id=trace.trace_id,
        action=FeedbackAction.FLAGGED,
        reviewer=normalized_reviewer,
        note=normalized_note,
        analyzer_diagnosis=diagnosis,
    )


_STEP_OUTPUT_TYPES = {
    "intake": IntakeOutput,
    "extraction": ExtractionOutput,
    "classification": ClassificationOutput,
    "summarization": SummaryOutput,
}


def record_feedback(
    trace: Trace,
    diagnosis: Diagnosis,
    *,
    reviewer: str,
    corrected_output: dict[str, Any],
    confirmed: bool = True,
    override_step: StepName | None = None,
    override_category: FailureCategory | None = None,
) -> EvalCase:
    normalized_reviewer = _reviewer(reviewer)
    if not corrected_output:
        raise ValueError("Corrected output must not be empty.")
    if confirmed and (override_step is not None or override_category is not None):
        raise ValueError("Confirmed feedback cannot include overrides.")
    if not confirmed and override_step is None and override_category is None:
        raise ValueError(
            "Unconfirmed feedback requires an explicit step or category override."
        )

    failing_step = override_step or diagnosis.earliest_divergent_step
    confirmed_category = override_category or diagnosis.category
    output_type = _STEP_OUTPUT_TYPES[failing_step]
    try:
        typed_correction = output_type.model_validate(corrected_output)
    except Exception as exc:
        raise ValueError(
            f"Correction is not a valid {failing_step} output."
        ) from exc

    try:
        original_input = RawDocument.model_validate(trace.spans[0].input)
    except (IndexError, ValueError) as exc:
        raise ValueError(
            "Trace does not retain a valid original document input."
        ) from exc
    affected_span = next(
        (span for span in trace.spans if span.step_name == failing_step),
        None,
    )
    observed_output = affected_span.output if affected_span is not None else None
    normalized_correction = typed_correction.model_dump(mode="json")
    action = (
        FeedbackAction.CONFIRMED
        if confirmed
        else FeedbackAction.OVERRIDDEN
    )
    identity = {
        "source_trace_id": str(trace.trace_id),
        "failing_step": failing_step,
        "corrected_output": normalized_correction,
        "confirmed_category": confirmed_category.value,
    }
    return EvalCase(
        case_id=_stable_id("eval", identity),
        created_at=datetime.now(timezone.utc),
        source_trace_id=trace.trace_id,
        action=action,
        reviewer=normalized_reviewer,
        original_input=original_input,
        failing_step=failing_step,
        observed_output=observed_output,
        corrected_output=normalized_correction,
        confirmed_category=confirmed_category,
        analyzer_diagnosis=diagnosis,
    )


class FeedbackStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, record: FeedbackRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            record.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        descriptor = os.open(
            self.path,
            os.O_APPEND | os.O_CREAT | os.O_WRONLY,
            0o600,
        )
        try:
            os.write(descriptor, f"{serialized}\n".encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def list(self) -> list[FeedbackRecord]:
        if not self.path.exists():
            return []
        return [
            FeedbackRecord.model_validate_json(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line
        ]

