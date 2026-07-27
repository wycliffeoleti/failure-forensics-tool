from __future__ import annotations

from failure_forensics.analytics import build_analytics
from failure_forensics.evals import run_regressions
from failure_forensics.pipeline import run_pipeline
from failure_forensics.taxonomy import FailureCategory
from failure_forensics.tracing import TraceStatus
from tests.test_evals import _eval_case


def test_analytics_aggregates_traces_cases_and_regressions() -> None:
    case = _eval_case()
    healthy_trace = run_pipeline(case.original_input)
    report = run_regressions([case])

    snapshot = build_analytics(
        [healthy_trace],
        [case],
        [report],
    )

    assert snapshot.trace_count == 1
    assert snapshot.trace_status_counts == {
        TraceStatus.SUCCESS: 1,
        TraceStatus.DEGRADED: 0,
        TraceStatus.FAILURE: 0,
    }
    assert snapshot.average_final_score == 5.0
    assert snapshot.evaluation_case_count == 1
    assert snapshot.failure_category_counts[
        FailureCategory.EXTRACTION_HALLUCINATION
    ] == 1
    assert snapshot.failing_step_counts["extraction"] == 1
    assert snapshot.regression_run_count == 1
    assert snapshot.regression_result_count == 1
    assert snapshot.resolved_count == 1
    assert snapshot.still_failing_count == 0
    assert snapshot.resolution_rate == 1.0


def test_analytics_is_order_independent_and_empty_safe() -> None:
    case = _eval_case()
    trace = run_pipeline(case.original_input)
    report = run_regressions([case])

    forward = build_analytics([trace, trace], [case], [report])
    reverse = build_analytics(
        list(reversed([trace, trace])),
        list(reversed([case])),
        list(reversed([report])),
    )
    empty = build_analytics([], [], [])

    assert forward == reverse
    assert empty.trace_count == 0
    assert empty.average_final_score is None
    assert empty.resolution_rate is None
    assert all(value == 0 for value in empty.failure_category_counts.values())
