"""Speech boundaries: text-to-speech (`Tts`) and pronunciation assessment (`Assessor`) are
separate providers. No preview sessions or persistence.
"""

from typing import Protocol

from language_lab.domain.audio import Voice
from language_lab.domain.pronunciation import Assessment


class Tts(Protocol):
    async def voices(self, locales: tuple[str, ...]) -> list[Voice]:
        """The Voices of these exact locales, grouped in the given locale order."""
        ...

    async def synthesize(self, locale: str, voice: str, target: str) -> bytes:
        """MP3 bytes of `target` in `voice`; failures raise TTS_FAILED."""
        ...


class Assessor(Protocol):
    async def assess(self, locale: str, target: str, wav: bytes) -> Assessment | None:
        """None means every reference word was omitted; failures raise ASSESSMENT_FAILED."""
        ...
