"""The voices the Setup screen's voice dropdowns offer: what a provider (and, for OpenRouter, a
speech model) has for a language's locales, read live.

`VoiceCatalog` is the seam: the app takes one, tests pass a fake, so no test reaches a provider.
`SavedConfigVoiceCatalog` reads the credentials from the saved config on every call (the process
env still overrides the file), never from the browser, so a key saved a moment ago works before
a restart. Each call builds a short-lived adapter and closes it.

Every failure is `AppError(TTS_FAILED)`. When the config lacks what the provider needs, its
`details` are `{"reason": "not_configured", "keys": [...]}` naming the keys to set and save;
when the saved config can't be read, `{"reason": "config_unreadable"}`. No detail carries a value.
"""

from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from language_lab.adapters.azure import AzureSpeech
from language_lab.adapters.openrouter.speech import OpenRouterSpeech
from language_lab.domain.audio import Voice
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.settings import (
    ConfigError,
    TtsProvider,
    active_config_path,
    azure_speech_configured,
    load_settings,
)

# A module-level name: inside the classes below, `list` is the method
type Voices = list[Voice]


class VoiceCatalog(Protocol):
    async def list(self, provider: TtsProvider, model: str, locales: tuple[str, ...]) -> Voices:
        """`provider`'s voices for `locales`, grouped in their order; `model` is the OpenRouter
        speech model (ignored for Azure). Raises `AppError(TTS_FAILED)`.
        """
        ...


def not_configured(*keys: str) -> AppError:
    return AppError(ErrorCode.TTS_FAILED, {"reason": "not_configured", "keys": list(keys)})


class SavedConfigVoiceCatalog:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path  # None: the current mode's `.env`, resolved on each call

    async def list(self, provider: TtsProvider, model: str, locales: tuple[str, ...]) -> Voices:
        try:
            settings = load_settings(self._path or active_config_path())
        except ConfigError, ValidationError:
            raise AppError(ErrorCode.TTS_FAILED, {"reason": "config_unreadable"}) from None
        if provider == "azure":
            key = settings.azure_speech_key.get_secret_value()
            region = settings.azure_speech_region
            if not azure_speech_configured(key, region):
                raise not_configured("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION")
            adapter: AzureSpeech | OpenRouterSpeech = AzureSpeech(key, region)
        else:
            key = settings.openrouter_api_key.get_secret_value()
            if not key:
                raise not_configured("OPENROUTER_API_KEY")
            adapter = OpenRouterSpeech(key, model)
        try:
            return await adapter.voices(locales)
        finally:
            await adapter.aclose()
