"""Speech requests do not enter the Anki lock or retain preview state."""

from collections.abc import Mapping

from language_lab.domain.audio import Voice
from language_lab.domain.catalog import LOCALES, Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.ports.speech import Tts


class AudioService:
    def __init__(self, tts: Tts, default_voices: Mapping[Language, str] | None = None):
        """`default_voices`: each Language's configured voice (TTS_EN_VOICE, TTS_FR_VOICE),
        which the voice picker shows when the device has no choice of its own.
        """
        self._tts = tts
        self._defaults = dict(default_voices or {})

    def reconfigure(self, tts: Tts, default_voices: Mapping[Language, str] | None = None) -> None:
        """Use `tts` and `default_voices` from now on (a Setup save)."""
        self._tts = tts
        self._defaults = dict(default_voices or {})

    def default_voice(self, language: Language) -> str | None:
        return self._defaults.get(language) or None

    async def voices(self, language: Language) -> list[Voice]:
        """All of the Language's Voices, in its locale order, from one catalog read."""
        return await self._tts.voices(LOCALES[language])

    async def preview(self, language: Language, voice: str, target: str) -> bytes:
        """Synthesize in the chosen Voice's own locale, once it is in the Language's catalog."""
        if not target.strip():
            raise AppError(ErrorCode.VALIDATION_FAILED)
        tts = self._tts  # one adapter for the catalog read and the synthesis
        voices = await tts.voices(LOCALES[language])
        chosen = next((entry for entry in voices if entry.name == voice), None)
        if chosen is None:
            raise AppError(ErrorCode.VALIDATION_FAILED)
        return await tts.synthesize(chosen.locale, voice, target)
