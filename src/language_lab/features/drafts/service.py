"""Drafts: the blank Draft, which only issues the ItemId the Draft carries until Save (AD-8), and
the generated one, which also asks the Llm port for the Category's fields (AD-11). Regeneration,
for an Item's Preview (FR-24), is the same generation without an ItemId: the Item keeps its own.

None touches Anki (FR-18). The Generation context is passed to the model and dropped: it is
never kept, returned or logged (FR-16, AD-15).
"""

import uuid

from language_lab.domain.catalog import Category, Language
from language_lab.domain.items import Item, SentenceContent, VocabularyContent
from language_lab.ports.llm import Llm


class DraftService:
    def __init__(self, llm: Llm) -> None:
        self._llm = llm

    def reconfigure(self, llm: Llm) -> None:
        """Use `llm` from now on (a Setup save); a request already running keeps the old one."""
        self._llm = llm

    def blank(self) -> str:
        """A fresh ItemId, a UUIDv4 in lowercase canonical form. Touches no Anki."""
        return str(uuid.uuid4())

    async def generate(
        self, language: Language, category: Category, target: str, generation_context: str
    ) -> Item:
        """The Draft: a fresh ItemId and the model's fields, with `target` as given.

        Raises `AppError(LLM_FAILED | LLM_INVALID_OUTPUT)` from the model.
        """
        fields = await self._llm.generate(language, category, target, generation_context)
        return Item(self.blank(), fields.to_content(target))

    async def regenerate(
        self, language: Language, category: Category, target: str, generation_context: str = ""
    ) -> VocabularyContent | SentenceContent:
        """The Category's full generated model as ItemContent, `target` as given, no ItemId.

        Raises `AppError(LLM_FAILED | LLM_INVALID_OUTPUT)` from the model.
        """
        fields = await self._llm.generate(language, category, target, generation_context)
        return fields.to_content(target)
