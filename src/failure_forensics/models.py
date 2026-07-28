from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DocumentType(StrEnum):
    CONTRACT = "contract"
    INVOICE = "invoice"
    REPORT = "report"
    CORRESPONDENCE = "correspondence"


class RawDocument(StrictModel):
    document_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    format: Literal["text", "markdown", "simulated_pdf_text"]
    content: str = Field(min_length=1)
    provenance: Literal[
        "hand_authored_synthetic",
        "deterministic_synthetic_generator",
    ]


class IntakeOutput(StrictModel):
    document_id: str
    title: str
    content: str
    char_count: int = Field(ge=1)


class MoneyAmount(StrictModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    value: Decimal = Field(ge=0, decimal_places=2)


class ExtractionOutput(StrictModel):
    names: list[str]
    dates: list[date]
    amounts: list[MoneyAmount]
    key_terms: list[str]


class ClassificationOutput(StrictModel):
    document_type: DocumentType
    confidence: int = Field(ge=1, le=5)
    rationale: str = Field(min_length=1)


class SummaryOutput(StrictModel):
    title: str
    document_type: DocumentType
    overview: str
    parties: list[str]
    dates: list[date]
    monetary_totals: dict[str, Decimal]
    key_points: list[str]
