from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from tests.fault_harness import fault_override


ROOT = Path(__file__).parents[1]
DOCUMENTS = ROOT / "fixtures" / "documents"
ORACLES = ROOT / "fixtures" / "oracles"


def test_named_fault_harness_is_not_exposed_by_production_package() -> None:
    assert importlib.util.find_spec("failure_forensics.synthetic_faults") is None


def test_each_failure_oracle_declares_one_separate_named_step_override() -> None:
    oracle_paths = sorted(ORACLES.glob("*.json"))

    assert [path.name for path in oracle_paths] == [
        "ambiguous_notice.json",
        "missing_date_contract.json",
        "mixed_currency_invoice.json",
    ]
    for path in oracle_paths:
        payload = json.loads(path.read_text())
        assert isinstance(payload["fault_injection"], str)
        assert payload["fault_injection"]
        assert len(fault_override(payload["fault_injection"]).active_steps()) == 1


@pytest.mark.parametrize(
    ("oracle_name", "step_name", "observable_key", "observable_value"),
    [
        (
            "ambiguous_notice.json",
            "classification",
            "document_type",
            "report",
        ),
        (
            "missing_date_contract.json",
            "extraction",
            "dates",
            ["2026-08-15"],
        ),
        (
            "mixed_currency_invoice.json",
            "summarization",
            "monetary_totals",
            {"EUR": "1500.00"},
        ),
    ],
)
def test_fault_metadata_never_enters_trace(
    oracle_name: str,
    step_name: str,
    observable_key: str,
    observable_value: object,
) -> None:
    oracle = json.loads((ORACLES / oracle_name).read_text())
    document_payload = json.loads(
        (DOCUMENTS / oracle["document_fixture"]).read_text()
    )
    document = RawDocument.model_validate(document_payload)

    trace = run_pipeline(document, fault_override(oracle["fault_injection"]))
    serialized_trace = trace.model_dump_json()
    affected_span = next(
        span for span in trace.spans if span.step_name == step_name
    )

    assert affected_span.output[observable_key] == observable_value
    assert oracle["fault_injection"] not in serialized_trace
    assert "fault_injection" not in serialized_trace
    assert "oracle" not in serialized_trace
    assert "fault" not in document.model_dump_json().lower()
