from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from failure_forensics.analysis import ExpectedOutcome, analyze
from failure_forensics.models import RawDocument
from failure_forensics.pipeline import StepOverrides, run_pipeline
from failure_forensics.taxonomy import FailureCategory
from tests.fault_harness import fault_override


ROOT = Path(__file__).parents[1]
DOCUMENTS = ROOT / "fixtures" / "documents"
ORACLES = ROOT / "fixtures" / "oracles"


def load_scenario(oracle_name: str):
    oracle = json.loads((ORACLES / oracle_name).read_text())
    document = RawDocument.model_validate_json(
        (DOCUMENTS / oracle["document_fixture"]).read_text()
    )
    expected = ExpectedOutcome.model_validate(oracle["expected"])
    trace = run_pipeline(document, fault_override(oracle["fault_injection"]))
    return oracle, trace, expected


def healthy_expected() -> ExpectedOutcome:
    return ExpectedOutcome.model_validate(
        {
            "extraction": {
                "names": ["Acme Robotics GmbH", "Nova Components AG"],
                "dates": ["2026-08-01"],
                "amounts": [{"currency": "EUR", "value": "12000.00"}],
                "key_terms": ["sensor supply", "24 months"],
            },
            "document_type": "contract",
            "summary": {
                "title": "Sensor Supply Agreement",
                "document_type": "contract",
                "overview": (
                    "Contract between Acme Robotics GmbH and "
                    "Nova Components AG."
                ),
                "parties": ["Acme Robotics GmbH", "Nova Components AG"],
                "dates": ["2026-08-01"],
                "monetary_totals": {"EUR": "12000.00"},
                "key_points": ["sensor supply", "24 months"],
            },
        }
    )


@pytest.mark.parametrize(
    ("oracle_name", "step_name", "category"),
    [
        (
            "missing_date_contract.json",
            "extraction",
            FailureCategory.EXTRACTION_HALLUCINATION,
        ),
        (
            "ambiguous_notice.json",
            "classification",
            FailureCategory.MISCLASSIFICATION,
        ),
        (
            "mixed_currency_invoice.json",
            "summarization",
            FailureCategory.PROPAGATION_ERROR,
        ),
    ],
)
def test_analyzer_finds_earliest_injected_observable_divergence(
    oracle_name: str,
    step_name: str,
    category: FailureCategory,
) -> None:
    _oracle, trace, expected = load_scenario(oracle_name)

    diagnosis = analyze(trace, expected)

    assert diagnosis.earliest_divergent_step == step_name
    assert diagnosis.category is category
    assert diagnosis.confidence == 5
    assert diagnosis.confidence_provenance == "deterministic_rule"
    assert len(diagnosis.evidence_chain) >= 2
    assert diagnosis.evidence_chain[-1].step_name == step_name
    assert diagnosis.evidence_chain[-1].expected != (
        diagnosis.evidence_chain[-1].observed
    )


def test_empty_structured_step_output_is_prompt_failure() -> None:
    document = RawDocument.model_validate_json(
        (DOCUMENTS / "healthy_contract.json").read_text()
    )
    trace = run_pipeline(document)
    empty_summary_span = trace.spans[-1].model_copy(update={"output": {}})
    blinded_trace = trace.model_copy(
        update={
            "spans": [*trace.spans[:-1], empty_summary_span],
            "final_output": {},
        }
    )

    diagnosis = analyze(blinded_trace, healthy_expected())

    assert diagnosis.earliest_divergent_step == "summarization"
    assert diagnosis.category is FailureCategory.PROMPT_FAILURE
    assert diagnosis.evidence_chain[-1].observed == {}


def test_failed_intake_is_the_earliest_divergence() -> None:
    document = RawDocument.model_validate_json(
        (DOCUMENTS / "healthy_contract.json").read_text()
    )

    def failed_intake(*_args: object) -> None:
        raise ValueError("intake could not normalize document")

    trace = run_pipeline(
        document,
        StepOverrides(intake=failed_intake),
    )

    diagnosis = analyze(trace, healthy_expected())

    assert [span.step_name for span in trace.spans] == ["intake"]
    assert diagnosis.earliest_divergent_step == "intake"
    assert diagnosis.category is FailureCategory.PROMPT_FAILURE
    assert diagnosis.evidence_chain[-1].step_name == "intake"
    assert diagnosis.evidence_chain[-1].observed == {
        "error_type": "ValueError",
        "message": "intake could not normalize document",
    }


def test_later_omission_with_correct_input_is_context_loss() -> None:
    document = RawDocument.model_validate_json(
        (DOCUMENTS / "healthy_contract.json").read_text()
    )
    trace = run_pipeline(document)
    summary = dict(trace.spans[-1].output)
    summary["key_points"] = []
    lossy_summary_span = trace.spans[-1].model_copy(update={"output": summary})
    blinded_trace = trace.model_copy(
        update={
            "spans": [*trace.spans[:-1], lossy_summary_span],
            "final_output": summary,
        }
    )

    diagnosis = analyze(blinded_trace, healthy_expected())

    assert diagnosis.earliest_divergent_step == "summarization"
    assert diagnosis.category is FailureCategory.CONTEXT_LOSS
    assert [item.step_name for item in diagnosis.evidence_chain] == [
        "extraction",
        "summarization",
    ]
    assert diagnosis.evidence_chain[-1].attribute == "key_points"


def test_analyzer_input_is_typed_blinded_and_deterministic() -> None:
    oracle, trace, expected = load_scenario("missing_date_contract.json")
    serialized_input = json.dumps(
        {
            "trace": trace.model_dump(mode="json"),
            "expected": expected.model_dump(mode="json"),
        },
        sort_keys=True,
    )

    assert oracle["fault_injection"] not in serialized_input
    assert "fault_injection" not in serialized_input
    assert "oracle" not in serialized_input
    with pytest.raises(ValidationError):
        ExpectedOutcome.model_validate(
            {
                **oracle["expected"],
                "fault_injection": oracle["fault_injection"],
            }
        )

    first = analyze(trace, expected)
    oracle["fault_injection"] = "a_name_the_analyzer_never_receives"
    second = analyze(trace, expected)
    assert first == second


def test_earliest_divergence_wins_when_error_propagates_forward() -> None:
    _oracle, trace, expected = load_scenario("missing_date_contract.json")

    diagnosis = analyze(trace, expected)

    assert diagnosis.earliest_divergent_step == "extraction"
    assert diagnosis.evidence_chain[0].sequence == 0
    assert diagnosis.evidence_chain[-1].sequence == 1
