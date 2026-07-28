from __future__ import annotations

import json
import socket
from collections import Counter
from pathlib import Path

from failure_forensics.demo import (
    DEMO_DOCUMENT_COUNT,
    generate_synthetic_corpus,
    load_demo_scenarios,
    run_demo,
)
from failure_forensics.models import RawDocument
from failure_forensics.storage import TraceStore
from failure_forensics.tracing import ProviderFieldsProvenance


ROOT = Path(__file__).parents[1]
SCENARIOS = ROOT / "fixtures" / "demo_scenarios.json"


def test_generator_produces_50_deterministic_clearly_synthetic_documents() -> None:
    first = generate_synthetic_corpus()
    second = generate_synthetic_corpus()

    assert first == second
    assert len(first) == DEMO_DOCUMENT_COUNT == 50
    assert len({document.document_id for document in first}) == 50
    assert Counter(
        document.content.splitlines()[0] for document in first
    ) == {
        "CONTRACT": 13,
        "INVOICE": 13,
        "REPORT": 12,
        "NOTICE": 12,
    }
    assert Counter(document.format for document in first) == {
        "text": 17,
        "markdown": 17,
        "simulated_pdf_text": 16,
    }
    for index, document in enumerate(first, start=1):
        assert document.document_id == f"synthetic-demo-{index:03d}"
        assert document.title.startswith("[SYNTHETIC DEMO]")
        assert "SYNTHETIC DEMO DOCUMENT" in document.content
        assert document.provenance == "deterministic_synthetic_generator"
        RawDocument.model_validate(document.model_dump())


def test_demo_runs_real_offline_pipeline_and_analyzer_reproducibly(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def blocked_socket(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("deterministic portfolio demo opened a socket")

    monkeypatch.setattr(socket, "socket", blocked_socket)
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"

    first = run_demo(first_root, scenario_fixture=SCENARIOS)
    second = run_demo(second_root, scenario_fixture=SCENARIOS)

    assert first == second
    assert first.corpus.document_count == 50
    assert first.execution.baseline_pipeline_runs == 50
    assert first.execution.scenario_pipeline_runs == 10
    assert first.execution.analyzer_runs == 10
    assert first.execution.stored_trace_count == 60
    assert first.verification.all_baselines_succeeded is True
    assert first.verification.all_scenarios_matched is True
    assert len(first.scenario_results) == 10
    assert all(result.matched_expected_diagnosis for result in first.scenario_results)

    first_output = first_root / "var" / "portfolio-demo"
    second_output = second_root / "var" / "portfolio-demo"
    assert len(list((first_output / "corpus").glob("*.json"))) == 50
    assert len(TraceStore(first_output).list()) == 60
    assert (first_output / "report.json").read_bytes() == (
        second_output / "report.json"
    ).read_bytes()
    assert (first_output / "report.md").read_bytes() == (
        second_output / "report.md"
    ).read_bytes()
    assert (first_output / "report.md").read_bytes() == (
        ROOT / "docs" / "portfolio-demo-evidence.md"
    ).read_bytes()

    serialized_traces = "\n".join(
        path.read_text() for path in sorted((first_output / "traces").glob("*.json"))
    )
    for scenario in load_demo_scenarios(SCENARIOS):
        assert scenario.fault_injection not in serialized_traces
    assert "fault_injection" not in serialized_traces

    for entry in TraceStore(first_output).list():
        trace = TraceStore(first_output).load(entry.trace_id)
        for span in trace.spans:
            assert (
                span.provider_fields_provenance
                is ProviderFieldsProvenance.UNAVAILABLE
            )
            assert span.prompt is None
            assert span.raw_response is None
            assert span.token_count is None


def test_repository_demo_scenario_fixture_has_ten_single_fault_examples() -> None:
    scenarios = load_demo_scenarios(SCENARIOS)

    assert len(scenarios) == 10
    assert len({scenario.scenario_id for scenario in scenarios}) == 10
    assert len({scenario.fault_injection for scenario in scenarios}) == 10
    assert {scenario.expected_category.value for scenario in scenarios} == {
        "context_loss",
        "extraction_hallucination",
        "misclassification",
        "prompt_failure",
        "propagation_error",
    }
    assert {scenario.expected_step for scenario in scenarios} == {
        "intake",
        "extraction",
        "classification",
        "summarization",
    }
    assert json.loads(SCENARIOS.read_text()) == [
        scenario.model_dump(mode="json") for scenario in scenarios
    ]
