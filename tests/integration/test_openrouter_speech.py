"""OpenRouter text-to-speech adapter (optional Azure, 2026-12-05) over a replayed HTTP transport.

`OpenRouterSpeech(api_key, model, transport=)`: `voices(locales)` from the speech models list
(read once per process), `synthesize(locale, voice, target)` through `POST /audio/speech` with
`response_format: "mp3"`, checked with `validate_mp3`. Every failure is `TTS_FAILED`, logged
with the model ID and never the text or key.
"""

import json
from pathlib import Path

import httpx
import pytest

from language_lab.adapters.openrouter.speech import (
    SPEECH_MODELS_URL,
    SPEECH_URL,
    OpenRouterSpeech,
)
from language_lab.domain.audio import Voice
from language_lab.domain.errors import AppError, ErrorCode
from tests.support.aio import settle
from tests.support.audio import MP3
from tests.support.fixtures.logs import LogCapture

MODELS = (
    Path(__file__).resolve().parents[1] / "fixtures" / "openrouter-speech" / "models.json"
).read_bytes()
KEY = "sk-or-v1-test-key-never-logged"
MAI = "microsoft/mai-voice-2.1"
HARPER = "en-US-Harper:MAI-Voice-2.1"


class Replay:
    """Answers the models list from the fixture and synthesis with `speech`; records requests."""

    def __init__(self, speech: httpx.Response | None = None, models: bytes = MODELS) -> None:
        self.sent: list[httpx.Request] = []
        self.speech = speech or httpx.Response(200, content=MP3)
        self.models = models

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        if request.method == "GET" and str(request.url) == SPEECH_MODELS_URL:
            return httpx.Response(200, content=self.models)
        if request.method == "POST" and str(request.url) == SPEECH_URL:
            return self.speech
        return httpx.Response(404)

    def adapter(self, model: str = MAI, key: str = KEY) -> OpenRouterSpeech:
        return OpenRouterSpeech(key, model, transport=httpx.MockTransport(self.handle))


async def _voices(speech: OpenRouterSpeech, *locale_lists: tuple[str, ...]) -> list[list[Voice]]:
    try:
        return [await speech.voices(locales) for locales in locale_lists]
    finally:
        await speech.aclose()


async def _synthesize(speech: OpenRouterSpeech, voice: str, target: str) -> bytes:
    try:
        return await speech.synthesize("en-US", voice, target)
    finally:
        await speech.aclose()


def _is_tts_failed(outcome: object) -> bool:
    return isinstance(outcome, AppError) and outcome.code is ErrorCode.TTS_FAILED


@pytest.mark.p0
def test_synthesis_posts_the_voice_and_text_and_returns_the_mp3() -> None:
    replay = Replay()

    outcome = settle(_synthesize(replay.adapter(), HARPER, 'Say "hi" & <wait>'))

    assert outcome == MP3
    (sent,) = replay.sent
    assert (sent.method, str(sent.url)) == ("POST", SPEECH_URL)
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(sent.content) == {
        "model": MAI,
        "input": 'Say "hi" & <wait>',
        "voice": HARPER,
        "response_format": "mp3",
    }


@pytest.mark.p0
def test_locale_tagged_voices_are_offered_for_their_own_locale_only() -> None:
    replay = Replay()

    english, french = settle(_voices(replay.adapter(), ("en-US",), ("fr-CA", "fr-FR")))

    assert [(v.name, v.locale, v.display_name) for v in english] == [
        (f"en-US-{name}:MAI-Voice-2.1", "en-US", name)
        for name in ("Ethan", "Grant", "Harper", "Iris", "Jasper", "Olivia", "Sage")
    ]
    # MAI has no fr-CA voice: French lists France only
    assert [(v.name, v.locale) for v in french] == [
        (f"fr-FR-{name}:MAI-Voice-2.1", "fr-FR") for name in ("Grant", "Harper", "Marc", "Soleil")
    ]


@pytest.mark.p1
def test_the_models_list_is_read_once_per_adapter() -> None:
    replay = Replay()

    settle(_voices(replay.adapter(), ("en-US",), ("fr-CA", "fr-FR"), ("en-US",)))

    assert [request.method for request in replay.sent] == ["GET"]


@pytest.mark.p0
def test_a_model_without_locale_tagged_voices_offers_every_voice_for_every_locale() -> None:
    replay = Replay()

    [french] = settle(_voices(replay.adapter("elevenlabs/eleven-v3"), ("fr-CA", "fr-FR")))

    names = [v.name for v in french if v.locale == "fr-CA"]
    assert names[:3] == ["george", "sarah", "adam"]
    assert [v.name for v in french if v.locale == "fr-FR"] == names
    assert [v.locale for v in french] == ["fr-CA"] * len(names) + ["fr-FR"] * len(names)
    assert all(v.display_name == v.name for v in french)


@pytest.mark.p2
def test_a_model_with_no_voice_list_offers_no_voices() -> None:
    [english] = settle(_voices(Replay().adapter("fish-audio/s1"), ("en-US",)))

    assert english == []


@pytest.mark.p0
def test_a_model_missing_from_the_list_is_tts_failed_naming_the_model(
    log_capture: LogCapture,
) -> None:
    outcome = settle(_voices(Replay().adapter("acme/no-such-tts"), ("en-US",)))

    assert _is_tts_failed(outcome)
    assert "acme/no-such-tts" in log_capture.all_text
    assert KEY not in log_capture.all_text


@pytest.mark.p0
@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, content=b"RIFF....WAVEfmt not an mp3"),
        httpx.Response(400, json={"error": {"message": "response_format mp3 unsupported"}}),
        httpx.Response(500, content=b"upstream down"),
    ],
    ids=["not-mp3", "model-rejects-mp3", "server-error"],
)
def test_a_bad_reply_is_tts_failed_with_the_model_in_the_log(
    reply: httpx.Response, log_capture: LogCapture
) -> None:
    target = "private target text"

    outcome = settle(_synthesize(Replay(reply).adapter(), HARPER, target))

    assert _is_tts_failed(outcome)
    assert MAI in log_capture.all_text
    assert target not in log_capture.all_text
    assert KEY not in log_capture.all_text


@pytest.mark.p0
def test_no_key_is_tts_failed_without_a_request() -> None:
    replay = Replay()

    voices = settle(_voices(replay.adapter(key=""), ("en-US",)))
    speech = settle(_synthesize(replay.adapter(key=""), HARPER, "hello"))

    assert _is_tts_failed(voices)
    assert _is_tts_failed(speech)
    assert replay.sent == []


@pytest.mark.p1
def test_a_connection_failure_is_tts_failed() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    speech = OpenRouterSpeech(KEY, MAI, transport=httpx.MockTransport(refuse))

    assert _is_tts_failed(settle(_synthesize(speech, HARPER, "hello")))
