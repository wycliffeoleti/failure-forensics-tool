from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field

from .analysis import Diagnosis, ExpectedOutcome, analyze
from .models import (
    ClassificationOutput,
    DocumentType,
    ExtractionOutput,
    IntakeOutput,
    RawDocument,
    StrictModel,
    SummaryOutput,
)
from .pipeline import StepOverrides, extract, run_pipeline, summarize
from .storage import TraceStore
from .taxonomy import FailureCategory
from .tracing import Trace, TraceStatus


DEMO_DOCUMENT_COUNT = 50
DEMO_DIRECTORY = Path("var") / "portfolio-demo"
_FORMATS = ("text", "markdown", "simulated_pdf_text")
_TYPE_MARKERS = (
    DocumentType.CONTRACT,
    DocumentType.INVOICE,
    DocumentType.REPORT,
    DocumentType.CORRESPONDENCE,
)
_STEP_NAMES = Literal[
    "intake", "extraction", "classification", "summarization"
]


class DemoScenario(StrictModel):
    scenario_id: str
    document_number: int = Field(ge=1, le=DEMO_DOCUMENT_COUNT)
    fault_injection: str
    expected_step: _STEP_NAMES
    expected_category: FailureCategory


class EvidenceBoundary(StrictModel):
    synthetic_documents_only: Literal[True] = True
    human_data: Literal[False] = False
    provider_executions: Literal[False] = False
    llm_judgement: Literal[False] = False
    production_results: Literal[False] = False


class CorpusEvidence(StrictModel):
    document_count: int
    provenance: Literal["deterministic_synthetic_generator"]
    document_type_counts: dict[str, int]
    format_counts: dict[str, int]
    corpus_sha256: str


class ExecutionEvidence(StrictModel):
    mode: Literal["deterministic_offline"]
    baseline_pipeline_runs: int
    scenario_pipeline_runs: int
    analyzer_runs: int
    stored_trace_count: int


class ScenarioResult(StrictModel):
    scenario_id: str
    document_id: str
    document_type: DocumentType
    fault_injection: str
    expected_step: _STEP_NAMES
    observed_step: _STEP_NAMES
    expected_category: FailureCategory
    observed_category: FailureCategory
    confidence: int
    confidence_provenance: str
    evidence_items: int
    matched_expected_diagnosis: bool


class VerificationEvidence(StrictModel):
    all_baselines_succeeded: bool
    all_scenarios_matched: bool


class DemoReport(StrictModel):
    schema_version: Literal[1] = 1
    evidence_boundary: EvidenceBoundary
    corpus: CorpusEvidence
    execution: ExecutionEvidence
    scenario_fixture_sha256: str
    scenario_results: list[ScenarioResult]
    verification: VerificationEvidence


def _synthetic_content(number: int, document_type: DocumentType) -> str:
    day = ((number * 3) % 28) + 1
    month = 8 + (number % 3)
    document_date = f"2026-{month:02d}-{day:02d}"
    first_party = f"Synthetic Organization {number:03d} GmbH"
    second_party = f"Demo Counterparty {number:03d} AG"
    label = (
        f"SYNTHETIC DEMO DOCUMENT {number:03d}; "
        "generated locally; contains no human data."
    )

    if document_type is DocumentType.CONTRACT:
        return "\n".join(
            [
                "CONTRACT",
                label,
                f"Parties: {first_party}; {second_party}",
                f"Effective date: {document_date}",
                f"Amount: EUR {1000 + number * 125}.00",
                (
                    "Key terms: synthetic sensor supply; "
                    f"demo term {12 + number} months"
                ),
                (
                    f"{first_party} and {second_party} agree to a fictional "
                    f"demo delivery batch {number:03d}."
                ),
            ]
        )
    if document_type is DocumentType.INVOICE:
        return "\n".join(
            [
                "INVOICE",
                label,
                f"Parties: {first_party}; {second_party}",
                f"Invoice date: {document_date}",
                (
                    f"Amounts: EUR {200 + number * 10}.00; "
                    f"USD {100 + number * 7}.00"
                ),
                (
                    "Key terms: synthetic camera module; "
                    f"demo calibration batch {number:03d}"
                ),
                (
                    "This fictional invoice separates currencies for the "
                    "local deterministic demonstration."
                ),
            ]
        )
    if document_type is DocumentType.REPORT:
        return "\n".join(
            [
                "REPORT",
                label,
                f"Parties: {first_party}; Demo Review Group {number:03d}",
                f"Report date: {document_date}",
                (
                    "Key terms: synthetic inspection result; "
                    f"demo checkpoint {number:03d}"
                ),
                (
                    f"Fictional report {number:03d} records a local test "
                    "checkpoint and no operational measurement."
                ),
            ]
        )
    return "\n".join(
        [
            "NOTICE",
            label,
            f"Parties: {first_party}; Demo Recipient {number:03d}",
            f"Notice date: {document_date}",
            (
                "Key terms: synthetic status notice; "
                f"demo acknowledgement {number:03d}"
            ),
            (
                f"Fictional correspondence {number:03d} requests a synthetic "
                "acknowledgement for this local demonstration."
            ),
        ]
    )


def generate_synthetic_corpus() -> list[RawDocument]:
    documents: list[RawDocument] = []
    for number in range(1, DEMO_DOCUMENT_COUNT + 1):
        document_type = _TYPE_MARKERS[(number - 1) % len(_TYPE_MARKERS)]
        documents.append(
            RawDocument(
                document_id=f"synthetic-demo-{number:03d}",
                title=(
                    f"[SYNTHETIC DEMO] "
                    f"{document_type.value.title()} {number:03d}"
                ),
                format=_FORMATS[(number - 1) % len(_FORMATS)],
                content=_synthetic_content(number, document_type),
                provenance="deterministic_synthetic_generator",
            )
        )
    return documents


def load_demo_scenarios(path: Path) -> list[DemoScenario]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    scenarios = [DemoScenario.model_validate(item) for item in payload]
    if len(scenarios) != 10:
        raise ValueError("The portfolio demo requires exactly 10 scenarios.")
    if len({item.scenario_id for item in scenarios}) != len(scenarios):
        raise ValueError("Demo scenario IDs must be unique.")
    if len({item.fault_injection for item in scenarios}) != len(scenarios):
        raise ValueError("Demo fault injection names must be unique.")
    return scenarios


def _raise_intake_error(_document: RawDocument) -> IntakeOutput:
    raise ValueError("demo intake override rejected the synthetic document")


def _raise_extraction_error(_accepted: IntakeOutput) -> ExtractionOutput:
    raise ValueError("demo extraction override rejected structured input")


def _invent_extraction_date(accepted: IntakeOutput) -> ExtractionOutput:
    output = extract(accepted)
    return output.model_copy(update={"dates": [date(2099, 12, 31)]})


def _omit_extraction_party(accepted: IntakeOutput) -> ExtractionOutput:
    output = extract(accepted)
    return output.model_copy(update={"names": output.names[1:]})


def _empty_extraction(_accepted: IntakeOutput) -> ExtractionOutput:
    return ExtractionOutput(names=[], dates=[], amounts=[], key_terms=[])


def _classify_as_report(
    _accepted: IntakeOutput,
    _entities: ExtractionOutput,
) -> ClassificationOutput:
    return ClassificationOutput(
        document_type=DocumentType.REPORT,
        confidence=5,
        rationale="Synthetic demo single-step classification override.",
    )


def _classify_as_invoice(
    _accepted: IntakeOutput,
    _entities: ExtractionOutput,
) -> ClassificationOutput:
    return ClassificationOutput(
        document_type=DocumentType.INVOICE,
        confidence=5,
        rationale="Synthetic demo single-step classification override.",
    )


def _replace_summary_overview(
    accepted: IntakeOutput,
    entities: ExtractionOutput,
    classification: ClassificationOutput,
) -> SummaryOutput:
    output = summarize(accepted, entities, classification)
    return output.model_copy(
        update={"overview": "Synthetic demo transformed overview."}
    )


def _omit_summary_key_point(
    accepted: IntakeOutput,
    entities: ExtractionOutput,
    classification: ClassificationOutput,
) -> SummaryOutput:
    output = summarize(accepted, entities, classification)
    return output.model_copy(update={"key_points": output.key_points[1:]})


def _collapse_summary_currencies(
    accepted: IntakeOutput,
    entities: ExtractionOutput,
    classification: ClassificationOutput,
) -> SummaryOutput:
    output = summarize(accepted, entities, classification)
    collapsed = sum(
        (amount.value for amount in entities.amounts),
        start=Decimal("0.00"),
    )
    return output.model_copy(update={"monetary_totals": {"EUR": collapsed}})


_FAULT_OVERRIDES = {
    "raise_intake_error": StepOverrides(intake=_raise_intake_error),
    "raise_extraction_error": StepOverrides(
        extraction=_raise_extraction_error
    ),
    "invent_extraction_date": StepOverrides(
        extraction=_invent_extraction_date
    ),
    "omit_extraction_party": StepOverrides(
        extraction=_omit_extraction_party
    ),
    "empty_extraction": StepOverrides(extraction=_empty_extraction),
    "classify_as_report": StepOverrides(
        classification=_classify_as_report
    ),
    "classify_as_invoice": StepOverrides(
        classification=_classify_as_invoice
    ),
    "replace_summary_overview": StepOverrides(
        summarization=_replace_summary_overview
    ),
    "omit_summary_key_point": StepOverrides(
        summarization=_omit_summary_key_point
    ),
    "collapse_summary_currencies": StepOverrides(
        summarization=_collapse_summary_currencies
    ),
}


def _fault_override(name: str) -> StepOverrides:
    try:
        override = _FAULT_OVERRIDES[name]
    except KeyError as exc:
        raise ValueError(f"Unknown demo fault injection: {name}") from exc
    if len(override.active_steps()) != 1:
        raise ValueError(f"Demo injection must affect one step: {name}")
    return override


def _span_output(trace: Trace, step_name: str) -> dict[str, object]:
    span = next(
        item for item in trace.spans if item.step_name == step_name
    )
    if span.output is None:
        raise ValueError(f"Baseline span has no output: {step_name}")
    return span.output


def _expected_from_baseline(trace: Trace) -> ExpectedOutcome:
    return ExpectedOutcome(
        extraction=ExtractionOutput.model_validate(
            _span_output(trace, "extraction")
        ),
        document_type=ClassificationOutput.model_validate(
            _span_output(trace, "classification")
        ).document_type,
        summary=SummaryOutput.model_validate(
            _span_output(trace, "summarization")
        ),
    )


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _corpus_hash(documents: list[RawDocument]) -> str:
    payload = [
        document.model_dump(mode="json") for document in documents
    ]
    return hashlib.sha256(_canonical_json(payload).encode()).hexdigest()


def _prepare_output(project_root: Path) -> Path:
    resolved_root = project_root.resolve()
    output_root = (resolved_root / DEMO_DIRECTORY).resolve()
    expected_parent = (resolved_root / "var").resolve()
    if output_root.parent != expected_parent:
        raise ValueError("Demo output must be var/portfolio-demo.")
    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True)
    return output_root


def _write_corpus(output_root: Path, documents: list[RawDocument]) -> None:
    corpus_root = output_root / "corpus"
    corpus_root.mkdir()
    for document in documents:
        payload = json.dumps(
            document.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        path = corpus_root / f"{document.document_id}.json"
        path.write_text(payload + "\n", encoding="utf-8")


def _scenario_result(
    scenario: DemoScenario,
    document: RawDocument,
    expected: ExpectedOutcome,
    diagnosis: Diagnosis,
) -> ScenarioResult:
    matched = (
        diagnosis.earliest_divergent_step == scenario.expected_step
        and diagnosis.category is scenario.expected_category
    )
    return ScenarioResult(
        scenario_id=scenario.scenario_id,
        document_id=document.document_id,
        document_type=expected.document_type,
        fault_injection=scenario.fault_injection,
        expected_step=scenario.expected_step,
        observed_step=diagnosis.earliest_divergent_step,
        expected_category=scenario.expected_category,
        observed_category=diagnosis.category,
        confidence=diagnosis.confidence,
        confidence_provenance=diagnosis.confidence_provenance.value,
        evidence_items=len(diagnosis.evidence_chain),
        matched_expected_diagnosis=matched,
    )


def _render_markdown(report: DemoReport) -> str:
    matched_count = sum(
        item.matched_expected_diagnosis
        for item in report.scenario_results
    )
    lines = [
        "# Project 3 Local Synthetic Portfolio Demo Evidence",
        "",
        (
            "This report is generated by the deterministic offline demo. "
            "It uses only clearly labelled synthetic documents. It is not "
            "evidence of real documents, human data, provider executions, "
            "LLM judgement, or production results."
        ),
        "",
        "## Reproducible result",
        "",
        "| Check | Result |",
        "| --- | ---: |",
        f"| Generated synthetic documents | {report.corpus.document_count} |",
        (
            "| Normal pipeline runs | "
            f"{report.execution.baseline_pipeline_runs} |"
        ),
        (
            "| Single-fault pipeline runs | "
            f"{report.execution.scenario_pipeline_runs} |"
        ),
        f"| Analyzer runs | {report.execution.analyzer_runs} |",
        f"| Local stored traces | {report.execution.stored_trace_count} |",
        (
            "| Expected diagnoses matched | "
            f"{matched_count}/{len(report.scenario_results)} |"
        ),
        f"| Corpus SHA-256 | `{report.corpus.corpus_sha256}` |",
        "",
        "## Document variety",
        "",
        "| Dimension | Counts |",
        "| --- | --- |",
        (
            "| Document types | "
            + ", ".join(
                f"{name}: {count}"
                for name, count in report.corpus.document_type_counts.items()
            )
            + " |"
        ),
        (
            "| Input formats | "
            + ", ".join(
                f"{name}: {count}"
                for name, count in report.corpus.format_counts.items()
            )
            + " |"
        ),
        "",
        "## Single-fault scenarios",
        "",
        (
            "| Scenario | Synthetic document | Type | Injection boundary | "
            "Analyzer result | Match |"
        ),
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for result in report.scenario_results:
        lines.append(
            f"| `{result.scenario_id}` | `{result.document_id}` | "
            f"{result.document_type.value} | `{result.fault_injection}` | "
            f"`{result.observed_step}` / `{result.observed_category.value}` | "
            f"{'yes' if result.matched_expected_diagnosis else 'no'} |"
        )
    lines.extend(
        [
            "",
            "## Generated local artifacts",
            "",
            "- `var/portfolio-demo/corpus/*.json`: 50 generated inputs",
            "- `var/portfolio-demo/traces/*.json`: canonical local traces",
            "- `var/portfolio-demo/trace-index.sqlite3`: rebuildable index",
            "- `var/portfolio-demo/report.json`: machine-readable summary",
            "- `var/portfolio-demo/report.md`: this human-readable summary",
            "",
            (
                "Fault names remain in scenario fixture/report metadata only; "
                "they are not passed to the analyzer or serialized into traces."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def run_demo(
    project_root: Path,
    *,
    scenario_fixture: Path | None = None,
) -> DemoReport:
    resolved_root = project_root.resolve()
    fixture_path = (
        scenario_fixture
        if scenario_fixture is not None
        else resolved_root / "fixtures" / "demo_scenarios.json"
    )
    scenarios = load_demo_scenarios(fixture_path)
    documents = generate_synthetic_corpus()
    documents_by_number = {
        number: document for number, document in enumerate(documents, start=1)
    }
    output_root = _prepare_output(resolved_root)
    _write_corpus(output_root, documents)
    trace_store = TraceStore(output_root)

    expected_by_number: dict[int, ExpectedOutcome] = {}
    baseline_successes = 0
    for number, document in documents_by_number.items():
        trace = run_pipeline(document)
        trace_store.save(trace)
        if trace.status is TraceStatus.SUCCESS:
            baseline_successes += 1
        expected_by_number[number] = _expected_from_baseline(trace)

    scenario_results: list[ScenarioResult] = []
    for scenario in scenarios:
        document = documents_by_number[scenario.document_number]
        expected = expected_by_number[scenario.document_number]
        trace = run_pipeline(
            document,
            _fault_override(scenario.fault_injection),
        )
        trace_store.save(trace)
        diagnosis = analyze(trace, expected)
        scenario_results.append(
            _scenario_result(scenario, document, expected, diagnosis)
        )

    marker_counts = Counter(
        document.content.splitlines()[0] for document in documents
    )
    type_counts = {
        "contract": marker_counts["CONTRACT"],
        "invoice": marker_counts["INVOICE"],
        "report": marker_counts["REPORT"],
        "correspondence": marker_counts["NOTICE"],
    }
    format_counts = Counter(document.format for document in documents)
    report = DemoReport(
        evidence_boundary=EvidenceBoundary(),
        corpus=CorpusEvidence(
            document_count=len(documents),
            provenance="deterministic_synthetic_generator",
            document_type_counts=type_counts,
            format_counts=dict(sorted(format_counts.items())),
            corpus_sha256=_corpus_hash(documents),
        ),
        execution=ExecutionEvidence(
            mode="deterministic_offline",
            baseline_pipeline_runs=len(documents),
            scenario_pipeline_runs=len(scenarios),
            analyzer_runs=len(scenarios),
            stored_trace_count=len(trace_store.list()),
        ),
        scenario_fixture_sha256=hashlib.sha256(
            fixture_path.read_bytes()
        ).hexdigest(),
        scenario_results=scenario_results,
        verification=VerificationEvidence(
            all_baselines_succeeded=baseline_successes == len(documents),
            all_scenarios_matched=all(
                result.matched_expected_diagnosis
                for result in scenario_results
            ),
        ),
    )
    report_json = json.dumps(
        report.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    (output_root / "report.json").write_text(
        report_json + "\n",
        encoding="utf-8",
    )
    (output_root / "report.md").write_text(
        _render_markdown(report),
        encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the deterministic local synthetic portfolio demo."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="Repository root; output replaces only var/portfolio-demo.",
    )
    args = parser.parse_args()
    report = run_demo(args.project_root)
    output_root = args.project_root.resolve() / DEMO_DIRECTORY
    print(f"Synthetic documents: {report.corpus.document_count}")
    print(
        "Matched scenario diagnoses: "
        f"{sum(item.matched_expected_diagnosis for item in report.scenario_results)}"
        f"/{len(report.scenario_results)}"
    )
    print(f"Stored local traces: {report.execution.stored_trace_count}")
    print(f"JSON report: {output_root / 'report.json'}")
    print(f"Markdown report: {output_root / 'report.md'}")
    return 0 if report.verification.all_scenarios_matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
