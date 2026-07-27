import json
from pathlib import Path

from failure_forensics.models import DocumentType, RawDocument
from failure_forensics.pipeline import classify, extract, intake, summarize


FIXTURES = Path(__file__).parents[1] / "fixtures" / "documents"


def load_document(name: str) -> RawDocument:
    return RawDocument.model_validate_json((FIXTURES / name).read_text())


def test_healthy_contract_flows_through_four_typed_steps() -> None:
    document = load_document("healthy_contract.json")

    accepted = intake(document)
    entities = extract(accepted)
    classification = classify(accepted, entities)
    summary = summarize(accepted, entities, classification)

    assert accepted.char_count == 213
    assert entities.model_dump(mode="json") == {
        "names": ["Acme Robotics GmbH", "Nova Components AG"],
        "dates": ["2026-08-01"],
        "amounts": [{"currency": "EUR", "value": "12000.00"}],
        "key_terms": ["sensor supply", "24 months"],
    }
    assert classification.document_type is DocumentType.CONTRACT
    assert classification.confidence == 5
    assert summary.model_dump(mode="json") == {
        "title": "Sensor Supply Agreement",
        "document_type": "contract",
        "overview": "Contract between Acme Robotics GmbH and Nova Components AG.",
        "parties": ["Acme Robotics GmbH", "Nova Components AG"],
        "dates": ["2026-08-01"],
        "monetary_totals": {"EUR": "12000.00"},
        "key_points": ["sensor supply", "24 months"],
    }


def test_all_four_committed_documents_are_synthetic_and_parseable() -> None:
    fixture_names = sorted(path.name for path in FIXTURES.glob("*.json"))

    assert fixture_names == [
        "ambiguous_notice.json",
        "healthy_contract.json",
        "missing_date_contract.json",
        "mixed_currency_invoice.json",
    ]
    for name in fixture_names:
        payload = json.loads((FIXTURES / name).read_text())
        assert payload["provenance"] == "hand_authored_synthetic"
        assert "fault" not in json.dumps(payload).lower()
        assert load_document(name).content
