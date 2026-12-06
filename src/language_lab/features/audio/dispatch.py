"""A Tts that sends each language to its configured provider (TTS_EN_PROVIDER,
TTS_FR_PROVIDER). A locale's language comes from `catalog.LOCALES`; a locale no language
holds is `TTS_FAILED`. Each provider's adapter is built once by the caller and shared.
"""

from collections.abc import Mapping

from language_lab.domain.audio import Voice
from language_lab.domain.catalog import LOCALES, Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.ports.speech import Tts

_LANGUAGE_OF = {locale: language for language, locales in LOCALES.items() for locale in locales}


class LanguageTts:
    def __init__(self, providers: Mapping[Language, Tts]) -> None:
        self._providers = dict(providers)

    def _provider(self, locale: str) -> Tts:
        language = _LANGUAGE_OF.get(locale)
        provider = self._providers.get(language) if language is not None else None
        if provider is None:
            raise AppError(ErrorCode.TTS_FAILED)
        return provider

    async def voices(self, locales: tuple[str, ...]) -> list[Voice]:
        """Each run of locales sharing a provider is asked at once, in the given order."""
        found: list[Voice] = []
        start = 0
        while start < len(locales):
            provider = self._provider(locales[start])
            end = start + 1
            while end < len(locales) and self._provider(locales[end]) is provider:
                end += 1
            found.extend(await provider.voices(locales[start:end]))
            start = end
        return found

    async def synthesize(self, locale: str, voice: str, target: str) -> bytes:
        return await self._provider(locale).synthesize(locale, voice, target)
