"""Plan translation-model-evaluator: the datasets' contract (tiers, layout, load and save)."""

from pathlib import Path

import pytest

from language_lab.domain.catalog import Language
from language_lab.evals.datasets import (
    TIER_SIZES,
    DatasetMissing,
    Operation,
    Tier,
    dataset_path,
    list_datasets,
    load_dataset,
    load_datasets,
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
