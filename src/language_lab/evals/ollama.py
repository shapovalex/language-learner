"""Local models through Ollama, for the evaluator only: a model id `ollama/<name>` (for example
`ollama/qwen3:8b`) is sent to a local Ollama server's OpenAI-compatible endpoint instead of
OpenRouter, so local and hosted models can be compared on the same datasets.

`OllamaLlm` is `OpenRouterLlm` with another URL and body: the same prompts, strict JSON Schemas,
validation, single invalid-output retry and diagnostics. The body is `{model, messages,
response_format, stream: false}` (no fallback list, no `provider`), sent without a key and with
a longer timeout, since local models are slow. The server is `--ollama-url`, else `OLLAMA_HOST`,
else `http://localhost:11434`.
"""

import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.evals.models import ModelInfo

OLLAMA_PREFIX = "ollama/"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_PORT = 11434
DEFAULT_OLLAMA_HOST = "127.0.0.1"
# A local model answering an `examples` request on a laptop can take minutes
OLLAMA_TIMEOUT_S = 600.0
# Listing installed models: a local server answers at once or isn't running
TAGS_TIMEOUT_S = 5.0


def is_ollama(model: str) -> bool:
    return model.startswith(OLLAMA_PREFIX)


def ollama_url(flag: str | None = None) -> str:
    """The Ollama server's base URL: `flag`, else `OLLAMA_HOST`, else localhost:11434.
    A value without a scheme gets `http://`, one without a port gets 11434, and one without a
    host gets 127.0.0.1, as Ollama's own client reads `OLLAMA_HOST`.
    """
    value = (flag or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).strip().rstrip("/")
    if "://" not in value:
        value = f"http://{value}"
        if urlsplit(value).port is None:
            value = f"{value}:{DEFAULT_OLLAMA_PORT}"
    parts = urlsplit(value)
    if not parts.hostname:  # ":11434", as Ollama's client reads it: the local host
        value = parts._replace(netloc=f"{DEFAULT_OLLAMA_HOST}{parts.netloc}").geturl()
    return value


class OllamaLlm(OpenRouterLlm):
    """One Ollama model (`ollama/<name>`) through `OpenRouterLlm`'s request path."""

    def __init__(
        self,
        model: str,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        diagnostics: logging.Logger | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        timeout: float = OLLAMA_TIMEOUT_S,
    ) -> None:
        super().__init__(
            "",
            [model],
            transport=transport,
            diagnostics=diagnostics,
            sleep=sleep,
            timeout=timeout,
        )
        del self._http.headers["Authorization"]  # a local server takes no key
        self._name = model.removeprefix(OLLAMA_PREFIX)
        self._base = base_url.rstrip("/")

    @property
    def _url(self) -> str:
        return f"{self._base}/v1/chat/completions"

    def _body(
        self, messages: list[dict[str, str]], name: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "model": self._name,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
            "stream": False,
        }

    @staticmethod
    def _busy(response: httpx.Response, parsed: object) -> str | None:
        return None  # no account limits on a local server: every failure is the model's


def parse_ollama_models(body: Any) -> list[ModelInfo]:
    """The installed models in a `GET /api/tags` body, as `ollama/<name>`, by id."""
    found = []
    for raw in body.get("models", []) if isinstance(body, dict) else []:
        if not isinstance(raw, dict):
            continue
        name = raw.get("name") or raw.get("model")
        if not isinstance(name, str) or not name.strip():
            continue
        found.append(ModelInfo(id=f"{OLLAMA_PREFIX}{name}", name=f"{name} (Ollama, local)"))
    return sorted(found, key=lambda m: m.id)


async def fetch_ollama_models(
    base_url: str, transport: httpx.AsyncBaseTransport | None = None
) -> list[ModelInfo]:
    """Raises `httpx.HTTPError` or `ValueError` when Ollama can't be read."""
    async with httpx.AsyncClient(transport=transport, timeout=TAGS_TIMEOUT_S) as http:
        response = await http.get(f"{base_url.rstrip('/')}/api/tags")
        response.raise_for_status()
        return parse_ollama_models(response.json())
