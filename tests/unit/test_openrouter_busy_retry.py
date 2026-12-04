"""Plan evaluator-busy-retry: `OpenRouterLlm` waits out OpenRouter's "try later" refusals.

With `busy_retries` > 0 (the evaluator), HTTP 429 and HTTP 402 `in_flight_budget_exhausted` are
waited out (Retry-After, else 5 s doubling up to 120 s, never over 300 s, plus up to 10 %
jitter) and re-sent; one still refused, or any other 402, is `LlmUnavailable`, an
`AppError(LLM_FAILED)`. Nothing else is retried this way. The app passes no `busy_retries` and
sends each request once. The sleep is injected: these tests never wait.
"""

import logging
from typing import Any

import pytest

from language_lab.adapters.openrouter import LlmUnavailable, OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError, ErrorCode
from tests.support.aio import settle
from tests.support.evals import busy, in_flight
from tests.support.openrouter import API_KEY, OpenRouterReplay, Reply, answer, status, timed_out

pytestmark = pytest.mark.p1

MODEL = "acme/alpha"
DIAGNOSTICS = "tests.openrouter.busy"
OK = answer({"russian": "перевод"})


class Waits:
    """A sleep that records the waits instead of sleeping."""

    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def translate(replies: list[Reply], **kwargs: Any) -> tuple[Any, OpenRouterReplay]:
    """The translation, or the exception raised, and the replay with what was sent."""
    replay = OpenRouterReplay(replies)
    llm = OpenRouterLlm(API_KEY, [MODEL], transport=replay.transport, **kwargs)

    async def go() -> Any:
        try:
            return await llm.translate(Language.FR, "Il pleut.")
        except AppError as exc:
            return exc
        finally:
            await llm.aclose()

    return settle(go()), replay


def near(wait: float, base: float) -> bool:
    """`wait` is `base` plus 0–10 % jitter."""
    return base <= wait <= base * 1.1 + 1e-9


@pytest.fixture
def diagnostics(caplog: pytest.LogCaptureFixture) -> logging.Logger:
    caplog.set_level(logging.INFO, logger=DIAGNOSTICS)
    return logging.getLogger(DIAGNOSTICS)


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == DIAGNOSTICS and r.levelno == logging.WARNING
    ]


def test_in_flight_budget_then_ok_waits_retry_after_and_answers(
    diagnostics: logging.Logger, caplog: pytest.LogCaptureFixture
) -> None:
    """Matrix: busy then OK."""
    waits = Waits()

    result, replay = translate(
        [in_flight(retry_after="120"), OK], busy_retries=5, sleep=waits, diagnostics=diagnostics
    )

    assert result.russian == "перевод"
    assert len(replay.sent) == 2
    [wait] = waits.seconds
    assert near(wait, 120)
    [line] = warnings(caplog)
    assert "HTTP 402 in_flight_budget_exhausted" in line and "retry 1/5 in " in line


def test_retry_after_in_the_error_metadata_is_used_without_the_header() -> None:
    waits = Waits()

    result, _ = translate([busy(429, retry_after_in_body="30"), OK], busy_retries=5, sleep=waits)

    assert result.russian == "перевод"
    [wait] = waits.seconds
    assert near(wait, 30)


def test_429_without_retry_after_backs_off_5_then_10_seconds() -> None:
    """Matrix: 429 no header."""
    waits = Waits()

    result, replay = translate([busy(), busy(), OK], busy_retries=5, sleep=waits)

    assert result.russian == "перевод"
    assert len(replay.sent) == 3
    assert len(waits.seconds) == 2
    assert near(waits.seconds[0], 5) and near(waits.seconds[1], 10)


def test_backoff_is_capped_at_120_seconds() -> None:
    waits = Waits()

    translate([busy()] * 7 + [OK], busy_retries=7, sleep=waits)

    for wait, base in zip(waits.seconds, [5, 10, 20, 40, 80, 120, 120], strict=True):
        assert near(wait, base)


def test_a_huge_retry_after_waits_300_seconds() -> None:
    """Matrix: huge Retry-After."""
    waits = Waits()

    translate([busy(retry_after="3600"), OK], busy_retries=5, sleep=waits)

    [wait] = waits.seconds
    assert near(wait, 300)


def test_retries_exhausted_is_llm_unavailable_after_n_plus_1_requests(
    diagnostics: logging.Logger, caplog: pytest.LogCaptureFixture
) -> None:
    """Matrix: retries exhausted."""
    waits = Waits()

    result, replay = translate([busy()] * 3, busy_retries=2, sleep=waits, diagnostics=diagnostics)

    assert isinstance(result, LlmUnavailable) and result.code == ErrorCode.LLM_FAILED
    assert len(replay.sent) == 3 and len(waits.seconds) == 2
    lines = warnings(caplog)
    assert ["retry 1/2 in " in lines[0], "retry 2/2 in " in lines[1]] == [True, True]
    assert len(lines) == 3 and "HTTP 429" in lines[2]
    assert "still refused after 2 retries" in lines[2]


@pytest.mark.parametrize("retries", [0, 5])
def test_any_other_402_is_llm_unavailable_at_once(retries: int) -> None:
    """Matrix: other 402. Out of credits: waiting can't help."""
    waits = Waits()

    result, replay = translate(
        [busy(402, reason="insufficient_credits")], busy_retries=retries, sleep=waits
    )

    assert isinstance(result, LlmUnavailable)
    assert len(replay.sent) == 1 and waits.seconds == []


@pytest.mark.parametrize(
    "reply", [status(500), status(404), timed_out], ids=["500", "404", "timeout"]
)
def test_other_failures_are_not_retried_and_stay_llm_failed(reply: Reply) -> None:
    """Matrix: not busy."""
    waits = Waits()

    result, replay = translate([reply], busy_retries=5, sleep=waits)

    assert type(result) is AppError and result.code == ErrorCode.LLM_FAILED
    assert len(replay.sent) == 1 and waits.seconds == []


def test_busy_retries_0_sends_once_and_is_llm_unavailable() -> None:
    """Matrix: no retry."""
    waits = Waits()

    result, replay = translate([busy()], busy_retries=0, sleep=waits)

    assert isinstance(result, LlmUnavailable)
    assert len(replay.sent) == 1 and waits.seconds == []


def test_the_app_sends_a_429_once_and_gets_llm_failed(caplog: pytest.LogCaptureFixture) -> None:
    """Matrix: main app. No busy_retries, no diagnostics: one request, `llm_failed`, no log."""
    caplog.set_level(logging.DEBUG)

    result, replay = translate([busy(retry_after="1")])

    assert isinstance(result, AppError) and result.code == ErrorCode.LLM_FAILED
    assert len(replay.sent) == 1
    assert not [r for r in caplog.records if r.name.startswith("language_lab")]


def test_busy_then_a_different_failure_is_not_retried_further() -> None:
    waits = Waits()

    result, replay = translate([busy(), status(500)], busy_retries=5, sleep=waits)

    assert type(result) is AppError and result.code == ErrorCode.LLM_FAILED
    assert len(replay.sent) == 2 and len(waits.seconds) == 1
