"""GET /api/progress: every Language's learning progress, read from Anki (AD-13), not gated.

Body: `{"languages": [{language, items, stages, exercises, categories: [{category, items,
stages, exercises}]}]}`, English then French, Vocabulary then Sentence; `stages` holds
notStarted/learning/young/mature/paused, each `exercises` row new/learning/young/mature/
suspended. Over the fake store, plus one run through the real adapter over the in-memory Anki.
"""

import uuid

import pytest

from language_lab.domain.catalog import Category, Language
from language_lab.domain.setup import SetupPreview, SetupState
from tests.fakes.anki_store import FakeAnkiStore
from tests.support.anki_state import item_note, managed_collection
from tests.support.captures import MANIFEST, wired
from tests.support.fixtures.settings import SettingsFactory
from tests.support.hosts import client_over
from tests.support.items import SENTENCE, VOCABULARY, content

PROGRESS = "/api/progress"
STAGES = ["notStarted", "learning", "young", "mature", "paused"]
STATES = ["new", "learning", "young", "mature", "suspended"]


def zero_stages(**counts: int) -> dict[str, int]:
    return {stage: counts.get(stage, 0) for stage in STAGES}


class TestProgressOverTheFake:
    @pytest.mark.p0
    def test_body_shape_and_counts(self, settings_factory: SettingsFactory) -> None:
        store = FakeAnkiStore()
        store.items[str(uuid.uuid4())] = (Language.EN, content(VOCABULARY))
        store.items[str(uuid.uuid4())] = (Language.EN, content(SENTENCE))
        store.items[str(uuid.uuid4())] = (Language.EN, content(SENTENCE))

        response = client_over(settings_factory, store).get(PROGRESS)

        assert response.status_code == 200
        languages = response.json()["languages"]
        assert [lang["language"] for lang in languages] == ["en", "fr"]
        en, fr = languages
        assert en["items"] == 3
        assert en["stages"] == zero_stages(notStarted=3)
        assert [c["category"] for c in en["categories"]] == ["vocabulary", "sentence"]
        assert [c["items"] for c in en["categories"]] == [1, 2]
        understand = en["exercises"][0]
        assert understand == {"exercise": "understand", **dict.fromkeys(STATES, 0), "new": 3}
        assert [row["exercise"] for row in en["categories"][1]["exercises"]] == [
            "understand",
            "produce",
            "write",
            "pronounce",
        ]
        assert fr["items"] == 0
        assert fr["stages"] == zero_stages()

    @pytest.mark.p0
    def test_not_gated_while_setup_is_not_done(self, settings_factory: SettingsFactory) -> None:
        store = FakeAnkiStore(preview=SetupPreview(state=SetupState.NEEDS_SETUP))

        response = client_over(settings_factory, store).get(PROGRESS)

        assert response.status_code == 200

    @pytest.mark.p0
    @pytest.mark.parametrize(
        ("store", "code"),
        [
            (FakeAnkiStore(available=False), "anki_unavailable"),
            (FakeAnkiStore(busy=True), "anki_busy"),
        ],
        ids=["down", "busy"],
    )
    def test_anki_down_is_the_error_envelope(
        self, settings_factory: SettingsFactory, store: FakeAnkiStore, code: str
    ) -> None:
        response = client_over(settings_factory, store).get(PROGRESS)

        assert response.status_code == 503
        assert response.json()["error"]["code"] == code


class TestProgressThroughTheAdapter:
    @pytest.mark.p1
    def test_counts_come_from_anki_card_states(self, settings_factory: SettingsFactory) -> None:
        collection = managed_collection(MANIFEST)
        note_type = MANIFEST.item_note_type(Language.FR, Category.SENTENCE)
        note_id = item_note(
            collection,
            MANIFEST,
            note_type,
            str(uuid.uuid4()),
            {"Target": "Il pleut.", "Russian": "Идёт дождь."},
            reviewed_ords=(0, 1, 2, 3),
        )
        for card in collection.cards.values():
            if card.note == note_id:
                card.interval = 30
        store, _ = wired(collection)

        response = client_over(settings_factory, store, anki_prefix=MANIFEST.prefix).get(PROGRESS)

        assert response.status_code == 200
        fr = response.json()["languages"][1]
        assert fr["items"] == 1
        assert fr["stages"] == zero_stages(mature=1)
        sentence = fr["categories"][1]
        assert sentence["items"] == 1
        assert {row["exercise"]: row["mature"] for row in sentence["exercises"]} == {
            "understand": 1,
            "produce": 1,
            "write": 1,
            "pronounce": 1,
        }
