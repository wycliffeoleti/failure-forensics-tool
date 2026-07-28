from __future__ import annotations

import importlib
from pathlib import Path

from failure_forensics.feedback import FeedbackAction
from failure_forensics.storage import TraceStore
from failure_forensics.taxonomy import FailureCategory
from failure_forensics.ui.view_model import (
    LocalExplorer,
    NodeColor,
    build_trace_view,
)
from tests.test_feedback import _failed_scenario


def test_trace_view_marks_earliest_divergence_and_downstream_nodes() -> None:
    trace, diagnosis, _expected = _failed_scenario()

    view = build_trace_view(trace, diagnosis)

    assert [node.step_name for node in view.nodes] == [
        "intake",
        "extraction",
        "classification",
        "summarization",
    ]
    assert [node.color for node in view.nodes] == [
        NodeColor.GREEN,
        NodeColor.GREEN,
        NodeColor.RED,
        NodeColor.AMBER,
    ]
    assert view.nodes[2].is_earliest_divergence is True
    assert view.nodes[2].evidence_count >= 1
    assert view.diagnosis == diagnosis


def test_local_explorer_persists_flag_confirm_and_override_workflow(
    tmp_path: Path,
) -> None:
    trace, diagnosis, expected = _failed_scenario()
    TraceStore(tmp_path).save(trace)
    explorer = LocalExplorer(tmp_path)

    flagged = explorer.flag(
        trace,
        diagnosis,
        reviewer="local-reviewer",
        note="Review classification.",
    )
    confirmed = explorer.review(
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
    overridden = explorer.review(
        trace,
        diagnosis,
        reviewer="second-reviewer",
        corrected_output=expected.summary.model_dump(mode="json"),
        confirmed=False,
        override_step="summarization",
        override_category=FailureCategory.CONTEXT_LOSS,
    )

    assert flagged.action is FeedbackAction.FLAGGED
    assert confirmed.action is FeedbackAction.CONFIRMED
    assert overridden.action is FeedbackAction.OVERRIDDEN
    assert explorer.feedback_store.list() == [flagged]
    assert explorer.eval_store.list() == [confirmed, overridden]
    assert explorer.load_trace(trace.trace_id) == trace

    report = explorer.run_regressions()
    snapshot = explorer.analytics()
    assert report.total == 2
    assert snapshot.trace_count == 1
    assert snapshot.evaluation_case_count == 2
    assert snapshot.regression_run_count == 1


def test_streamlit_module_is_optional_at_import_time() -> None:
    module = importlib.import_module("failure_forensics.ui.app")

    assert callable(module.run_app)
