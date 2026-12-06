"""OpenRouter text-to-speech behind the Tts port: one configured model, the OpenRouter key.

Voices come from the speech models list (`GET /audio/speech/models`): the configured model's
`output_modalities[type=speech].supported_parameters.voice.values`, read once per process.
A voice tagged with its locale (`fr-FR-Marc:MAI-Voice-2.1`: the locale is what comes before
the name's second `-`) is offered for that locale only; when the model tags none of its voices,
every voice is offered for every locale asked for.

Synthesis is one `POST /audio/speech` with `response_format: "mp3"`, read up to
MAX_AUDIO_BYTES and checked with `validate_mp3`, so the bytes stored in Anki stay MP3. Any
failure (no key, no connection, an error status, a model missing from the list, a reply that
isn't an MP3) is `TTS_FAILED`; the log names the model and the reason, never the text or key.
"""

import asyncio
import json
import logging
import re

import httpx

from language_lab.domain.audio import MAX_AUDIO_BYTES, Voice, validate_mp3
from language_lab.domain.errors import AppError, ErrorCode

API_BASE = "https://openrouter.ai/api/v1"
SPEECH_URL = f"{API_BASE}/audio/speech"
SPEECH_MODELS_URL = f"{API_BASE}/audio/speech/models"
TIMEOUT_S = 30.0

_LOCALE_TAG = re.compile(r"^([a-z]{2,3}-[A-Z]{2})-([^:]+)")

_log = logging.getLogger("language_lab.tts")


def _voice_values(models: object, model: str) -> list[str]:
    """The `model`'s voice names from the models list. Raises ValueError when it isn't there."""
    if not isinstance(models, dict) or not isinstance(models.get("data"), list):
        raise ValueError("models list without data")
    entry = next(
        (row for row in models["data"] if isinstance(row, dict) and row.get("id") == model), None
    )
    if entry is None:
        raise ValueError("model not in the speech models list")
    for modality in entry.get("output_modalities") or []:
        if isinstance(modality, dict) and modality.get("type") == "speech":
            voice = (modality.get("supported_parameters") or {}).get("voice") or {}
            values = voice.get("values") if isinstance(voice, dict) else None
            if isinstance(values, list):
                return [value for value in values if isinstance(value, str) and value]
    return []


def voices_for(values: list[str], locales: tuple[str, ...]) -> list[Voice]:
    """The Voices of `locales`, grouped in their order, provider order kept within each."""
    tagged = {value: _LOCALE_TAG.match(value) for value in values}
    if not any(tagged.values()):
        return [Voice(value, locale, value) for locale in locales for value in values]
    found = [
        Voice(value, match.group(1), match.group(2))
        for value, match in tagged.items()
        if match and match.group(1) in locales
    ]
    return sorted(found, key=lambda voice: locales.index(voice.locale))


class OpenRouterSpeech:
    def __init__(
        self, api_key: str, model: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._configured = bool(api_key and model)
        self._model = model
        self._values: list[str] | None = None  # the model's voices, once read
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "LanguageLab"},
            timeout=httpx.Timeout(TIMEOUT_S, connect=5),
            transport=transport,
        )

    def _fail(self, reason: str) -> AppError:
        _log.warning("tts failed: model=%s reason=%s", self._model, reason)
        return AppError(ErrorCode.TTS_FAILED)

    async def _request(self, method: str, url: str, **kwargs) -> bytes:
        if not self._configured:
            raise self._fail("not configured")
        try:
            async with (
                asyncio.timeout(TIMEOUT_S),
                self._client.stream(method, url, **kwargs) as response,
            ):
                if response.status_code >= 400:
                    raise self._fail(f"status {response.status_code}")
                result = bytearray()
                async for chunk in response.aiter_bytes():
                    result.extend(chunk)
                    if len(result) > MAX_AUDIO_BYTES * 4:  # the models list is larger than audio
                        raise self._fail("reply too large")
                return bytes(result)
        except httpx.HTTPError as exc:
            raise self._fail(type(exc).__name__) from None
        except TimeoutError:
            raise self._fail("timeout") from None

    async def _voice_values(self) -> list[str]:
        if self._values is None:
            reply = await self._request("GET", SPEECH_MODELS_URL)
            try:
                self._values = _voice_values(json.loads(reply), self._model)
            except json.JSONDecodeError:
                raise self._fail("models list is not JSON") from None
            except ValueError as exc:  # the messages are ours, never upstream text
                raise self._fail(str(exc)) from None
            except TypeError, AttributeError:
                raise self._fail("unexpected models list") from None
        return self._values

    async def voices(self, locales: tuple[str, ...]) -> list[Voice]:
        return voices_for(await self._voice_values(), locales)

    async def synthesize(self, locale: str, voice: str, target: str) -> bytes:
        data = await self._request(
            "POST",
            SPEECH_URL,
            json={"model": self._model, "input": target, "voice": voice, "response_format": "mp3"},
        )
        if len(data) > MAX_AUDIO_BYTES:
            raise self._fail("audio too large")
        try:
            validate_mp3(data)
        except AppError:
            raise self._fail("reply is not an MP3") from None
        return data

    async def aclose(self) -> None:
        await self._client.aclose()
