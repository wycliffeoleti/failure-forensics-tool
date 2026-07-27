from __future__ import annotations

import json
import os
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from pydantic import ValidationError

from .analysis import StepName
from .feedback import EvalCase, _stable_id
from .models import StrictModel
from .pipeline import run_pipeline


class EvalStoreError(RuntimeError):
    pass


class DuplicateEvalCaseError(EvalStoreError):
    pass


class MalformedEvalStoreError(EvalStoreError):
    pass


class DuplicateRegressionReportError(EvalStoreError):
    pass


class EvalCaseStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, case: EvalCase) -> None:
        if any(existing.case_id == case.case_id for existing in self.list()):
            raise DuplicateEvalCaseError(
                f"Evaluation case already exists: {case.case_id}"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            case.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        descriptor = os.open(
            self.path,
            os.O_APPEND | os.O_CREAT | os.O_WRONLY,
            0o600,
        )
        try:
            os.write(descriptor, f"{serialized}\n".encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def list(self) -> list[EvalCase]:
        if not self.path.exists():
            return []
        try:
            return [
                EvalCase.model_validate_json(line)
                for line in self.path.read_text(
                    encoding="utf-8"
                ).splitlines()
                if line
            ]
        except (OSError, ValidationError, ValueError) as exc:
            raise MalformedEvalStoreError(
                f"Invalid evaluation case store: {self.path}"
            ) from exc


class RegressionOutcome(StrEnum):
    RESOLVED = "resolved"
    STILL_FAILING = "still_failing"


class RegressionCaseResult(StrictModel):
    case_id: str
    failing_step: StepName
    outcome: RegressionOutcome
    corrected_output: dict[str, Any]
    current_output: dict[str, Any] | None


class RegressionReport(StrictModel):
    report_id: str = Field(pattern=r"^regression_[0-9a-f]{24}$")
    total: int = Field(ge=0)
    resolved: int = Field(ge=0)
    still_failing: int = Field(ge=0)
    results: list[RegressionCaseResult]


def run_regressions(cases: list[EvalCase]) -> RegressionReport:
    ordered_cases = sorted(cases, key=lambda case: case.case_id)
    case_ids = [case.case_id for case in ordered_cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("Regression cases must have unique case IDs.")

    results: list[RegressionCaseResult] = []
    for case in ordered_cases:
        trace = run_pipeline(case.original_input)
        affected_span = next(
            (
                span
                for span in trace.spans
                if span.step_name == case.failing_step
            ),
            None,
        )
        current_output = (
            affected_span.output if affected_span is not None else None
        )
        outcome = (
            RegressionOutcome.RESOLVED
            if current_output == case.corrected_output
            else RegressionOutcome.STILL_FAILING
        )
        results.append(
            RegressionCaseResult(
                case_id=case.case_id,
                failing_step=case.failing_step,
                outcome=outcome,
                corrected_output=case.corrected_output,
                current_output=current_output,
            )
        )

    resolved = sum(
        result.outcome is RegressionOutcome.RESOLVED for result in results
    )
    identity = {
        "results": [
            result.model_dump(mode="json") for result in results
        ]
    }
    return RegressionReport(
        report_id=_stable_id("regression", identity),
        total=len(results),
        resolved=resolved,
        still_failing=len(results) - resolved,
        results=results,
    )


class RegressionReportStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, report: RegressionReport) -> None:
        if any(
            existing.report_id == report.report_id
            for existing in self.list()
        ):
            raise DuplicateRegressionReportError(
                f"Regression report already exists: {report.report_id}"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            report.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        descriptor = os.open(
            self.path,
            os.O_APPEND | os.O_CREAT | os.O_WRONLY,
            0o600,
        )
        try:
            os.write(descriptor, f"{serialized}\n".encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def list(self) -> list[RegressionReport]:
        if not self.path.exists():
            return []
        try:
            return [
                RegressionReport.model_validate_json(line)
                for line in self.path.read_text(
                    encoding="utf-8"
                ).splitlines()
                if line
            ]
        except (OSError, ValidationError, ValueError) as exc:
            raise MalformedEvalStoreError(
                f"Invalid regression report store: {self.path}"
            ) from exc
