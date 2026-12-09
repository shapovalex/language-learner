"""The managed manifest (AD-3, A3): the one source of Anki names and structure.

`build_manifest(prefix)` declares, from the Prefix alone, the six note types with their fields,
card templates and CSS (read from `templates/` as package data), the 31-deck tree, where each
card ord goes, the `<Prefix>` preset with its three bury flags, and the current SchemaVersion.
Setup diffs Anki against it; every feature reads Anki names from it.

`card_fronts` (the CARD_FRONT_EN/FR settings) picks, per Language, the front of the Vocabulary
Produce and Write templates (ords 1 and 2): `translation` (the default, and when omitted) prompts
with the Russian meaning and the Hint under it; `explanation` prompts with the Hint alone (the
Russian meaning when the Hint is empty), from the `-explanation` template files. Only template
text changes: names, fields, backs and SchemaVersion are the same either way, so a change reaches
Anki as a Setup template repair.

The sixth note type, `<Prefix> French Reading Rule` (one card, Read), holds the seeded French
reading rules (`domain/reading_rules.py`, `Manifest.reading_rules`) in
`<Prefix>::Study::French::Reading Rules`. It has a Language and no Category, so it is neither an
Item nor the Capture note type; Setup creates its notes and no feature writes them.

SchemaVersion 2 gave the two Vocabulary note types an `ExampleAudio` field (appended, as
`modelFieldAdd` appends) and a fifth card template, Example (ord 4), whose cards go in
`<Prefix>::Study::<Language>::Vocabulary::Example`. Its front renders only when `ExampleAudio`
and `ExampleRussian` both hold something, so Anki makes the card only once the note has example
audio. Sentence note types keep their four templates.

The Study lock: a newly created Item's note carries the tag `Manifest.lock_tag`
(`<Prefix>::Locked`) and its `LOCKED_ORDS` cards (Produce, Write, Example) start suspended, until
its Understand card (ord 0) has been answered once. Pronounce (ord 3) is never locked.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from types import MappingProxyType

from language_lab.domain.catalog import DEFAULT_CARD_FRONT, CardFront, Category, Exercise, Language
from language_lab.domain.reading_rules import ReadingRule, reading_rules
from language_lab.settings import PREFIX_PATTERN

SCHEMA_VERSION = 2

EXERCISE_BY_ORD: Mapping[int, Exercise] = MappingProxyType(
    {
        0: Exercise.UNDERSTAND,
        1: Exercise.PRODUCE,
        2: Exercise.WRITE,
        3: Exercise.PRONOUNCE,
        4: Exercise.EXAMPLE,
    }
)
STUDY_ORDS = (0, 1, 2)  # every Item's Study cards
PRONOUNCE_ORD = 3  # goes to the Pronunciation branch
EXAMPLE_ORD = 4  # Vocabulary only; a Study card made once the note has example audio
_ORDS: Mapping[Category, tuple[int, ...]] = {
    Category.VOCABULARY: (*STUDY_ORDS, PRONOUNCE_ORD, EXAMPLE_ORD),
    Category.SENTENCE: (*STUDY_ORDS, PRONOUNCE_ORD),
}
EXAMPLE_AUDIO_FIELD = "ExampleAudio"
UNDERSTAND_ORD = 0
# Suspended on a new Item until its Understand card is answered once (the lock tag says so)
LOCKED_ORDS = (1, 2, EXAMPLE_ORD)

_LANGUAGE_NAMES: Mapping[Language, str] = {Language.EN: "English", Language.FR: "French"}
# (note type word, deck word): the note type is singular, the deck plural (A3)
_CATEGORY_NAMES: Mapping[Category, tuple[str, str]] = {
    Category.VOCABULARY: ("Vocabulary", "Vocabulary"),
    Category.SENTENCE: ("Sentence", "Sentences"),
}

# Target/Text first: Anki sorts and checks duplicates by the first field (decided 2026-10-21).
# Hidden means no card template renders the field.
_HIDDEN = frozenset({"ItemId", "CaptureId", "RuleId", "SchemaVersion"})
_FIELDS: Mapping[Category | None, tuple[str, ...]] = {
    Category.VOCABULARY: (
        "Target",
        "Russian",
        "RussianAlternatives",
        "Hint",
        "PartOfSpeech",
        "Grammar",
        "Example",
        "ExampleRussian",
        "Mnemonic",
        "Audio",
        "ItemId",
        "SchemaVersion",
        "ExampleAudio",  # SchemaVersion 2: `modelFieldAdd` appends it
    ),
    Category.SENTENCE: (
        "Target",
        "Russian",
        "RussianAlternatives",
        "Hint",
        "Note",
        "Audio",
        "ItemId",
        "SchemaVersion",
    ),
    None: ("Text", "CreatedAt", "CaptureId", "SchemaVersion"),  # Capture
}
READING_RULE_FIELDS = (
    "Combination",
    "Transcription",
    "Note",
    "Example1",
    "Example1Audio",
    "Example2",
    "Example2Audio",
    "Example3",
    "Example3Audio",
    "RuleId",
    "SchemaVersion",
)
READING_RULES_DECK = "Study::French::Reading Rules"  # under the Prefix

BURY_FLAGS: Mapping[str, bool] = MappingProxyType(
    {"new.bury": False, "rev.bury": False, "buryInterdayLearning": False}
)

_TEMPLATES = files("language_lab.adapters.anki") / "templates"


def _template_text(name: str) -> str:
    return (_TEMPLATES / name).read_text(encoding="utf-8")


@dataclass(frozen=True)
class Field:
    name: str
    hidden: bool = False


@dataclass(frozen=True)
class CardTemplate:
    name: str
    ord: int
    front: str
    back: str


@dataclass(frozen=True)
class NoteType:
    name: str
    fields: tuple[Field, ...]
    templates: tuple[CardTemplate, ...]
    css: str
    language: Language | None = None  # None for Capture
    category: Category | None = None  # None for Capture and the reading rules
    deck: str | None = None  # the one deck of every card, when the note type has one


@dataclass(frozen=True)
class Preset:
    """The `<Prefix>` deck options preset: it owns only the sibling-burying flags (FR-8)."""

    name: str
    bury_flags: Mapping[str, bool]
    decks: tuple[str, ...]


@dataclass(frozen=True)
class Manifest:
    prefix: str
    schema_version: int
    note_types: tuple[NoteType, ...]
    decks: tuple[str, ...]  # parents before children
    preset: Preset
    reading_rule_note_type: str  # `<Prefix> French Reading Rule`
    reading_rules: tuple[ReadingRule, ...]  # the notes Setup seeds, in deck order

    @property
    def lock_tag(self) -> str:
        """The note tag of an Item whose Study cards are locked: `<Prefix>::Locked`."""
        return f"{self.prefix}::Locked"

    def item_note_type(self, language: Language, category: Category) -> str:
        """The name of the Item note type of `language` and `category`."""
        return next(
            nt.name for nt in self.note_types if nt.language is language and nt.category is category
        )

    def card_deck(self, note_type_name: str, ord: int) -> str:
        """The deck a card of this note type and ord belongs in (FR-20)."""
        note_type = next((nt for nt in self.note_types if nt.name == note_type_name), None)
        if note_type is None:
            raise KeyError(note_type_name)
        if ord not in {t.ord for t in note_type.templates}:
            raise ValueError(f"{note_type_name} has no card ord {ord}")
        if note_type.deck is not None:
            return note_type.deck
        if note_type.language is None or note_type.category is None:
            return f"{self.prefix}::Captures"
        branch = _branch(note_type.language, note_type.category)
        if ord in STUDY_ORDS or ord == EXAMPLE_ORD:
            return f"{self.prefix}::Study::{branch}::{EXERCISE_BY_ORD[ord].title()}"
        return f"{self.prefix}::Pronunciation::{branch}"


def _branch(language: Language, category: Category) -> str:
    return f"{_LANGUAGE_NAMES[language]}::{_CATEGORY_NAMES[category][1]}"


def _fields(category: Category | None) -> tuple[Field, ...]:
    return tuple(Field(name, name in _HIDDEN) for name in _FIELDS[category])


# The Vocabulary ords whose front follows the language's CardFront: Produce and Write
_CARD_FRONT_ORDS = (1, 2)


def _front_name(category: Category, exercise: Exercise, ord: int, card_front: CardFront) -> str:
    explained = (
        category is Category.VOCABULARY
        and ord in _CARD_FRONT_ORDS
        and card_front is CardFront.EXPLANATION
    )
    return f"{category}-{exercise}-front{'-explanation' if explained else ''}.html"


def _item_templates(category: Category, card_front: CardFront) -> tuple[CardTemplate, ...]:
    return tuple(
        CardTemplate(
            name=exercise.title(),
            ord=ord,
            front=_template_text(_front_name(category, exercise, ord, card_front)),
            back=_template_text(f"{category}-{exercise}-back.html"),
        )
        for ord, exercise in EXERCISE_BY_ORD.items()
        if ord in _ORDS[category]
    )


def _decks(prefix: str) -> tuple[str, ...]:
    study, pronunciation = f"{prefix}::Study", f"{prefix}::Pronunciation"
    decks = [prefix, f"{prefix}::Captures", study, pronunciation]
    for language in Language:
        lang = _LANGUAGE_NAMES[language]
        decks += [f"{study}::{lang}", f"{pronunciation}::{lang}"]
        for category in Category:
            branch = _branch(language, category)
            decks += [f"{study}::{branch}", f"{pronunciation}::{branch}"]
            ords = [o for o in _ORDS[category] if o != PRONOUNCE_ORD]
            decks += [f"{study}::{branch}::{EXERCISE_BY_ORD[o].title()}" for o in ords]
    return tuple(decks)


def _with_reading_rules(prefix: str, decks: tuple[str, ...]) -> tuple[str, ...]:
    """`decks` with the reading rules deck right after `…::Study::French::Sentences::Write`."""
    after = decks.index(f"{prefix}::Study::French::Sentences::Write") + 1
    return (*decks[:after], f"{prefix}::{READING_RULES_DECK}", *decks[after:])


def build_manifest(
    prefix: str, *, card_fronts: Mapping[Language, CardFront] | None = None
) -> Manifest:
    """The manifest for one Prefix; every name derives from it (AD-3, NFR-1). `card_fronts`
    picks each Language's Vocabulary Produce and Write front; a Language it lacks (or None) gets
    `translation`.
    """
    if not re.fullmatch(PREFIX_PATTERN, prefix):
        raise ValueError(f"Prefix {prefix!r} does not match {PREFIX_PATTERN}")
    css = _template_text("cards.css")
    fronts = card_fronts or {}
    capture = NoteType(
        name=f"{prefix} Capture",
        fields=_fields(None),
        templates=(
            CardTemplate(
                name="Capture",
                ord=0,
                front=_template_text("capture-front.html"),
                back=_template_text("capture-back.html"),
            ),
        ),
        css=css,
    )
    items = tuple(
        NoteType(
            name=f"{prefix} {_LANGUAGE_NAMES[language]} {_CATEGORY_NAMES[category][0]}",
            fields=_fields(category),
            templates=_item_templates(category, fronts.get(language, DEFAULT_CARD_FRONT)),
            css=css,
            language=language,
            category=category,
        )
        for language in Language
        for category in Category
    )
    reading_rule = NoteType(
        name=f"{prefix} French Reading Rule",
        fields=tuple(Field(name, name in _HIDDEN) for name in READING_RULE_FIELDS),
        templates=(
            CardTemplate(
                name="Read",
                ord=0,
                front=_template_text("reading-rule-read-front.html"),
                back=_template_text("reading-rule-read-back.html"),
            ),
        ),
        css=css,
        language=Language.FR,
        deck=f"{prefix}::{READING_RULES_DECK}",
    )
    decks = _with_reading_rules(prefix, _decks(prefix))
    branches = (f"{prefix}::Study", f"{prefix}::Pronunciation")
    preset_decks = tuple(
        d for d in decks if any(d == root or d.startswith(f"{root}::") for root in branches)
    )
    return Manifest(
        prefix=prefix,
        schema_version=SCHEMA_VERSION,
        note_types=(capture, *items, reading_rule),
        decks=decks,
        preset=Preset(name=prefix, bury_flags=BURY_FLAGS, decks=preset_decks),
        reading_rule_note_type=reading_rule.name,
        reading_rules=reading_rules(),
    )
