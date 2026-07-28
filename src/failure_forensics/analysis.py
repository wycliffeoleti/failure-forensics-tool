from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import ValidationError

from .models import (
    ClassificationOutput,
    DocumentType,
    ExtractionOutput,
    IntakeOutput,
    StrictModel,
    SummaryOutput,
)
from .taxonomy import FailureCategory
from .tracing import ConfidenceProvenance, Span, SpanStatus, Trace


StepName = Literal[
    "intake", "extraction", "classification", "summarization"
]


class ExpectedOutcome(StrictModel):
    extraction: ExtractionOutput
    document_type: DocumentType
    summary: SummaryOutput


class EvidenceItem(StrictModel):
    sequence: int
    step_name: StepName
    attribute: str
    expected: Any
    observed: Any


class Diagnosis(StrictModel):
    earliest_divergent_step: StepName
    category: FailureCategory
    confidence: int
    confidence_provenance: ConfidenceProvenance
    explanation: str
    evidence_chain: list[EvidenceItem]


class NoDivergenceError(ValueError):
    pass


def _span(trace: Trace, step_name: StepName) -> Span | None:
    return next(
        (span for span in trace.spans if span.step_name == step_name),
        None,
    )


def _diagnosis(
    *,
    step_name: StepName,
    category: FailureCategory,
    explanation: str,
    evidence_chain: list[EvidenceItem],
) -> Diagnosis:
    return Diagnosis(
        earliest_divergent_step=step_name,
        category=category,
        confidence=5,
        confidence_provenance=ConfidenceProvenance.DETERMINISTIC_RULE,
        explanation=explanation,
        evidence_chain=evidence_chain,
    )


def _prompt_failure(
    *,
    step_name: StepName,
    sequence: int,
    expected: Any,
    observed: Any,
    error: Any = None,
) -> Diagnosis:
    required_fields = (
        sorted(expected) if isinstance(expected, dict) else ["typed output"]
    )
    observed_fields = (
        sorted(observed) if isinstance(observed, dict) else observed
    )
    return _diagnosis(
        step_name=step_name,
        category=FailureCategory.PROMPT_FAILURE,
        explanation=(
            f"{step_name} did not produce its required typed local output."
        ),
        evidence_chain=[
            EvidenceItem(
                sequence=sequence,
                step_name=step_name,
                attribute="required_fields",
                expected=required_fields,
                observed=observed_fields,
            ),
            EvidenceItem(
                sequence=sequence,
                step_name=step_name,
                attribute="output",
                expected=expected,
                observed=error if error is not None else observed,
            ),
        ],
    )


def _unsupported_extraction_values(
    observed: dict[str, Any],
    source_content: str,
) -> dict[str, list[Any]]:
    folded_source = source_content.casefold()
    unsupported: dict[str, list[Any]] = {}

    for field_name in ("names", "dates", "key_terms"):
        values = observed.get(field_name, [])
        missing_support = [
            value
            for value in values
            if str(value).casefold() not in folded_source
        ]
        if missing_support:
            unsupported[field_name] = missing_support

    unsupported_amounts: list[Any] = []
    for amount in observed.get("amounts", []):
        try:
            value = Decimal(str(amount["value"]))
            source_token = f"{amount['currency']} {value:.2f}".casefold()
        except (InvalidOperation, KeyError, TypeError):
            unsupported_amounts.append(amount)
            continue
        if source_token not in folded_source:
            unsupported_amounts.append(amount)
    if unsupported_amounts:
        unsupported["amounts"] = unsupported_amounts
    return unsupported


def _missing_list_values(
    expected: list[Any],
    observed: list[Any],
) -> list[Any]:
    return [value for value in expected if value not in observed]


def _analyze_intake(
    trace: Trace,
    _expected: ExpectedOutcome,
) -> Diagnosis | None:
    span = _span(trace, "intake")
    if span is None:
        return _prompt_failure(
            step_name="intake",
            sequence=0,
            expected={
                "document_id": None,
                "title": None,
                "content": None,
                "char_count": None,
            },
            observed=None,
        )

    source_content = str(span.input.get("content", ""))
    normalized_content = "\n".join(
        line.strip() for line in source_content.splitlines()
    )
    expected_output = {
        "document_id": span.input.get("document_id"),
        "title": span.input.get("title"),
        "content": normalized_content,
        "char_count": len(normalized_content),
    }
    if span.status is SpanStatus.FAILURE or span.output is None:
        return _prompt_failure(
            step_name="intake",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
            error=span.error.model_dump(mode="json") if span.error else None,
        )
    try:
        observed = IntakeOutput.model_validate(span.output).model_dump(
            mode="json"
        )
    except ValidationError:
        return _prompt_failure(
            step_name="intake",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
        )
    if observed != expected_output:
        return _prompt_failure(
            step_name="intake",
            sequence=span.sequence,
            expected=expected_output,
            observed=observed,
        )
    return None


def _analyze_extraction(
    trace: Trace,
    expected: ExpectedOutcome,
) -> Diagnosis | None:
    span = _span(trace, "extraction")
    expected_output = expected.extraction.model_dump(mode="json")
    if span is None:
        return _prompt_failure(
            step_name="extraction",
            sequence=1,
            expected=expected_output,
            observed=None,
        )
    if span.status is SpanStatus.FAILURE or span.output is None:
        return _prompt_failure(
            step_name="extraction",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
            error=span.error.model_dump(mode="json") if span.error else None,
        )
    try:
        observed_model = ExtractionOutput.model_validate(span.output)
    except ValidationError:
        return _prompt_failure(
            step_name="extraction",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
        )

    observed = observed_model.model_dump(mode="json")
    intake_span = _span(trace, "intake")
    source_content = (
        str(intake_span.input.get("content", "")) if intake_span else ""
    )
    unsupported = _unsupported_extraction_values(observed, source_content)
    if unsupported:
        return _diagnosis(
            step_name="extraction",
            category=FailureCategory.EXTRACTION_HALLUCINATION,
            explanation=(
                "Extraction introduced values that are absent from the "
                "source document."
            ),
            evidence_chain=[
                EvidenceItem(
                    sequence=0,
                    step_name="intake",
                    attribute="source_support",
                    expected=[],
                    observed=unsupported,
                ),
                EvidenceItem(
                    sequence=span.sequence,
                    step_name="extraction",
                    attribute=next(iter(unsupported)),
                    expected=expected_output,
                    observed=observed,
                ),
            ],
        )

    if any(expected_output.values()) and not any(observed.values()):
        return _prompt_failure(
            step_name="extraction",
            sequence=span.sequence,
            expected=expected_output,
            observed=observed,
        )

    for attribute in ("names", "dates", "amounts", "key_terms"):
        missing = _missing_list_values(
            expected_output[attribute],
            observed[attribute],
        )
        if missing:
            return _diagnosis(
                step_name="extraction",
                category=FailureCategory.CONTEXT_LOSS,
                explanation=(
                    f"Extraction omitted source-grounded {attribute}."
                ),
                evidence_chain=[
                    EvidenceItem(
                        sequence=0,
                        step_name="intake",
                        attribute=f"source.{attribute}",
                        expected=expected_output[attribute],
                        observed=expected_output[attribute],
                    ),
                    EvidenceItem(
                        sequence=span.sequence,
                        step_name="extraction",
                        attribute=attribute,
                        expected=expected_output[attribute],
                        observed=observed[attribute],
                    ),
                ],
            )
    return None


def _analyze_classification(
    trace: Trace,
    expected: ExpectedOutcome,
) -> Diagnosis | None:
    span = _span(trace, "classification")
    expected_output = {"document_type": expected.document_type.value}
    if span is None:
        return _prompt_failure(
            step_name="classification",
            sequence=2,
            expected=expected_output,
            observed=None,
        )
    if span.status is SpanStatus.FAILURE or span.output is None:
        return _prompt_failure(
            step_name="classification",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
            error=span.error.model_dump(mode="json") if span.error else None,
        )
    try:
        classification = ClassificationOutput.model_validate(span.output)
    except ValidationError:
        return _prompt_failure(
            step_name="classification",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
        )

    if classification.document_type is not expected.document_type:
        intake_span = _span(trace, "intake")
        source_content = (
            str(intake_span.input.get("content", "")) if intake_span else ""
        )
        marker = source_content.splitlines()[0] if source_content else None
        return _diagnosis(
            step_name="classification",
            category=FailureCategory.MISCLASSIFICATION,
            explanation=(
                "Classification differs from the reviewed expected "
                "document type."
            ),
            evidence_chain=[
                EvidenceItem(
                    sequence=0,
                    step_name="intake",
                    attribute="document_marker",
                    expected=expected.document_type.value,
                    observed=marker,
                ),
                EvidenceItem(
                    sequence=span.sequence,
                    step_name="classification",
                    attribute="document_type",
                    expected=expected.document_type.value,
                    observed=classification.document_type.value,
                ),
            ],
        )
    return None


def _analyze_summary(
    trace: Trace,
    expected: ExpectedOutcome,
) -> Diagnosis | None:
    span = _span(trace, "summarization")
    expected_output = expected.summary.model_dump(mode="json")
    if span is None:
        return _prompt_failure(
            step_name="summarization",
            sequence=3,
            expected=expected_output,
            observed=None,
        )
    if span.status is SpanStatus.FAILURE or span.output is None:
        return _prompt_failure(
            step_name="summarization",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
            error=span.error.model_dump(mode="json") if span.error else None,
        )
    try:
        observed_model = SummaryOutput.model_validate(span.output)
    except ValidationError:
        return _prompt_failure(
            step_name="summarization",
            sequence=span.sequence,
            expected=expected_output,
            observed=span.output,
        )
    observed = observed_model.model_dump(mode="json")

    propagation_attribute: str | None = None
    for attribute in ("title", "document_type", "overview"):
        if observed[attribute] != expected_output[attribute]:
            propagation_attribute = attribute
            break

    expected_totals = expected_output["monetary_totals"]
    observed_totals = observed["monetary_totals"]
    transformed_currency = next(
        (
            currency
            for currency in expected_totals.keys() & observed_totals.keys()
            if expected_totals[currency] != observed_totals[currency]
        ),
        None,
    )
    if propagation_attribute is None and transformed_currency is not None:
        propagation_attribute = "monetary_totals"

    for attribute in ("parties", "dates", "key_points"):
        if propagation_attribute is None and any(
            value not in expected_output[attribute]
            for value in observed[attribute]
        ):
            propagation_attribute = attribute
            break
    if propagation_attribute is None and any(
        currency not in expected_totals for currency in observed_totals
    ):
        propagation_attribute = "monetary_totals"

    if propagation_attribute is not None:
        input_amounts = span.input.get("entities", {}).get("amounts", [])
        return _diagnosis(
            step_name="summarization",
            category=FailureCategory.PROPAGATION_ERROR,
            explanation=(
                "Summarization transformed correct structured input into "
                f"an incorrect {propagation_attribute} value."
            ),
            evidence_chain=[
                EvidenceItem(
                    sequence=1,
                    step_name="extraction",
                    attribute="amounts",
                    expected=expected.extraction.model_dump(mode="json")[
                        "amounts"
                    ],
                    observed=input_amounts,
                ),
                EvidenceItem(
                    sequence=span.sequence,
                    step_name="summarization",
                    attribute=propagation_attribute,
                    expected=expected_output[propagation_attribute],
                    observed=observed[propagation_attribute],
                ),
            ],
        )

    for attribute in ("parties", "dates", "key_points"):
        missing = _missing_list_values(
            expected_output[attribute],
            observed[attribute],
        )
        if missing:
            input_attribute = {
                "parties": "names",
                "dates": "dates",
                "key_points": "key_terms",
            }[attribute]
            input_values = span.input.get("entities", {}).get(
                input_attribute,
                [],
            )
            return _diagnosis(
                step_name="summarization",
                category=FailureCategory.CONTEXT_LOSS,
                explanation=(
                    "Summarization omitted material information present in "
                    f"its structured input: {attribute}."
                ),
                evidence_chain=[
                    EvidenceItem(
                        sequence=1,
                        step_name="extraction",
                        attribute=input_attribute,
                        expected=expected.extraction.model_dump(mode="json")[
                            input_attribute
                        ],
                        observed=input_values,
                    ),
                    EvidenceItem(
                        sequence=span.sequence,
                        step_name="summarization",
                        attribute=attribute,
                        expected=expected_output[attribute],
                        observed=observed[attribute],
                    ),
                ],
            )

    missing_currencies = [
        currency
        for currency in expected_totals
        if currency not in observed_totals
    ]
    if missing_currencies:
        return _diagnosis(
            step_name="summarization",
            category=FailureCategory.CONTEXT_LOSS,
            explanation=(
                "Summarization omitted a currency total present in its "
                "structured input."
            ),
            evidence_chain=[
                EvidenceItem(
                    sequence=1,
                    step_name="extraction",
                    attribute="amounts",
                    expected=expected.extraction.model_dump(mode="json")[
                        "amounts"
                    ],
                    observed=span.input.get("entities", {}).get("amounts", []),
                ),
                EvidenceItem(
                    sequence=span.sequence,
                    step_name="summarization",
                    attribute="monetary_totals",
                    expected=expected_totals,
                    observed=observed_totals,
                ),
            ],
        )
    return None


def analyze(trace: Trace, expected: ExpectedOutcome) -> Diagnosis:
    for rule in (
        _analyze_intake,
        _analyze_extraction,
        _analyze_classification,
        _analyze_summary,
    ):
        diagnosis = rule(trace, expected)
        if diagnosis is not None:
            return diagnosis
    raise NoDivergenceError(
        "Trace matches the reviewed expected outcome."
    )
