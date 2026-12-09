"""The shared vocabulary of Items (Consistency Conventions): Language, Category, Exercise, and the
form of an ItemId or CaptureId (AD-8).
"""

from enum import StrEnum

# A UUIDv4 in lowercase canonical form: every ItemId and CaptureId (AD-8)
UUID4 = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


class Language(StrEnum):
    EN = "en"
    FR = "fr"


class Category(StrEnum):
    VOCABULARY = "vocabulary"
    SENTENCE = "sentence"


class Exercise(StrEnum):
    UNDERSTAND = "understand"
    PRODUCE = "produce"
    WRITE = "write"
    PRONOUNCE = "pronounce"
    EXAMPLE = "example"  # Vocabulary only: produce the example sentence from its Russian


# The Voice locales of each Language, in list order: one French list holds Canada then France
LOCALES: dict[Language, tuple[str, ...]] = {
    Language.EN: ("en-US",),
    Language.FR: ("fr-CA", "fr-FR"),
}

# The learner's native language (NATIVE_LANGUAGE): what meanings, examples' translations and
# explanations are written in. Code -> English name, in the Setup list's order. Never English or
# French, the Languages learned. Anki keeps its `Russian*` field names whatever is chosen.
NATIVE_LANGUAGES: dict[str, str] = {
    "ru": "Russian",
    "uk": "Ukrainian",
    "es": "Spanish",
    "pt": "Portuguese",
    "it": "Italian",
    "de": "German",
    "pl": "Polish",
    "nl": "Dutch",
    "cs": "Czech",
    "tr": "Turkish",
    "ar": "Arabic",
    "hi": "Hindi",
    "bn": "Bengali",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "th": "Thai",
    "zh": "Chinese (Simplified)",
    "ja": "Japanese",
    "ko": "Korean",
    "sw": "Swahili",
}
DEFAULT_NATIVE_LANGUAGE = "ru"


class CardFront(StrEnum):
    """What a language's Vocabulary Produce and Write fronts prompt with (CARD_FRONT_EN/FR)."""

    TRANSLATION = "translation"  # the meaning in the learner's language, the Hint under it
    EXPLANATION = "explanation"  # the Hint alone, in the card's language (the meaning if blank)


DEFAULT_CARD_FRONT = CardFront.TRANSLATION
