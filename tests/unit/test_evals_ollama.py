"""Plan evaluator-ollama-totals-delete-reference: local Ollama models behind the evaluator's
model ids (`ollama/<name>`), through `OpenRouterLlm`'s request path, and the OpenRouter request
left exactly as it was.
"""

import json
import logging

import httpx
import pytest

from language_lab.adapters.openrouter import CHAT_COMPLETIONS, OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.evals import log
from language_lab.evals.ollama import (
    OLLAMA_TIMEOUT_S,
    OllamaLlm,
    fetch_ollama_models,
    is_ollama,
    ollama_url,
)
from tests.support.aio import run as run_async
from tests.support.evals import LOCAL, OLLAMA_URL, OpenRouterStub
from tests.support.openrouter import API_KEY

pytestmark = pytest.mark.p1


def test_ollama_ids_are_the_ollama_prefixed_ones() -> None:
    assert is_ollama("ollama/qwen3:8b")
    assert not is_ollama("openai/gpt-6-luna")


def test_the_url_is_the_flag_else_ollama_host_else_localhost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    assert ollama_url() == "http://localhost:11434"
    assert ollama_url("http://box:1234/") == "http://box:1234"

    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0")
    assert ollama_url() == "http://0.0.0.0:11434"
    monkeypatch.setenv("OLLAMA_HOST", ":11434")
    assert ollama_url() == "http://127.0.0.1:11434"
    monkeypatch.setenv("OLLAMA_HOST", "studio.local:9000")
    assert ollama_url() == "http://studio.local:9000"
    monkeypatch.setenv("OLLAMA_HOST", "https://ollama.example")
    assert ollama_url() == "https://ollama.example"
    assert ollama_url("http://flag:1") == "http://flag:1"


def test_a_request_goes_to_ollama_with_one_model_no_provider_no_key() -> None:
    stub = OpenRouterStub()
    llm = OllamaLlm(LOCAL, OLLAMA_URL + "/", transport=stub.transport)

    reply = run_async(llm.translate(Language.FR, "bonjour"))

    assert reply.russian == "перевод"
    [request] = stub.ollama_requests
    assert str(request.url) == f"{OLLAMA_URL}/v1/chat/completions"
    assert "authorization" not in request.headers
    body = json.loads(request.content)
    assert list(body) == ["model", "messages", "response_format", "stream"]
    assert body["model"] == "qwen3:8b" and body["stream"] is False
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["name"] == "translation"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    run_async(llm.aclose())


def test_the_openrouter_request_is_unchanged() -> None:
    """Never: the OpenRouter body and headers stay as they were."""
    seen: list[httpx.Request] = []
    stub = OpenRouterStub()

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return stub._handle(request)

    llm = OpenRouterLlm(API_KEY, ["a/x", "b/y"], transport=httpx.MockTransport(handle))
    run_async(llm.translate(Language.EN, "hello"))

    [request] = seen
    assert str(request.url) == CHAT_COMPLETIONS
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    body = json.loads(request.content)
    assert list(body) == ["models", "messages", "response_format", "provider"]
    assert body["models"] == ["a/x", "b/y"]
    assert body["provider"] == {"require_parameters": True}
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "translation",
            "strict": True,
            "schema": body["response_format"]["json_schema"]["schema"],
        },
    }
    run_async(llm.aclose())


def test_invalid_output_is_retried_once_like_openrouter() -> None:
    stub = OpenRouterStub(invalid_models={LOCAL})
    llm = OllamaLlm(LOCAL, OLLAMA_URL, transport=stub.transport)

    with pytest.raises(AppError) as caught:
        run_async(llm.translate(Language.EN, "hello"))

    assert caught.value.code == ErrorCode.LLM_INVALID_OUTPUT
    assert len(stub.ollama_requests) == 2


def test_ollama_down_is_llm_failed_with_the_reason_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=log.LOGGER_NAME)
    stub = OpenRouterStub(ollama_down=True)
    llm = OllamaLlm(LOCAL, OLLAMA_URL, transport=stub.transport, diagnostics=log.logger)

    with pytest.raises(AppError) as caught:
        run_async(llm.translate(Language.EN, "hello"))

    assert caught.value.code == ErrorCode.LLM_FAILED
    assert f"{LOCAL}: failed: ConnectError: connection refused" in caplog.text


def test_a_429_from_ollama_is_the_models_failure_not_infra() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "busy"}})

    llm = OllamaLlm(LOCAL, OLLAMA_URL, transport=httpx.MockTransport(handle))

    with pytest.raises(AppError) as caught:
        run_async(llm.translate(Language.EN, "hello"))

    assert type(caught.value) is AppError and caught.value.code == ErrorCode.LLM_FAILED


def test_a_timeout_names_the_longer_local_limit(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=log.LOGGER_NAME)

    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    llm = OllamaLlm(
        LOCAL, OLLAMA_URL, transport=httpx.MockTransport(handle), diagnostics=log.logger
    )

    with pytest.raises(AppError):
        run_async(llm.translate(Language.EN, "hello"))

    assert f"limit {OLLAMA_TIMEOUT_S:g}s per phase" in caplog.text


def test_installed_models_are_listed_as_ollama_ids() -> None:
    stub = OpenRouterStub(ollama_models=["qwen3:8b", "gemma4:12b"])

    found = run_async(fetch_ollama_models(OLLAMA_URL, stub.transport))

    assert [m.id for m in found] == ["ollama/gemma4:12b", "ollama/qwen3:8b"]


def test_an_unreachable_ollama_raises_an_http_error() -> None:
    stub = OpenRouterStub(ollama_down=True)

    with pytest.raises(httpx.HTTPError):
        run_async(fetch_ollama_models(OLLAMA_URL, stub.transport))
