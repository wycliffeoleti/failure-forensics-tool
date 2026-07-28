from __future__ import annotations

from pydantic import Field

from .analysis import StepName
from .evals import RegressionOutcome, RegressionReport
from .feedback import EvalCase
from .models import StrictModel
from .taxonomy import FailureCategory
from .tracing import Trace, TraceStatus


_STEPS: tuple[StepName, ...] = (
    "intake",
    "extraction",
    "classification",
    "summarization",
)


class AnalyticsSnapshot(StrictModel):
    trace_count: int = Field(ge=0)
    trace_status_counts: dict[TraceStatus, int]
    average_final_score: float | None
    evaluation_case_count: int = Field(ge=0)
    failure_category_counts: dict[FailureCategory, int]
    failing_step_counts: dict[StepName, int]
    regression_run_count: int = Field(ge=0)
    regression_result_count: int = Field(ge=0)
    resolved_count: int = Field(ge=0)
    still_failing_count: int = Field(ge=0)
    resolution_rate: float | None = Field(default=None, ge=0, le=1)


def build_analytics(
    traces: list[Trace],
    cases: list[EvalCase],
    regression_runs: list[RegressionReport],
) -> AnalyticsSnapshot:
    status_counts = {status: 0 for status in TraceStatus}
    for trace in traces:
        status_counts[trace.status] += 1

    category_counts = {category: 0 for category in FailureCategory}
    step_counts = {step: 0 for step in _STEPS}
    for case in cases:
        category_counts[case.confirmed_category] += 1
        step_counts[case.failing_step] += 1

    results = [
        result
        for report in regression_runs
        for result in report.results
    ]
    resolved = sum(
        result.outcome is RegressionOutcome.RESOLVED for result in results
    )
    result_count = len(results)
    return AnalyticsSnapshot(
        trace_count=len(traces),
        trace_status_counts=status_counts,
        average_final_score=(
            round(
                sum(trace.final_score for trace in traces) / len(traces),
                3,
            )
            if traces
            else None
        ),
        evaluation_case_count=len(cases),
        failure_category_counts=category_counts,
        failing_step_counts=step_counts,
        regression_run_count=len(regression_runs),
        regression_result_count=result_count,
        resolved_count=resolved,
        still_failing_count=result_count - resolved,
        resolution_rate=(
            round(resolved / result_count, 6)
            if result_count
            else None
        ),
    )
