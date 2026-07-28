from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from pydantic import ValidationError

from .models import ClassificationOutput, ExtractionOutput, IntakeOutput, SummaryOutput

OLLAMA_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "qwen3.5:9b-64k"
_ALLOWED_URLS = {
    f"{OLLAMA_BASE_URL}/api/tags",
    f"{OLLAMA_BASE_URL}/api/generate",
}
_ALLOWED_REQUESTS = {
    ("GET", f"{OLLAMA_BASE_URL}/api/tags"),
    ("POST", f"{OLLAMA_BASE_URL}/api/generate"),
}


class RuntimeAdapter(StrEnum):
    DETERMINISTIC = "deterministic"
    OLLAMA = "ollama"


@dataclass(frozen=True)
class RuntimeConfig:
    """Explicit runtime selection; construction never performs I/O."""

    adapter: RuntimeAdapter = RuntimeAdapter.DETERMINISTIC
    model: str = OLLAMA_MODEL
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        try:
            selected = RuntimeAdapter(self.adapter)
        except ValueError as exc:
            raise ValueError(f"unsupported runtime adapter: {self.adapter}") from exc
        object.__setattr__(self, "adapter", selected)
        if self.model != OLLAMA_MODEL:
            raise ValueError(f"model must be the approved local model {OLLAMA_MODEL!r}")
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite positive")


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    body: bytes | None = None
    timeout_seconds: float = 120.0


HttpTransport = Callable[[HttpRequest], bytes]


class OllamaUnavailableError(RuntimeError):
    pass


class OllamaProtocolError(RuntimeError):
    pass


@dataclass(frozen=True)
class RuntimeEvidence:
    prompt: str
    raw_response: str
    token_count: int | None


@dataclass(frozen=True)
class RuntimeSummary:
    output: SummaryOutput
    evidence: RuntimeEvidence


def loopback_http_transport(request: HttpRequest) -> bytes:
    """Perform one request after enforcing the adapter's fixed loopback allowlist."""

    if request.url not in _ALLOWED_URLS:
        raise ValueError("Ollama transport only permits the fixed loopback API endpoints")
    if (request.method, request.url) not in _ALLOWED_REQUESTS:
        raise ValueError("Ollama transport only permits the approved method for each endpoint")
    headers = {"Accept": "application/json"}
    if request.body is not None:
        headers["Content-Type"] = "application/json"
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(
            Request(
                request.url,
                data=request.body,
                headers=headers,
                method=request.method,
            ),
            timeout=request.timeout_seconds,
        ) as response:
            return response.read()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise OllamaUnavailableError(
            f"local Ollama request failed at {request.url}: {type(exc).__name__}"
        ) from exc


def _decode_object(raw: bytes, context: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OllamaProtocolError(f"{context} returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise OllamaProtocolError(f"{context} returned a non-object JSON value")
    return value


class OllamaSummaryAdapter:
    def __init__(
        self,
        config: RuntimeConfig,
        transport: HttpTransport | None = None,
    ) -> None:
        if config.adapter is not RuntimeAdapter.OLLAMA:
            raise ValueError("OllamaSummaryAdapter requires adapter='ollama'")
        self._config = config
        self._transport = transport or loopback_http_transport

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> bytes:
        url = f"{OLLAMA_BASE_URL}{path}"
        if url not in _ALLOWED_URLS:
            raise ValueError("unapproved Ollama path")
        body = (
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            if payload is not None
            else None
        )
        return self._transport(
            HttpRequest(method, url, body, self._config.timeout_seconds)
        )

    def _require_model(self) -> None:
        payload = _decode_object(self._request("GET", "/api/tags"), "Ollama model list")
        models = payload.get("models")
        if not isinstance(models, list):
            raise OllamaProtocolError("Ollama model list omitted the models array")
        names = {
            item.get("name")
            for item in models
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
        if self._config.model not in names:
            raise OllamaUnavailableError(
                f"approved local model {self._config.model!r} is not available in Ollama"
            )

    def __call__(
        self,
        accepted: IntakeOutput,
        entities: ExtractionOutput,
        classification: ClassificationOutput,
    ) -> RuntimeSummary:
        self._require_model()
        prompt = self._prompt(accepted, entities, classification)
        response = _decode_object(
            self._request(
                "POST",
                "/api/generate",
                {
                    "model": self._config.model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "think": False,
                    "options": {"temperature": 0, "seed": 0},
                },
            ),
            "Ollama generation",
        )
        if response.get("model") != self._config.model:
            raise OllamaProtocolError("Ollama generation returned an unexpected model")
        if response.get("done") is not True:
            raise OllamaProtocolError("Ollama generation did not finish")
        raw_response = response.get("response")
        if not isinstance(raw_response, str):
            raise OllamaProtocolError("Ollama generation omitted its response string")
        try:
            output = SummaryOutput.model_validate_json(raw_response)
        except ValidationError:
            raise
        prompt_tokens = response.get("prompt_eval_count")
        output_tokens = response.get("eval_count")
        token_count = (
            prompt_tokens + output_tokens
            if type(prompt_tokens) is int
            and prompt_tokens >= 0
            and type(output_tokens) is int
            and output_tokens >= 0
            else None
        )
        return RuntimeSummary(
            output=output,
            evidence=RuntimeEvidence(prompt, raw_response, token_count),
        )

    @staticmethod
    def _prompt(
        accepted: IntakeOutput,
        entities: ExtractionOutput,
        classification: ClassificationOutput,
    ) -> str:
        inputs = {
            "accepted": accepted.model_dump(mode="json"),
            "entities": entities.model_dump(mode="json"),
            "classification": classification.model_dump(mode="json"),
        }
        return (
            "Return only one JSON object matching this JSON Schema. Do not add "
            "fields or commentary. Use only the supplied synthetic inputs.\nSchema:\n"
            + json.dumps(SummaryOutput.model_json_schema(), sort_keys=True)
            + "\nInputs:\n"
            + json.dumps(inputs, sort_keys=True)
        )
