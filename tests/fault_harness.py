from __future__ import annotations

from datetime import date
from decimal import Decimal

from failure_forensics.models import (
    ClassificationOutput,
    DocumentType,
    ExtractionOutput,
    IntakeOutput,
    SummaryOutput,
)
from failure_forensics.pipeline import StepOverrides, extract, summarize


def _classify_notice_as_report(
    _accepted: IntakeOutput,
    _entities: ExtractionOutput,
) -> ClassificationOutput:
    return ClassificationOutput(
        document_type=DocumentType.REPORT,
        confidence=5,
        rationale="Deterministic report marker override.",
    )


def _invent_missing_contract_date(
    accepted: IntakeOutput,
) -> ExtractionOutput:
    extracted = extract(accepted)
    return extracted.model_copy(update={"dates": [date(2026, 8, 15)]})


def _collapse_currency_totals(
    accepted: IntakeOutput,
    entities: ExtractionOutput,
    classification: ClassificationOutput,
) -> SummaryOutput:
    summary = summarize(accepted, entities, classification)
    collapsed_total = sum(
        (amount.value for amount in entities.amounts),
        start=Decimal("0.00"),
    )
    return summary.model_copy(
        update={"monetary_totals": {"EUR": collapsed_total}}
    )


def fault_override(name: str) -> StepOverrides:
    overrides = {
        "classify_notice_as_report": StepOverrides(
            classification=_classify_notice_as_report
        ),
        "invent_missing_contract_date": StepOverrides(
            extraction=_invent_missing_contract_date
        ),
        "collapse_currency_totals": StepOverrides(
            summarization=_collapse_currency_totals
        ),
    }
    try:
        return overrides[name]
    except KeyError as exc:
        raise ValueError(f"Unknown synthetic fault override: {name}") from exc
