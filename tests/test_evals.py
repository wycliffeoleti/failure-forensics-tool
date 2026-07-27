from __future__ import annotations

import json
from pathlib import Path

import pytest

from failure_forensics.analysis import ExpectedOutcome, analyze
from failure_forensics.evals import (
    DuplicateEvalCaseError,
    EvalCaseStore,
    RegressionOutcome,
    RegressionReportStore,
    run_regressions,
)
from failure_forensics.feedback import record_feedback
from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from tests.fault_harness import fault_override


ROOT = Path(__file__).parents[1]


def _eval_case():
    oracle = json.loads(
        (ROOT / "fixtures/oracles/missing_date_contract.json").read_text()
    )
    document = RawDocument.model_validate_json(
        (
            ROOT
            / "fixtures/documents"
            / oracle["document_fixture"]
        ).read_text()
    )
    expected = ExpectedOutcome.model_validate(oracle["expected"])
    trace = run_pipeline(document, fault_override(oracle["fault_injection"]))
    diagnosis = analyze(trace, expected)
    return record_feedback(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        corrected_output=expected.extraction.model_dump(mode="json"),
        confirmed=True,
    )


def test_eval_store_appends_canonical_jsonl_and_loads_cases(
    tmp_path: Path,
) -> None:
    case = _eval_case()
    store = EvalCaseStore(tmp_path / "eval-cases.jsonl")

    store.append(case)

    serialized = (tmp_path / "eval-cases.jsonl").read_text()
    assert serialized.endswith("\n")
    assert json.loads(serialized) == case.model_dump(mode="json")
    assert store.list() == [case]


def test_eval_store_rejects_duplicate_stable_case_id(
    tmp_path: Path,
) -> None:
    case = _eval_case()
    store = EvalCaseStore(tmp_path / "eval-cases.jsonl")
    store.append(case)

    with pytest.raises(DuplicateEvalCaseError):
        store.append(case)


def test_regression_marks_current_pipeline_correction_resolved() -> None:
    case = _eval_case()

    report = run_regressions([case])

    assert report.total == 1
    assert report.resolved == 1
    assert report.still_failing == 0
    assert report.results[0].outcome is RegressionOutcome.RESOLVED
    assert report.results[0].current_output == case.corrected_output


def test_regression_marks_a_remaining_mismatch_still_failing() -> None:
    case = _eval_case()
    unresolved = case.model_copy(
        update={
            "corrected_output": {
                **case.corrected_output,
                "dates": ["2026-09-01"],
            }
        }
    )

    report = run_regressions([unresolved])

    assert report.resolved == 0
    assert report.still_failing == 1
    assert report.results[0].outcome is RegressionOutcome.STILL_FAILING
    assert report.results[0].current_output != unresolved.corrected_output


def test_regression_report_is_deterministic_and_locally_appendable(
    tmp_path: Path,
) -> None:
    case = _eval_case()
    first = run_regressions([case])
    second = run_regressions(list(reversed([case])))
    store = RegressionReportStore(tmp_path / "regression-runs.jsonl")

    store.append(first)

    assert first == second
    assert first.report_id.startswith("regression_")
    assert store.list() == [first]
