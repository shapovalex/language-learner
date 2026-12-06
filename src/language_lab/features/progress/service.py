"""Progress: every Language's Items by stage and cards by Exercise, read through the AnkiStore.
Reads only, never gated (AD-19); nothing is stored by LanguageLab (AD-13).
"""

from language_lab.domain.progress import LanguageProgress
from language_lab.ports.anki_store import AnkiStore


class ProgressService:
    def __init__(self, anki: AnkiStore) -> None:
        self._anki = anki

    async def report(self) -> tuple[LanguageProgress, ...]:
        """Every Language's progress. Raises `AppError(ANKI_UNAVAILABLE | ANKI_BUSY)`."""
        return await self._anki.progress()
