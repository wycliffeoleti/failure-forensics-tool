from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from ..analytics import AnalyticsSnapshot, build_analytics
from ..analysis import Diagnosis, StepName
from ..evals import (
    EvalCaseStore,
    RegressionReport,
    RegressionReportStore,
    run_regressions,
)
from ..feedback import (
    EvalCase,
    FeedbackRecord,
    FeedbackStore,
    flag_diagnosis,
    record_feedback,
)
from ..models import StrictModel
from ..storage import TraceIndexEntry, TraceStore
from ..taxonomy import FailureCategory
from ..tracing import SpanStatus, Trace, TraceStatus


class NodeColor(StrEnum):
    GREEN = "#2e7d32"
    AMBER = "#ef6c00"
    RED = "#c62828"
    GRAY = "#616161"


class TraceNodeView(StrictModel):
    sequence: int = Field(ge=0)
    step_name: StepName
    status: SpanStatus | Literal["not_run"]
    color: NodeColor
    is_earliest_divergence: bool
    evidence_count: int = Field(ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    error: dict[str, Any] | None


class TraceView(StrictModel):
    trace_id: UUID
    status: TraceStatus
    final_score: int
    diagnosis: Diagnosis
    nodes: list[TraceNodeView]


_STEPS: tuple[StepName, ...] = (
    "intake",
    "extraction",
    "classification",
    "summarization",
)


def _node_color(
    *,
    sequence: int,
    divergence_sequence: int,
    status: SpanStatus | Literal["not_run"],
) -> NodeColor:
    if sequence == divergence_sequence:
        return NodeColor.RED
    if status == "not_run":
        return NodeColor.GRAY
    if sequence > divergence_sequence or status is SpanStatus.DEGRADED:
        return NodeColor.AMBER
    if status is SpanStatus.FAILURE:
        return NodeColor.RED
    return NodeColor.GREEN


def build_trace_view(trace: Trace, diagnosis: Diagnosis) -> TraceView:
    divergence_sequence = _STEPS.index(
        diagnosis.earliest_divergent_step
    )
    spans_by_step = {span.step_name: span for span in trace.spans}
    nodes: list[TraceNodeView] = []
    for sequence, step_name in enumerate(_STEPS):
        span = spans_by_step.get(step_name)
        status: SpanStatus | Literal["not_run"] = (
            span.status if span is not None else "not_run"
        )
        nodes.append(
            TraceNodeView(
                sequence=sequence,
                step_name=step_name,
                status=status,
                color=_node_color(
                    sequence=sequence,
                    divergence_sequence=divergence_sequence,
                    status=status,
                ),
                is_earliest_divergence=(
                    sequence == divergence_sequence
                ),
                evidence_count=sum(
                    item.step_name == step_name
                    for item in diagnosis.evidence_chain
                ),
                latency_ms=span.latency_ms if span is not None else None,
                input=span.input if span is not None else None,
                output=span.output if span is not None else None,
                error=(
                    span.error.model_dump(mode="json")
                    if span is not None and span.error is not None
                    else None
                ),
            )
        )
    return TraceView(
        trace_id=trace.trace_id,
        status=trace.status,
        final_score=trace.final_score,
        diagnosis=diagnosis,
        nodes=nodes,
    )


class LocalExplorer:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.trace_store = TraceStore(root)
        self.feedback_store = FeedbackStore(root / "feedback.jsonl")
        self.eval_store = EvalCaseStore(root / "eval-cases.jsonl")
        self.regression_store = RegressionReportStore(
            root / "regression-runs.jsonl"
        )

    def list_traces(self) -> list[TraceIndexEntry]:
        return self.trace_store.list()

    def load_trace(self, trace_id: UUID | str) -> Trace:
        return self.trace_store.load(trace_id)

    def flag(
        self,
        trace: Trace,
        diagnosis: Diagnosis,
        *,
        reviewer: str,
        note: str,
    ) -> FeedbackRecord:
        record = flag_diagnosis(
            trace,
            diagnosis,
            reviewer=reviewer,
            note=note,
        )
        self.feedback_store.append(record)
        return record

    def review(
        self,
        trace: Trace,
        diagnosis: Diagnosis,
        *,
        reviewer: str,
        corrected_output: dict[str, Any],
        confirmed: bool,
        override_step: StepName | None = None,
        override_category: FailureCategory | None = None,
    ) -> EvalCase:
        case = record_feedback(
            trace,
            diagnosis,
            reviewer=reviewer,
            corrected_output=corrected_output,
            confirmed=confirmed,
            override_step=override_step,
            override_category=override_category,
        )
        self.eval_store.append(case)
        return case

    def run_regressions(self) -> RegressionReport:
        report = run_regressions(self.eval_store.list())
        self.regression_store.append(report)
        return report

    def analytics(self) -> AnalyticsSnapshot:
        traces = [
            self.trace_store.load(entry.trace_id)
            for entry in self.trace_store.list()
        ]
        return build_analytics(
            traces,
            self.eval_store.list(),
            self.regression_store.list(),
        )
