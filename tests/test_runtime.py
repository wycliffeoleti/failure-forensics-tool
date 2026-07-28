from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from failure_forensics.models import RawDocument
from failure_forensics.pipeline import run_pipeline
from failure_forensics.runtime import (
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    HttpRequest,
    RuntimeAdapter,
    RuntimeConfig,
    loopback_http_transport,
)
from failure_forensics.tracing import (
    ConfidenceProvenance,
    ProviderFieldsProvenance,
    TraceStatus,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "documents"


def load_document() -> RawDocument:
    return RawDocument.model_validate_json(
        (FIXTURES / "healthy_contract.json").read_text()
    )


class FakeTransport:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.requests: list[HttpRequest] = []

    def __call__(self, request: HttpRequest) -> bytes:
        self.requests.append(request)
        return json.dumps(self.responses.pop(0)).encode()


def test_default_runtime_is_deterministic_and_never_calls_transport() -> None:
    def blocked_transport(_request: HttpRequest) -> bytes:
        raise AssertionError("offline default attempted a network call")

    trace = run_pipeline(load_document(), transport=blocked_transport)

    assert trace.status is TraceStatus.SUCCESS
    assert trace.final_output is not None
    assert trace.final_output["overview"].startswith("Contract between")
    assert all(
        span.provider_fields_provenance is ProviderFieldsProvenance.UNAVAILABLE
        for span in trace.spans
    )


def test_runtime_configuration_only_accepts_explicit_known_adapters() -> None:
    assert RuntimeConfig().adapter is RuntimeAdapter.DETERMINISTIC
    with pytest.raises(ValueError, match="adapter"):
        RuntimeConfig(adapter="remote")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="approved local model"):
        RuntimeConfig(model="unapproved-model")


@pytest.mark.parametrize("timeout", [0, -1, math.nan, math.inf, -math.inf])
def test_runtime_configuration_rejects_unsafe_timeouts(timeout: float) -> None:
    with pytest.raises(ValueError, match="finite positive"):
        RuntimeConfig(timeout_seconds=timeout)


def test_default_transport_rejects_non_loopback_url_before_io() -> None:
    with pytest.raises(ValueError, match="fixed loopback"):
        loopback_http_transport(HttpRequest("GET", "https://example.invalid"))


def test_default_transport_rejects_unapproved_method_before_io() -> None:
    with pytest.raises(ValueError, match="method"):
        loopback_http_transport(HttpRequest("DELETE", f"{OLLAMA_BASE_URL}/api/tags"))


def test_explicit_ollama_runtime_uses_only_fixed_loopback_endpoints() -> None:
    generated = {
        "title": "Sensor Supply Agreement",
        "document_type": "contract",
        "overview": "Local model summary.",
        "parties": ["Acme Robotics GmbH", "Nova Components AG"],
        "dates": ["2026-08-01"],
        "monetary_totals": {"EUR": "12000.00"},
        "key_points": ["sensor supply", "24 months"],
    }
    transport = FakeTransport(
        [
            {"models": [{"name": OLLAMA_MODEL}]},
            {
                "model": OLLAMA_MODEL,
                "response": json.dumps(generated),
                "prompt_eval_count": 123,
                "eval_count": 45,
                "done": True,
            },
        ]
    )

    trace = run_pipeline(
        load_document(),
        runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
        transport=transport,
    )

    assert trace.status is TraceStatus.SUCCESS
    assert trace.final_output == generated
    assert [(request.method, request.url) for request in transport.requests] == [
        ("GET", f"{OLLAMA_BASE_URL}/api/tags"),
        ("POST", f"{OLLAMA_BASE_URL}/api/generate"),
    ]
    request_payload = json.loads(transport.requests[1].body or b"{}")
    assert request_payload["model"] == OLLAMA_MODEL
    assert request_payload["stream"] is False
    assert request_payload["format"] == "json"
    assert request_payload["think"] is False
    assert request_payload["options"] == {"temperature": 0, "seed": 0}

    span = trace.spans[-1]
    assert span.provider_fields_provenance is ProviderFieldsProvenance.LOCAL_OLLAMA
    assert span.confidence_provenance is ConfidenceProvenance.SCHEMA_VALIDATION
    assert span.prompt is not None
    assert span.raw_response == json.dumps(generated)
    assert span.token_count == 168
    assert span.confidence == 3


@pytest.mark.parametrize(
    ("prompt_eval_count", "eval_count"),
    [(True, 4), (4, False)],
)
def test_ollama_runtime_rejects_boolean_token_counts(
    prompt_eval_count: bool | int,
    eval_count: bool | int,
) -> None:
    generated = {
        "title": "Sensor Supply Agreement",
        "document_type": "contract",
        "overview": "Local model summary.",
        "parties": ["Acme Robotics GmbH", "Nova Components AG"],
        "dates": ["2026-08-01"],
        "monetary_totals": {"EUR": "12000.00"},
        "key_points": ["sensor supply"],
    }
    transport = FakeTransport(
        [
            {"models": [{"name": OLLAMA_MODEL}]},
            {
                "model": OLLAMA_MODEL,
                "response": json.dumps(generated),
                "prompt_eval_count": prompt_eval_count,
                "eval_count": eval_count,
                "done": True,
            },
        ]
    )

    trace = run_pipeline(
        load_document(),
        runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
        transport=transport,
    )

    assert trace.status is TraceStatus.SUCCESS
    assert trace.spans[-1].token_count is None


def test_ollama_runtime_checks_model_before_generation() -> None:
    transport = FakeTransport([{"models": [{"name": "another-local-model"}]}])

    trace = run_pipeline(
        load_document(),
        runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
        transport=transport,
    )

    assert trace.status is TraceStatus.FAILURE
    assert len(transport.requests) == 1
    assert transport.requests[0].url == f"{OLLAMA_BASE_URL}/api/tags"
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "OllamaUnavailableError"
    assert OLLAMA_MODEL in trace.spans[-1].error.message


def test_ollama_runtime_rejects_generation_from_an_unexpected_model() -> None:
    transport = FakeTransport(
        [
            {"models": [{"name": OLLAMA_MODEL}]},
            {
                "model": "another-local-model",
                "response": "{}",
                "done": True,
            },
        ]
    )

    trace = run_pipeline(
        load_document(),
        runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
        transport=transport,
    )

    assert trace.status is TraceStatus.FAILURE
    assert trace.final_output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "OllamaProtocolError"
    assert "unexpected model" in trace.spans[-1].error.message


def test_ollama_runtime_rejects_invalid_typed_json() -> None:
    transport = FakeTransport(
        [
            {"models": [{"name": OLLAMA_MODEL}]},
            {"model": OLLAMA_MODEL, "response": '{"overview":"incomplete"}', "done": True},
        ]
    )

    trace = run_pipeline(
        load_document(),
        runtime=RuntimeConfig(adapter=RuntimeAdapter.OLLAMA),
        transport=transport,
    )

    assert trace.status is TraceStatus.FAILURE
    assert trace.final_output is None
    assert trace.spans[-1].error is not None
    assert trace.spans[-1].error.error_type == "ValidationError"
