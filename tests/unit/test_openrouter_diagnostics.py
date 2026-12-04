"""Plan evaluator-console-logs: `OpenRouterLlm`'s optional diagnostics logger.

With a logger (the evaluator's), each failure is logged with its exact reason: HTTP status and
OpenRouter's error message, timeout or connection error, refusal, invalid JSON or schema
mismatch with the validation errors and an excerpt of the answer; at DEBUG, the request's
prompts and the answer. Without one (the app), the adapter logs nothing at all. The key and the
Authorization header are never logged.
"""

import logging
from typing import Any

import httpx
import pytest

from language_lab.adapters.openrouter import EXCERPT_CHARS, OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError, ErrorCode
from tests.support.aio import settle
from tests.support.evals import NO_ENDPOINTS, REFUSAL
from tests.support.openrouter import (
    API_KEY,
    OpenRouterReplay,
    Reply,
    answer,
    completion,
    no_choices,
    not_json,
    refused,
    timed_out,
)

pytestmark = pytest.mark.p1

MODEL = "acme/alpha"
DIAGNOSTICS = "tests.openrouter.diagnostics"
TEXT = "Il pleut des cordes."


def unservable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(404, json={"error": {"code": 404, "message": NO_ENDPOINTS}})


def html_502(request: httpx.Request) -> httpx.Response:
    return httpx.Response(502, text="<html>Bad gateway</html>")


def translate(replies: list[Reply], *, diagnostics: logging.Logger | None) -> Any:
    replay = OpenRouterReplay(replies)
    llm = OpenRouterLlm(API_KEY, [MODEL], transport=replay.transport, diagnostics=diagnostics)

    async def go() -> Any:
        try:
            return await llm.translate(Language.FR, TEXT)
        finally:
            await llm.aclose()

    return settle(go())


@pytest.fixture
def diagnostics(caplog: pytest.LogCaptureFixture) -> logging.Logger:
    caplog.set_level(logging.INFO, logger=DIAGNOSTICS)
    return logging.getLogger(DIAGNOSTICS)


def ours(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == DIAGNOSTICS]


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in ours(caplog) if r.levelno == logging.WARNING]


def adapter_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Records from the adapter's module or from any LanguageLab logger: not httpx's, httpcore's
    or asyncio's own, which predate the diagnostics logger.
    """
    return [
        r
        for r in caplog.records
        if r.name.startswith("language_lab")
        or r.pathname.replace("\\", "/").endswith("adapters/openrouter/__init__.py")
    ]


FAILURES: dict[str, list[Reply]] = {
    "http-404": [unservable],
    "http-502-html": [html_502],
    "timeout": [timed_out],
    "connection": [refused],
    "not-json-body": [not_json],
    "invalid-twice": [completion("not json"), completion("{}")],
    "refusal-twice": [completion(None), completion(None)],
    "no-choices-twice": [no_choices, no_choices],
}


@pytest.mark.parametrize("replies", FAILURES.values(), ids=FAILURES.keys())
def test_without_diagnostics_nothing_is_logged(
    caplog: pytest.LogCaptureFixture, replies: list[Reply]
) -> None:
    """The app passes no logger: the adapter emits no record, even with everything at DEBUG."""
    caplog.set_level(logging.DEBUG)

    outcome = translate(replies, diagnostics=None)

    assert isinstance(outcome, AppError)
    assert adapter_records(caplog) == []


def test_without_diagnostics_a_success_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    outcome = translate([answer({"russian": "льёт как из ведра"})], diagnostics=None)

    assert outcome.russian == "льёт как из ведра"
    assert adapter_records(caplog) == []


def test_an_http_error_names_the_model_status_and_openrouters_message(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    """Matrix: HTTP error. Still `llm_failed`, asked once."""
    outcome = translate([unservable], diagnostics=diagnostics)

    assert isinstance(outcome, AppError) and outcome.code == ErrorCode.LLM_FAILED
    [line] = warnings(caplog)
    assert MODEL in line and "HTTP 404" in line and NO_ENDPOINTS in line


def test_an_error_body_that_is_not_json_is_quoted(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    translate([html_502], diagnostics=diagnostics)

    [line] = warnings(caplog)
    assert "HTTP 502" in line and "<html>Bad gateway</html>" in line


@pytest.mark.parametrize(
    ("reply", "expected"),
    [(timed_out, ["ReadTimeout", "60s"]), (refused, ["ConnectError", "Connection refused"])],
    ids=["timeout", "connection"],
)
def test_a_timeout_or_lost_connection_names_the_exception(
    caplog: pytest.LogCaptureFixture,
    diagnostics: logging.Logger,
    reply: Reply,
    expected: list[str],
) -> None:
    """Matrix: timeout / no connection."""
    outcome = translate([reply], diagnostics=diagnostics)

    assert isinstance(outcome, AppError) and outcome.code == ErrorCode.LLM_FAILED
    [line] = warnings(caplog)
    assert MODEL in line and all(part in line for part in expected)


def test_a_body_that_is_not_json_is_quoted(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    translate([not_json], diagnostics=diagnostics)

    [line] = warnings(caplog)
    assert "not JSON" in line and "Bad gateway" in line


def test_invalid_output_logs_each_attempt_with_the_validation_error_and_the_content(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    """Matrix: invalid output. The schema's field path and the answer, per attempt."""
    outcome = translate(
        [completion("not json"), answer({"russion": "дождь"})], diagnostics=diagnostics
    )

    assert isinstance(outcome, AppError) and outcome.code == ErrorCode.LLM_INVALID_OUTPUT
    first, second = warnings(caplog)
    assert "attempt 1 of 2" in first and "not JSON" in first and "content: not json" in first
    assert "attempt 2 of 2" in second and "schema mismatch" in second
    assert "russian: Field required" in second and '"russion": "дождь"' in second
    assert all(MODEL in line for line in (first, second))


def test_a_refusal_quotes_the_refusal(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    """Matrix: refusal."""
    outcome = translate([completion(None), completion(None)], diagnostics=diagnostics)

    assert isinstance(outcome, AppError) and outcome.code == ErrorCode.LLM_INVALID_OUTPUT
    lines = warnings(caplog)
    assert len(lines) == 2 and all(f"refused: {REFUSAL}" in line for line in lines)


def test_a_reply_without_choices_says_so(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    translate([no_choices, no_choices], diagnostics=diagnostics)

    assert all("no choices" in line for line in warnings(caplog))


def test_an_answer_is_cut_at_2000_characters(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    long = "x" * 5000

    translate([completion(long), completion(long)], diagnostics=diagnostics)

    for line in warnings(caplog):
        assert "x" * EXCERPT_CHARS in line and "x" * (EXCERPT_CHARS + 1) not in line
        assert "3000 more chars" in line


def test_at_info_no_content_is_logged(
    caplog: pytest.LogCaptureFixture, diagnostics: logging.Logger
) -> None:
    translate([answer({"russian": "льёт как из ведра"})], diagnostics=diagnostics)

    assert ours(caplog) == []


def test_at_debug_the_prompts_and_the_answer_are_logged_but_never_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Matrix: verbose. Request (prompts, schema name, model), answer, provider, usage."""
    caplog.set_level(logging.DEBUG)
    diagnostics = logging.getLogger(DIAGNOSTICS)

    invalid = completion("not json")

    translate([invalid, answer({"russian": "льёт как из ведра"})], diagnostics=diagnostics)

    debug = "\n".join(r.getMessage() for r in ours(caplog) if r.levelno == logging.DEBUG)
    assert TEXT in debug and "You translate" in debug  # user and system prompts
    assert "schema=translation" in debug and MODEL in debug
    assert "льёт как из ведра" in debug and "not json" in debug  # each answer
    assert f"provider={invalid['provider']}" in debug
    assert "model=openai/gpt-5.6-luna" in debug and '"total_tokens": 508' in debug
    assert API_KEY not in caplog.text and "Authorization" not in caplog.text
    assert "Bearer" not in caplog.text


@pytest.mark.parametrize("replies", FAILURES.values(), ids=FAILURES.keys())
def test_the_key_never_appears_in_any_record(
    caplog: pytest.LogCaptureFixture, replies: list[Reply]
) -> None:
    caplog.set_level(logging.DEBUG)

    translate(replies, diagnostics=logging.getLogger(DIAGNOSTICS))

    assert ours(caplog) != []
    assert API_KEY not in caplog.text and "Bearer" not in caplog.text
