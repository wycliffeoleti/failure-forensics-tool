from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from failure_forensics.analysis import Diagnosis, ExpectedOutcome, analyze
from failure_forensics.evals import (
    DuplicateEvalCaseError,
    DuplicateRegressionReportError,
)
from failure_forensics.taxonomy import FailureCategory
from failure_forensics.ui.view_model import LocalExplorer, build_trace_view


def _json_object(serialized: str) -> dict[str, Any]:
    payload = json.loads(serialized)
    if not isinstance(payload, dict):
        raise ValueError("Expected one JSON object.")
    return payload


def run_app(root: Path | None = None) -> None:
    try:
        import streamlit as st
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "The optional local UI requires the declared 'ui' extra."
        ) from exc

    st.set_page_config(
        page_title="Local Failure Forensics",
        layout="wide",
    )
    st.title("Local Failure Forensics")
    st.caption(
        "Synthetic traces and human feedback stay in local files."
    )
    explorer = LocalExplorer(root or Path("var"))
    snapshot = explorer.analytics()
    metric_columns = st.columns(4)
    metric_columns[0].metric("Traces", snapshot.trace_count)
    metric_columns[1].metric(
        "Reviewed evals",
        snapshot.evaluation_case_count,
    )
    metric_columns[2].metric(
        "Regressions resolved",
        snapshot.resolved_count,
    )
    metric_columns[3].metric(
        "Still failing",
        snapshot.still_failing_count,
    )
    entries = explorer.list_traces()
    if not entries:
        st.info("No local traces are indexed yet.")
        return

    selected_id = st.selectbox(
        "Trace",
        [str(entry.trace_id) for entry in entries],
    )
    trace = explorer.load_trace(selected_id)
    existing_cases = [
        case
        for case in explorer.eval_store.list()
        if case.source_trace_id == trace.trace_id
    ]
    diagnosis: Diagnosis | None = (
        existing_cases[-1].analyzer_diagnosis
        if existing_cases
        else st.session_state.get(f"diagnosis:{selected_id}")
    )

    if diagnosis is None:
        st.subheader("Run blinded local analysis")
        expected_json = st.text_area(
            "Reviewed expected outcome JSON",
            height=240,
            help=(
                "Paste extraction, document_type, and summary fields. "
                "No fault label is accepted."
            ),
        )
        if st.button("Analyze trace"):
            try:
                expected = ExpectedOutcome.model_validate(
                    _json_object(expected_json)
                )
                diagnosis = analyze(trace, expected)
                st.session_state[f"diagnosis:{selected_id}"] = diagnosis
            except (json.JSONDecodeError, ValueError, ValidationError) as exc:
                st.error(str(exc))

    if diagnosis is None:
        st.json(trace.model_dump(mode="json"))
        return

    view = build_trace_view(trace, diagnosis)
    st.subheader(
        f"{view.diagnosis.category.value} at "
        f"{view.diagnosis.earliest_divergent_step}"
    )
    columns = st.columns(len(view.nodes))
    for column, node in zip(columns, view.nodes, strict=True):
        with column:
            st.markdown(
                (
                    f"<div style='border-top: 8px solid {node.color.value};"
                    "padding: 0.5rem'>"
                    f"<strong>{node.step_name}</strong><br>"
                    f"{node.status}<br>"
                    f"evidence: {node.evidence_count}</div>"
                ),
                unsafe_allow_html=True,
            )
            with st.expander("Local span data"):
                st.json(
                    {
                        "input": node.input,
                        "output": node.output,
                        "error": node.error,
                        "latency_ms": node.latency_ms,
                    }
                )

    st.write(view.diagnosis.explanation)
    st.json(
        [
            item.model_dump(mode="json")
            for item in view.diagnosis.evidence_chain
        ]
    )

    reviewer = st.text_input("Reviewer")
    with st.form("flag-form"):
        note = st.text_input("Flag note")
        if st.form_submit_button("Flag for review"):
            try:
                explorer.flag(
                    trace,
                    diagnosis,
                    reviewer=reviewer,
                    note=note,
                )
                st.success("Flag appended to local feedback JSONL.")
            except ValueError as exc:
                st.error(str(exc))

    with st.form("review-form"):
        decision = st.radio("Decision", ["confirm", "override"])
        corrected_json = st.text_area(
            "Corrected typed step output JSON",
            height=200,
        )
        override_step = st.selectbox(
            "Override step",
            [
                "intake",
                "extraction",
                "classification",
                "summarization",
            ],
            index=2,
            disabled=decision == "confirm",
        )
        override_category = st.selectbox(
            "Override category",
            [category.value for category in FailureCategory],
            disabled=decision == "confirm",
        )
        if st.form_submit_button("Save reviewed eval case"):
            try:
                explorer.review(
                    trace,
                    diagnosis,
                    reviewer=reviewer,
                    corrected_output=_json_object(corrected_json),
                    confirmed=decision == "confirm",
                    override_step=(
                        None if decision == "confirm" else override_step
                    ),
                    override_category=(
                        None
                        if decision == "confirm"
                        else FailureCategory(override_category)
                    ),
                )
                st.success("Evaluation case appended locally.")
            except (
                DuplicateEvalCaseError,
                json.JSONDecodeError,
                ValueError,
            ) as exc:
                st.error(str(exc))

    if st.button("Run local regressions"):
        try:
            report = explorer.run_regressions()
            st.json(report.model_dump(mode="json"))
        except DuplicateRegressionReportError as exc:
            st.info(str(exc))


if __name__ == "__main__":
    run_app()
