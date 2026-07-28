from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from .models import (
    ClassificationOutput,
    DocumentType,
    ExtractionOutput,
    IntakeOutput,
    MoneyAmount,
    RawDocument,
    SummaryOutput,
)
from .runtime import (
    HttpTransport,
    OllamaSummaryAdapter,
    RuntimeAdapter,
    RuntimeConfig,
    RuntimeSummary,
)
from .tracing import (
    CaptureMetadata,
    ConfidenceProvenance,
    ProviderFieldsProvenance,
    Trace,
    Tracer,
)

_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_AMOUNT = re.compile(r"\b([A-Z]{3})\s+(\d+(?:\.\d{2})?)\b")


def intake(document: RawDocument) -> IntakeOutput:
    normalized = "\n".join(line.strip() for line in document.content.splitlines())
    return IntakeOutput(
        document_id=document.document_id,
        title=document.title,
        content=normalized,
        char_count=len(normalized),
    )


def _labeled_values(content: str, label: str) -> list[str]:
    prefix = f"{label}:"
    for line in content.splitlines():
        if line.lower().startswith(prefix.lower()):
            return [item.strip() for item in line[len(prefix) :].split(";") if item.strip()]
    return []


def extract(accepted: IntakeOutput) -> ExtractionOutput:
    return ExtractionOutput(
        names=_labeled_values(accepted.content, "Parties"),
        dates=_DATE.findall(accepted.content),
        amounts=[
            MoneyAmount(currency=currency, value=Decimal(value))
            for currency, value in _AMOUNT.findall(accepted.content)
        ],
        key_terms=_labeled_values(accepted.content, "Key terms"),
    )


def classify(
    accepted: IntakeOutput, entities: ExtractionOutput
) -> ClassificationOutput:
    del entities
    marker = accepted.content.splitlines()[0].upper()
    if marker == "CONTRACT":
        document_type = DocumentType.CONTRACT
    elif marker == "INVOICE":
        document_type = DocumentType.INVOICE
    elif marker == "REPORT":
        document_type = DocumentType.REPORT
    else:
        document_type = DocumentType.CORRESPONDENCE
    return ClassificationOutput(
        document_type=document_type,
        confidence=5,
        rationale=f"Deterministic document marker: {marker}.",
    )


def summarize(
    accepted: IntakeOutput,
    entities: ExtractionOutput,
    classification: ClassificationOutput,
) -> SummaryOutput:
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    for amount in entities.amounts:
        totals[amount.currency] += amount.value

    if classification.document_type is DocumentType.CONTRACT and len(entities.names) >= 2:
        overview = f"Contract between {entities.names[0]} and {entities.names[1]}."
    elif classification.document_type is DocumentType.INVOICE:
        overview = f"Invoice with {len(entities.amounts)} monetary line item(s)."
    elif classification.document_type is DocumentType.REPORT:
        overview = "Structured project report."
    else:
        overview = "Structured correspondence notice."

    return SummaryOutput(
        title=accepted.title,
        document_type=classification.document_type,
        overview=overview,
        parties=entities.names,
        dates=entities.dates,
        monetary_totals=dict(totals),
        key_points=entities.key_terms,
    )


IntakeStep = Callable[[RawDocument], IntakeOutput]
ExtractionStep = Callable[[IntakeOutput], ExtractionOutput]
ClassificationStep = Callable[
    [IntakeOutput, ExtractionOutput], ClassificationOutput
]
SummarizationStep = Callable[
    [IntakeOutput, ExtractionOutput, ClassificationOutput], SummaryOutput
]


@dataclass(frozen=True)
class StepOverrides:
    intake: IntakeStep | None = None
    extraction: ExtractionStep | None = None
    classification: ClassificationStep | None = None
    summarization: SummarizationStep | None = None

    def active_steps(self) -> tuple[str, ...]:
        return tuple(
            name
            for name in (
                "intake",
                "extraction",
                "classification",
                "summarization",
            )
            if getattr(self, name) is not None
        )


def run_pipeline(
    document: RawDocument,
    overrides: StepOverrides | None = None,
    *,
    runtime: RuntimeConfig | None = None,
    transport: HttpTransport | None = None,
) -> Trace:
    selected = overrides or StepOverrides()
    runtime_config = runtime or RuntimeConfig()
    tracer = Tracer()

    try:
        intake_step = selected.intake or intake
        accepted = tracer.capture(
            "intake",
            document,
            lambda: intake_step(document),
        )

        extraction_step = selected.extraction or extract
        entities = tracer.capture(
            "extraction",
            accepted,
            lambda: extraction_step(accepted),
        )

        classification_step = selected.classification or classify
        classification = tracer.capture(
            "classification",
            {"accepted": accepted, "entities": entities},
            lambda: classification_step(accepted, entities),
        )

        runtime_summary: RuntimeSummary | None = None
        summarization_step: SummarizationStep
        if selected.summarization is not None:
            summarization_step = selected.summarization
        elif runtime_config.adapter is RuntimeAdapter.OLLAMA:
            adapter = OllamaSummaryAdapter(runtime_config, transport)

            def ollama_summarization_step(
                accepted_input: IntakeOutput,
                entity_input: ExtractionOutput,
                classification_input: ClassificationOutput,
            ) -> SummaryOutput:
                nonlocal runtime_summary
                runtime_summary = adapter(
                    accepted_input,
                    entity_input,
                    classification_input,
                )
                return runtime_summary.output

            summarization_step = ollama_summarization_step

        else:
            summarization_step = summarize

        def runtime_metadata() -> CaptureMetadata | None:
            if runtime_summary is None:
                return None
            return CaptureMetadata(
                prompt=runtime_summary.evidence.prompt,
                raw_response=runtime_summary.evidence.raw_response,
                token_count=runtime_summary.evidence.token_count,
                provider_fields_provenance=ProviderFieldsProvenance.LOCAL_OLLAMA,
                confidence=3,
                confidence_provenance=ConfidenceProvenance.SCHEMA_VALIDATION,
            )

        summary = tracer.capture(
            "summarization",
            {
                "accepted": accepted,
                "entities": entities,
                "classification": classification,
            },
            lambda: summarization_step(accepted, entities, classification),
            runtime_metadata,
        )
    except Exception:
        return tracer.finish(None)

    return tracer.finish(summary)
