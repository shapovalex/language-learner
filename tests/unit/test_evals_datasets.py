"""Plan translation-model-evaluator: the datasets' contract (tiers, layout, load and save).
Plan evaluator-dataset-management: the 36 slots and validated hand edits of cases.
"""

import json
from pathlib import Path

import pytest

from language_lab.domain.catalog import Language
from language_lab.evals.datasets import (
    TIER_SIZES,
    CaseInvalid,
    DatasetMissing,
    Operation,
    SlotState,
    Tier,
    UnknownCase,
    add_case,
    dataset_path,
    delete_case,
    delete_dataset,
    list_datasets,
    list_slots,
    load_dataset,
    load_datasets,
    replace_case,
)
from tests.support.evals import seed_datasets

pytestmark = pytest.mark.p1


def test_tiers_are_quick_10_medium_30_comprehensive_100() -> None:
    assert TIER_SIZES == {Tier.QUICK: 10, Tier.MEDIUM: 30, Tier.COMPREHENSIVE: 100}


def test_operations_and_languages_are_the_six_and_the_two() -> None:
    assert [o.value for o in Operation] == [
        "generate_vocabulary",
        "generate_sentence",
        "check_grammar",
        "examples",
        "example_choices",
        "translate",
    ]
    assert [lang.value for lang in Language] == ["en", "fr"]


def test_a_dataset_lives_at_datasets_lang_operation_tier(tmp_path: Path) -> None:
    path = dataset_path(tmp_path, Language.FR, Operation.TRANSLATE, Tier.MEDIUM)

    assert path == tmp_path / "datasets" / "fr" / "translate" / "medium.json"


def test_a_saved_dataset_loads_back_identically(tmp_path: Path) -> None:
    (saved,) = seed_datasets(
        tmp_path, Tier.QUICK, languages=[Language.EN], operations=[Operation.CHECK_GRAMMAR]
    )

    assert load_dataset(tmp_path, Language.EN, Operation.CHECK_GRAMMAR, Tier.QUICK) == saved
    [info] = list_datasets(tmp_path)
    assert (info.language, info.operation, info.tier, info.cases) == (
        Language.EN,
        Operation.CHECK_GRAMMAR,
        Tier.QUICK,
        2,
    )


def test_missing_datasets_are_all_named(tmp_path: Path) -> None:
    seed_datasets(tmp_path, Tier.QUICK, languages=[Language.EN], operations=[Operation.TRANSLATE])

    with pytest.raises(DatasetMissing) as caught:
        load_datasets(tmp_path, list(Language), [Operation.TRANSLATE], Tier.QUICK)

    assert caught.value.paths == [
        dataset_path(tmp_path, Language.FR, Operation.TRANSLATE, Tier.QUICK)
    ]
    assert "fr/translate/quick.json" in str(caught.value)


def test_a_file_that_is_not_a_dataset_is_skipped_when_listing(tmp_path: Path) -> None:
    seed_datasets(tmp_path, Tier.QUICK, languages=[Language.EN], operations=[Operation.TRANSLATE])
    broken = dataset_path(tmp_path, Language.FR, Operation.TRANSLATE, Tier.QUICK)
    broken.parent.mkdir(parents=True)
    broken.write_text("{}", encoding="utf-8")

    assert [(i.language, i.operation) for i in list_datasets(tmp_path)] == [
        (Language.EN, Operation.TRANSLATE)
    ]


# Plan evaluator-dataset-management: slots and hand edits


def _seed_translate(root: Path, size: int = 2) -> None:
    seed_datasets(
        root, Tier.QUICK, languages=[Language.EN], operations=[Operation.TRANSLATE], size=size
    )


def _path(root: Path) -> Path:
    return dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK)


def test_slots_are_all_36_missing_ready_or_invalid(tmp_path: Path) -> None:
    _seed_translate(tmp_path)
    broken = dataset_path(tmp_path, Language.FR, Operation.TRANSLATE, Tier.MEDIUM)
    broken.parent.mkdir(parents=True)
    broken.write_text("not json", encoding="utf-8")

    slots = list_slots(tmp_path)

    assert len(slots) == 36
    by_key = {(s.language, s.operation, s.tier): s for s in slots}
    ready = by_key[(Language.EN, Operation.TRANSLATE, Tier.QUICK)]
    assert (ready.state, ready.cases, ready.size, ready.reference) == (
        SlotState.READY,
        2,
        10,
        "openai/gpt-6-luna",
    )
    assert ready.updated is None
    assert by_key[(Language.FR, Operation.TRANSLATE, Tier.MEDIUM)].state == SlotState.INVALID
    assert {s.state for s in slots} == {SlotState.READY, SlotState.MISSING, SlotState.INVALID}
    assert sum(s.state == SlotState.MISSING for s in slots) == 34


def test_a_file_without_updated_still_loads(tmp_path: Path) -> None:
    _seed_translate(tmp_path)
    raw = json.loads(_path(tmp_path).read_text(encoding="utf-8"))
    raw.pop("updated", None)
    _path(tmp_path).write_text(json.dumps(raw), encoding="utf-8")

    assert load_dataset(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK).updated is None


def test_replacing_a_case_saves_it_and_stamps_updated(tmp_path: Path) -> None:
    _seed_translate(tmp_path)

    saved = replace_case(
        tmp_path,
        Language.EN,
        Operation.TRANSLATE,
        Tier.QUICK,
        "c002",
        {"target": "It's raining cats and dogs."},
        {"russian": "Льёт как из ведра."},
    )

    loaded = load_dataset(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK)
    assert loaded == saved and loaded.updated is not None
    assert loaded.cases[1].input == {"target": "It's raining cats and dogs."}
    assert loaded.cases[1].golden == {"russian": "Льёт как из ведра."}
    assert loaded.cases[0].input == {"target": "en seed 1"}


@pytest.mark.parametrize(
    ("raw_input", "golden", "field"),
    [
        ({"target": "ok"}, {"wrong": "x"}, "golden.russian"),
        ({"target": "ok"}, "not an object", "golden"),
        ({"target": "ok", "context": "extra"}, {"russian": "да"}, "input.context"),
        ({}, {"russian": "да"}, "input.target"),
    ],
)
def test_an_invalid_edit_names_the_field_and_saves_nothing(
    tmp_path: Path, raw_input: object, golden: object, field: str
) -> None:
    _seed_translate(tmp_path)
    before = _path(tmp_path).read_bytes()

    with pytest.raises(CaseInvalid) as caught:
        replace_case(
            tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK, "c001", raw_input, golden
        )

    assert str(caught.value).startswith(field)
    assert _path(tmp_path).read_bytes() == before


def test_an_added_case_gets_the_id_one_past_the_highest(tmp_path: Path) -> None:
    _seed_translate(tmp_path, size=3)
    delete_case(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK, "c002")

    saved = add_case(
        tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK, {"target": "new"}, {"russian": "н"}
    )

    assert [c.id for c in saved.cases] == ["c001", "c003", "c004"]
    assert saved.cases[-1].input == {"target": "new"}


def test_the_last_case_cannot_be_deleted(tmp_path: Path) -> None:
    _seed_translate(tmp_path, size=1)

    with pytest.raises(CaseInvalid, match="at least one case"):
        delete_case(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK, "c001")

    assert len(load_dataset(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK).cases) == 1


def test_an_unknown_case_or_dataset_is_reported(tmp_path: Path) -> None:
    _seed_translate(tmp_path)

    with pytest.raises(UnknownCase):
        delete_case(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK, "c999")
    with pytest.raises(DatasetMissing):
        add_case(tmp_path, Language.FR, Operation.TRANSLATE, Tier.QUICK, {"target": "x"}, {})


# --- Plan evaluator-ollama-totals-delete-reference: deleting a dataset


def test_delete_dataset_removes_the_file_and_the_slot_is_missing(tmp_path: Path) -> None:
    seed_datasets(tmp_path, Tier.QUICK, languages=[Language.FR], operations=[Operation.TRANSLATE])
    path = dataset_path(tmp_path, Language.FR, Operation.TRANSLATE, Tier.QUICK)

    assert delete_dataset(tmp_path, Language.FR, Operation.TRANSLATE, Tier.QUICK) == path

    assert not path.exists()
    [slot] = [
        s
        for s in list_slots(tmp_path)
        if (s.language, s.operation, s.tier) == (Language.FR, Operation.TRANSLATE, Tier.QUICK)
    ]
    assert slot.state == SlotState.MISSING


def test_an_unreadable_dataset_can_be_deleted(tmp_path: Path) -> None:
    path = dataset_path(tmp_path, Language.EN, Operation.EXAMPLES, Tier.MEDIUM)
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")

    delete_dataset(tmp_path, Language.EN, Operation.EXAMPLES, Tier.MEDIUM)

    assert not path.exists()


def test_deleting_a_missing_dataset_is_dataset_missing(tmp_path: Path) -> None:
    with pytest.raises(DatasetMissing):
        delete_dataset(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK)
