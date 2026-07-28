from __future__ import annotations

import json
from pathlib import Path

import pytest

from failure_forensics.analysis import ExpectedOutcome, analyze
from failure_forensics.feedback import (
    FeedbackAction,
    FeedbackStore,
    flag_diagnosis,
    record_feedback,
)
from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from failure_forensics.taxonomy import FailureCategory
from tests.fault_harness import fault_override


ROOT = Path(__file__).parents[1]


def _failed_scenario():
    oracle = json.loads(
        (ROOT / "fixtures/oracles/ambiguous_notice.json").read_text()
    )
    document = RawDocument.model_validate_json(
        (
            ROOT
            / "fixtures/documents"
            / oracle["document_fixture"]
        ).read_text()
    )
    trace = run_pipeline(document, fault_override(oracle["fault_injection"]))
    expected = ExpectedOutcome.model_validate(oracle["expected"])
    return trace, analyze(trace, expected), expected


def test_human_can_flag_a_diagnosis_without_creating_an_eval_case(
    tmp_path: Path,
) -> None:
    trace, diagnosis, _expected = _failed_scenario()
    store = FeedbackStore(tmp_path / "feedback.jsonl")

    flagged = flag_diagnosis(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        note="Needs a second look.",
    )
    store.append(flagged)

    assert flagged.action is FeedbackAction.FLAGGED
    assert flagged.source_trace_id == trace.trace_id
    assert flagged.reviewer == "local-reviewer"
    assert store.list() == [flagged]
    assert len((tmp_path / "feedback.jsonl").read_text().splitlines()) == 1


def test_confirmed_feedback_becomes_a_human_provenance_eval_case() -> None:
    trace, diagnosis, expected = _failed_scenario()

    case = record_feedback(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        corrected_output={
            "document_type": expected.document_type.value,
            "confidence": 5,
            "rationale": "Reviewed deterministic document marker.",
        },
        confirmed=True,
    )
    repeated = record_feedback(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        corrected_output=case.corrected_output,
        confirmed=True,
    )

    assert case.case_id == repeated.case_id
    assert case.action is FeedbackAction.CONFIRMED
    assert case.provenance == "human_confirmed"
    assert case.failing_step == "classification"
    assert case.confirmed_category is FailureCategory.MISCLASSIFICATION
    assert case.analyzer_diagnosis == diagnosis
    assert case.original_input.document_id == "doc-ambiguous-notice"
    assert case.observed_output["document_type"] == "report"


def test_human_can_override_step_and_category_explicitly() -> None:
    trace, diagnosis, expected = _failed_scenario()

    case = record_feedback(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        corrected_output=expected.summary.model_dump(mode="json"),
        confirmed=False,
        override_step="summarization",
        override_category=FailureCategory.CONTEXT_LOSS,
    )

    assert case.action is FeedbackAction.OVERRIDDEN
    assert case.failing_step == "summarization"
    assert case.confirmed_category is FailureCategory.CONTEXT_LOSS
    assert case.analyzer_diagnosis == diagnosis


@pytest.mark.parametrize(
    "kwargs",
    [
        {"reviewer": " ", "corrected_output": {"document_type": "correspondence"}},
        {"reviewer": "reviewer", "corrected_output": {}},
        {
            "reviewer": "reviewer",
            "corrected_output": {"document_type": "correspondence"},
            "confirmed": False,
        },
        {
            "reviewer": "reviewer",
            "corrected_output": {"not": "a classification"},
        },
    ],
)
def test_feedback_rejects_unreviewed_or_invalid_cases(
    kwargs: dict[str, object],
) -> None:
    trace, diagnosis, _expected = _failed_scenario()

    with pytest.raises(ValueError):
        record_feedback(trace, diagnosis, **kwargs)
