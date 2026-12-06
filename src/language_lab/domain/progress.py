"""Learning progress (the Progress screen): how far along each Item is, read from Anki's card
states only (AD-13); LanguageLab stores none of it.

A card's state comes from its Anki `type`, `queue` and `interval`: `queue` -1 is suspended;
otherwise `type` 0 is new, 2 a review card (young below `MATURE_INTERVAL` days, mature from it,
Anki's own threshold), and 1 or 3 (learning, relearning) learning. A buried card (`queue` -2 or
-3) is classified by its `type` and `interval`, not as suspended.

An Item's stage is judged over its Study cards (Understand, Produce, Write and Example; the
optional Pronounce card is left out), in this order: `paused` when none of its Study cards is
unsuspended; `notStarted` while its Understand card is still new; `learning` when any unsuspended
one is new or in (re)learning; `young` when all are review cards and some interval is below 21
days; else `mature`.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from language_lab.domain.catalog import Category, Exercise, Language

MATURE_INTERVAL = 21  # days: a review card at or above it is mature (Anki's threshold)

_SUSPENDED_QUEUE = -1
_NEW_TYPE = 0
_REVIEW_TYPE = 2


class CardState(StrEnum):
    NEW = "new"
    LEARNING = "learning"
    YOUNG = "young"
    MATURE = "mature"
    SUSPENDED = "suspended"


class Stage(StrEnum):
    NOT_STARTED = "notStarted"
    LEARNING = "learning"
    YOUNG = "young"
    MATURE = "mature"
    PAUSED = "paused"


# The Exercises each Category's notes have cards of, in display order
EXERCISES: Mapping[Category, tuple[Exercise, ...]] = {
    Category.VOCABULARY: tuple(Exercise),
    Category.SENTENCE: tuple(e for e in Exercise if e is not Exercise.EXAMPLE),
}


@dataclass(frozen=True)
class CardRecord:
    """One Item card as Anki reports it: its note id, its Exercise (from its ord), and Anki's
    `type`, `queue` and `interval` (days).
    """

    note: int
    exercise: Exercise
    type: int
    queue: int
    interval: int


def card_state(card: CardRecord) -> CardState:
    if card.queue == _SUSPENDED_QUEUE:
        return CardState.SUSPENDED
    if card.type == _NEW_TYPE:
        return CardState.NEW
    if card.type == _REVIEW_TYPE:
        return CardState.MATURE if card.interval >= MATURE_INTERVAL else CardState.YOUNG
    return CardState.LEARNING  # type 1 (learning) or 3 (relearning)


def item_stage(cards: Iterable[CardRecord]) -> Stage:
    """The stage of one Item from all its cards (see the module docstring)."""
    study = [c for c in cards if c.exercise is not Exercise.PRONOUNCE]
    states = [s for s in map(card_state, study) if s is not CardState.SUSPENDED]
    if not states:
        return Stage.PAUSED
    if any(c.exercise is Exercise.UNDERSTAND and c.type == _NEW_TYPE for c in study):
        return Stage.NOT_STARTED
    if any(s in (CardState.NEW, CardState.LEARNING) for s in states):
        return Stage.LEARNING
    if any(s is CardState.YOUNG for s in states):
        return Stage.YOUNG
    return Stage.MATURE


def _stage_counts(counts: Mapping[Stage, int]) -> dict[Stage, int]:
    return {stage: counts.get(stage, 0) for stage in Stage}


def _state_counts(counts: Mapping[CardState, int]) -> dict[CardState, int]:
    return {state: counts.get(state, 0) for state in CardState}


def _wire_exercises(
    exercises: Mapping[Exercise, Mapping[CardState, int]],
) -> list[dict[str, object]]:
    return [
        {"exercise": exercise.value, **{state.value: n for state, n in counts.items()}}
        for exercise, counts in exercises.items()
    ]


@dataclass(frozen=True)
class CategoryProgress:
    """One Language/Category: its Item count, Items per stage, and cards per Exercise and
    state (only the cards that exist: a Vocabulary Item without example audio has no Example
    card).
    """

    category: Category
    items: int
    stages: Mapping[Stage, int]
    exercises: Mapping[Exercise, Mapping[CardState, int]]

    def wire(self) -> dict[str, object]:
        return {
            "category": self.category.value,
            "items": self.items,
            "stages": {stage.value: n for stage, n in self.stages.items()},
            "exercises": _wire_exercises(self.exercises),
        }


def summarize(category: Category, cards: Iterable[CardRecord]) -> CategoryProgress:
    """The progress of one Language/Category from every card of its note type."""
    by_note: dict[int, list[CardRecord]] = defaultdict(list)
    exercises: dict[Exercise, Counter[CardState]] = {e: Counter() for e in EXERCISES[category]}
    for card in cards:
        by_note[card.note].append(card)
        exercises.setdefault(card.exercise, Counter())[card_state(card)] += 1
    stages = Counter(item_stage(note_cards) for note_cards in by_note.values())
    return CategoryProgress(
        category=category,
        items=len(by_note),
        stages=_stage_counts(stages),
        exercises={e: _state_counts(c) for e, c in exercises.items()},
    )


@dataclass(frozen=True)
class LanguageProgress:
    """One Language: its Categories, and their totals."""

    language: Language
    categories: tuple[CategoryProgress, ...]

    @property
    def items(self) -> int:
        return sum(c.items for c in self.categories)

    @property
    def stages(self) -> dict[Stage, int]:
        totals: Counter[Stage] = Counter()
        for category in self.categories:
            totals.update(category.stages)
        return _stage_counts(totals)

    @property
    def exercises(self) -> dict[Exercise, dict[CardState, int]]:
        """Cards per Exercise and state, summed over the Categories, in Exercise order."""
        totals: dict[Exercise, Counter[CardState]] = {}
        for category in self.categories:
            for exercise, counts in category.exercises.items():
                totals.setdefault(exercise, Counter()).update(counts)
        return {e: _state_counts(totals[e]) for e in Exercise if e in totals}

    def wire(self) -> dict[str, object]:
        return {
            "language": self.language.value,
            "items": self.items,
            "stages": {stage.value: n for stage, n in self.stages.items()},
            "exercises": _wire_exercises(self.exercises),
            "categories": [c.wire() for c in self.categories],
        }
