"""The Progress read through the real guarded and gated Anki adapter, over the in-memory Anki.

Reads only, under one lock hold, not gated (AD-19): one `findCards` per Item note type with its
exact `note:"<type>"` scope (AD-4), then one `cardsInfo` for every card found. Captures and the
French Reading Rules are never counted; nothing is written.
"""

import uuid
from typing import Any

import pytest

from language_lab.adapters.anki.query import note_query
from language_lab.domain.catalog import Category, Exercise, Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.domain.progress import CardState, LanguageProgress, Stage
from tests.support.aio import settle
from tests.support.anki_connect import refused
from tests.support.anki_state import (
    Collection,
    capture_note,
    collection_replies,
    item_note,
    managed_collection,
    sent_actions,
    sent_queries,
    sent_writes,
)
from tests.support.captures import MANIFEST, wired
from tests.support.item_delete import ObservedLock, wired_delete

EN_VOCABULARY = MANIFEST.item_note_type(Language.EN, Category.VOCABULARY)
EN_SENTENCE = MANIFEST.item_note_type(Language.EN, Category.SENTENCE)
FR_VOCABULARY = MANIFEST.item_note_type(Language.FR, Category.VOCABULARY)


def add_item(
    collection: Collection,
    note_type: str,
    *,
    example: bool = False,
    reviewed: tuple[int, ...] = (),
    suspended: tuple[int, ...] = (),
    intervals: dict[int, int] | None = None,
    learning: tuple[int, ...] = (),
) -> int:
    fields = {"Target": f"t {uuid.uuid4().hex[:6]}", "Russian": "р"}
    if example:
        fields |= {"Example": "e", "ExampleRussian": "э", "ExampleAudio": "[sound:x.mp3]"}
    note_id = item_note(
        collection,
        MANIFEST,
        note_type,
        str(uuid.uuid4()),
        fields,
        reviewed_ords=reviewed,
        suspended_ords=suspended,
    )
    for card in collection.cards.values():
        if card.note == note_id:
            card.interval = (intervals or {}).get(card.ord, 0)
            card.learning = card.ord in learning
    return note_id


def by_language(report: Any) -> dict[Language, LanguageProgress]:
    assert isinstance(report, tuple), report
    return {p.language: p for p in report}


def category(progress: LanguageProgress, cat: Category):
    return next(c for c in progress.categories if c.category is cat)


class TestProgressRead:
    @pytest.mark.p0
    def test_counts_items_by_stage_and_cards_by_exercise(self) -> None:
        collection = managed_collection(MANIFEST)
        # not started: locked new Item
        add_item(collection, EN_VOCABULARY, suspended=(1, 2))
        # mature, with an Example card
        add_item(
            collection,
            EN_VOCABULARY,
            example=True,
            reviewed=(0, 1, 2, 4),
            intervals={0: 30, 1: 21, 2: 40, 4: 25},
        )
        # young sentence
        add_item(collection, EN_SENTENCE, reviewed=(0, 1, 2), intervals={0: 30, 1: 5, 2: 30})
        # learning sentence (relearning Produce)
        add_item(
            collection, EN_SENTENCE, reviewed=(0, 1, 2), intervals={0: 30, 2: 30}, learning=(1,)
        )
        # paused French word: Understand answered, every Study card suspended
        add_item(collection, FR_VOCABULARY, reviewed=(0,), suspended=(0, 1, 2), intervals={0: 9})
        capture_note(collection, MANIFEST, str(uuid.uuid4()), "x", "2026-12-05T09:00:00Z")
        lock = ObservedLock()
        store, replay = wired_delete(collection, lock=lock)

        progress = by_language(settle(store.progress()))

        en, fr = progress[Language.EN], progress[Language.FR]
        assert en.items == 4
        assert en.stages == {
            Stage.NOT_STARTED: 1,
            Stage.LEARNING: 1,
            Stage.YOUNG: 1,
            Stage.MATURE: 1,
            Stage.PAUSED: 0,
        }
        vocabulary = category(en, Category.VOCABULARY)
        assert vocabulary.items == 2
        assert vocabulary.exercises[Exercise.EXAMPLE][CardState.MATURE] == 1
        assert category(en, Category.SENTENCE).items == 2
        assert fr.items == 1
        assert fr.stages[Stage.PAUSED] == 1
        assert category(fr, Category.SENTENCE).items == 0
        # reads only, under one lock hold
        assert lock.holds == 1
        assert set(lock.request_depths) == {1}
        assert sent_writes(replay.sent) == []
        assert set(sent_actions(replay.sent)) == {"findCards", "cardsInfo"}
        assert sent_actions(replay.sent).count("cardsInfo") == 1

    @pytest.mark.p0
    def test_sends_only_the_exact_item_note_type_scopes(self) -> None:
        collection = managed_collection(MANIFEST)
        add_item(collection, EN_VOCABULARY)
        store, replay = wired(collection)

        settle(store.progress())

        assert sent_queries(replay.sent) == [
            note_query(MANIFEST, MANIFEST.item_note_type(language, cat))
            for language in Language
            for cat in Category
        ]

    @pytest.mark.p0
    def test_empty_anki_counts_zero_and_sends_no_cards_info(self) -> None:
        store, replay = wired(managed_collection(MANIFEST))

        progress = by_language(settle(store.progress()))

        assert [p.items for p in progress.values()] == [0, 0]
        assert "cardsInfo" not in sent_actions(replay.sent)

    @pytest.mark.p1
    def test_not_gated_while_setup_is_not_done(self) -> None:
        collection = managed_collection(MANIFEST)
        add_item(collection, EN_VOCABULARY)
        store, _ = wired(collection, state="needs_setup")

        progress = by_language(settle(store.progress()))

        assert progress[Language.EN].items == 1

    @pytest.mark.p0
    @pytest.mark.parametrize("missing", ["interval", "type", "queue", "note", "ord"])
    def test_a_malformed_cards_info_entry_is_anki_unavailable(self, missing: str) -> None:
        collection = managed_collection(MANIFEST)
        add_item(collection, EN_VOCABULARY)
        base = collection_replies(collection)["cardsInfo"]

        def cards_info(body: dict[str, Any]) -> dict[str, Any]:
            reply = base(body)
            reply["result"][0].pop(missing)
            return reply

        store, _ = wired(collection, replies={"cardsInfo": cards_info})

        outcome = settle(store.progress())

        assert isinstance(outcome, AppError)
        assert outcome.code is ErrorCode.ANKI_UNAVAILABLE

    @pytest.mark.p0
    def test_refused_connection_is_anki_unavailable(self) -> None:
        store, _ = wired(managed_collection(MANIFEST), failure=refused)

        outcome = settle(store.progress())

        assert isinstance(outcome, AppError)
        assert outcome.code is ErrorCode.ANKI_UNAVAILABLE
