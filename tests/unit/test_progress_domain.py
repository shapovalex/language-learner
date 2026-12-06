"""The Progress screen's classification (domain/progress.py): card states, Item stages, and the
per-Category and per-Language summaries, from Anki's `type`, `queue` and `interval` only.
"""

import pytest

from language_lab.domain.catalog import Category, Exercise, Language
from language_lab.domain.progress import (
    CardRecord,
    CardState,
    LanguageProgress,
    Stage,
    card_state,
    item_stage,
    summarize,
)

U, P, W, PR, EX = (
    Exercise.UNDERSTAND,
    Exercise.PRODUCE,
    Exercise.WRITE,
    Exercise.PRONOUNCE,
    Exercise.EXAMPLE,
)


def new(exercise: Exercise, note: int = 1, *, queue: int = 0) -> CardRecord:
    return CardRecord(note, exercise, 0, queue, 0)


def suspended(exercise: Exercise, note: int = 1, *, type: int = 0, interval: int = 0) -> CardRecord:
    return CardRecord(note, exercise, type, -1, interval)


def learning(exercise: Exercise, note: int = 1, *, type: int = 1) -> CardRecord:
    return CardRecord(note, exercise, type, 1, 0)


def review(exercise: Exercise, interval: int, note: int = 1, *, queue: int = 2) -> CardRecord:
    return CardRecord(note, exercise, 2, queue, interval)


class TestCardState:
    @pytest.mark.p0
    @pytest.mark.parametrize(
        ("card", "state"),
        [
            (new(U), CardState.NEW),
            (learning(U, type=1), CardState.LEARNING),
            (learning(U, type=3), CardState.LEARNING),  # RELEARN
            (review(U, 20), CardState.YOUNG),
            (review(U, 21), CardState.MATURE),
            (suspended(U, type=2, interval=40), CardState.SUSPENDED),
            (review(U, 30, queue=-2), CardState.MATURE),  # BURIED, by the scheduler
            (review(U, 3, queue=-3), CardState.YOUNG),  # BURIED, by the user
            (new(U, queue=-3), CardState.NEW),
        ],
        ids=[
            "new",
            "learning",
            "relearning",
            "young-20",
            "mature-21",
            "suspended",
            "buried-sched",
            "buried-user",
            "buried-new",
        ],
    )
    def test_card_state(self, card: CardRecord, state: CardState) -> None:
        assert card_state(card) is state


class TestItemStage:
    @pytest.mark.p0
    def test_locked_new_item_is_not_started(self) -> None:
        """LOCKED: Understand new, Produce and Write suspended by the Study lock."""
        cards = [new(U), suspended(P), suspended(W), new(PR)]
        assert item_stage(cards) is Stage.NOT_STARTED

    @pytest.mark.p0
    def test_paused_wins_over_not_started(self) -> None:
        cards = [suspended(U), suspended(P), suspended(W), new(PR)]
        assert item_stage(cards) is Stage.PAUSED

    @pytest.mark.p0
    def test_all_study_cards_suspended_is_paused(self) -> None:
        """PAUSED: Understand answered, then every Study card suspended by the user."""
        cards = [
            suspended(U, type=2, interval=5),
            suspended(P),
            suspended(W),
            review(PR, 30),
        ]
        assert item_stage(cards) is Stage.PAUSED

    @pytest.mark.p0
    @pytest.mark.parametrize("other", [new(P), learning(P), learning(P, type=3)])
    def test_any_new_or_learning_study_card_is_learning(self, other: CardRecord) -> None:
        cards = [review(U, 40), other, review(W, 40)]
        assert item_stage(cards) is Stage.LEARNING

    @pytest.mark.p0
    def test_all_review_some_below_21_is_young(self) -> None:
        cards = [review(U, 40), review(P, 20), review(W, 21)]
        assert item_stage(cards) is Stage.YOUNG

    @pytest.mark.p0
    def test_all_review_at_21_or_more_is_mature(self) -> None:
        cards = [review(U, 21), review(P, 21), review(W, 100), review(EX, 21)]
        assert item_stage(cards) is Stage.MATURE

    @pytest.mark.p0
    def test_pronounce_is_left_out_of_the_stage(self) -> None:
        cards = [review(U, 30), review(P, 30), review(W, 30), new(PR)]
        assert item_stage(cards) is Stage.MATURE
        cards = [review(U, 30), review(P, 30), review(W, 30), suspended(PR)]
        assert item_stage(cards) is Stage.MATURE

    @pytest.mark.p1
    def test_suspended_study_cards_are_left_out_when_others_are_active(self) -> None:
        cards = [review(U, 30), suspended(P), review(W, 30)]
        assert item_stage(cards) is Stage.MATURE

    @pytest.mark.p1
    def test_example_counts_toward_the_stage(self) -> None:
        cards = [review(U, 30), review(P, 30), review(W, 30), new(EX)]
        assert item_stage(cards) is Stage.LEARNING

    @pytest.mark.p1
    def test_buried_cards_are_not_paused(self) -> None:
        """BURIED: classified by type and interval, never as suspended."""
        cards = [review(U, 30, queue=-2), review(P, 30, queue=-3), review(W, 30, queue=-3)]
        assert item_stage(cards) is Stage.MATURE


class TestSummaries:
    @pytest.mark.p0
    def test_empty_category_counts_zero(self) -> None:
        """EMPTY: no Items, every count 0, every Exercise of the Category listed."""
        progress = summarize(Category.SENTENCE, [])

        assert progress.wire() == {
            "category": "sentence",
            "items": 0,
            "stages": dict.fromkeys(["notStarted", "learning", "young", "mature", "paused"], 0),
            "exercises": [
                {"exercise": e, "new": 0, "learning": 0, "young": 0, "mature": 0, "suspended": 0}
                for e in ("understand", "produce", "write", "pronounce")
            ],
        }

    @pytest.mark.p0
    def test_category_counts_items_stages_and_exercise_cards(self) -> None:
        cards = [
            # Item 1: locked new Item, no Example card (NO_EXAMPLE)
            new(U, 1),
            suspended(P, 1),
            suspended(W, 1),
            new(PR, 1),
            # Item 2: mature, with an Example card
            review(U, 30, 2),
            review(P, 25, 2),
            review(W, 21, 2),
            review(EX, 22, 2),
            suspended(PR, 2),
            # Item 3: young
            review(U, 5, 3),
            review(P, 30, 3),
            review(W, 30, 3),
            learning(PR, 3, type=3),
        ]

        progress = summarize(Category.VOCABULARY, cards)

        assert progress.items == 3
        assert progress.stages == {
            Stage.NOT_STARTED: 1,
            Stage.LEARNING: 0,
            Stage.YOUNG: 1,
            Stage.MATURE: 1,
            Stage.PAUSED: 0,
        }
        wire = {row["exercise"]: row for row in progress.wire()["exercises"]}
        assert list(wire) == ["understand", "produce", "write", "pronounce", "example"]
        assert wire["understand"] == {
            "exercise": "understand",
            "new": 1,
            "learning": 0,
            "young": 1,
            "mature": 1,
            "suspended": 0,
        }
        assert wire["produce"]["suspended"] == 1
        assert wire["pronounce"] == {
            "exercise": "pronounce",
            "new": 1,
            "learning": 1,
            "young": 0,
            "mature": 0,
            "suspended": 1,
        }
        # only the one existing Example card is counted
        assert sum(v for k, v in wire["example"].items() if k != "exercise") == 1

    @pytest.mark.p0
    def test_language_totals_sum_its_categories(self) -> None:
        vocabulary = summarize(Category.VOCABULARY, [new(U, 1), new(P, 1), review(EX, 30, 1)])
        sentences = summarize(Category.SENTENCE, [review(U, 30, 2), review(P, 30, 2)])

        progress = LanguageProgress(Language.FR, (vocabulary, sentences))
        wire = progress.wire()

        assert wire["language"] == "fr"
        assert wire["items"] == 2
        assert wire["stages"] == {
            "notStarted": 1,
            "learning": 0,
            "young": 0,
            "mature": 1,
            "paused": 0,
        }
        exercises = {row["exercise"]: row for row in wire["exercises"]}
        assert list(exercises) == ["understand", "produce", "write", "pronounce", "example"]
        assert exercises["understand"]["new"] == 1
        assert exercises["understand"]["mature"] == 1
        assert exercises["example"]["mature"] == 1
        assert [c["category"] for c in wire["categories"]] == ["vocabulary", "sentence"]
