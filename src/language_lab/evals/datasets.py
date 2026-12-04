"""The evaluator's data contract: Operations, Tiers, golden Cases and Datasets, and where they live.

A dataset is one Language × Operation × Tier, in `<dir>/datasets/{lang}/{operation}/{tier}.json`.
The three Tiers are independent datasets, each generated on its own: a smaller Tier is never a
slice of a larger one. A Case's `input` is the Operation's input model on the wire and its
`golden` the reference model's answer, `model_dump(by_alias=True)` of the app's answer model.
"""

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from language_lab.domain.catalog import Language

DEFAULT_DIR = Path("evals")
REFERENCE_MODEL = "openai/gpt-6-luna"


class Operation(StrEnum):
    GENERATE_VOCABULARY = "generate_vocabulary"
    GENERATE_SENTENCE = "generate_sentence"
    CHECK_GRAMMAR = "check_grammar"
    EXAMPLES = "examples"
    EXAMPLE_CHOICES = "example_choices"
    TRANSLATE = "translate"


class Tier(StrEnum):
    QUICK = "quick"
    MEDIUM = "medium"
    COMPREHENSIVE = "comprehensive"


TIER_SIZES: dict[Tier, int] = {Tier.QUICK: 10, Tier.MEDIUM: 30, Tier.COMPREHENSIVE: 100}


class DatasetMissing(Exception):
    """A dataset a run needs has no file. Its message names the missing path(s)."""

    def __init__(self, paths: list[Path]) -> None:
        super().__init__("missing dataset: " + ", ".join(str(path) for path in paths))
        self.paths = paths


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Case(_Record):
    id: str
    input: dict[str, Any]
    golden: dict[str, Any]


class Dataset(_Record):
    language: Language
    operation: Operation
    tier: Tier
    reference: str
    created: str
    cases: list[Case]


class DatasetInfo(_Record):
    language: Language
    operation: Operation
    tier: Tier
    cases: int
    reference: str
    created: str


def now() -> str:
    """The current UTC time, ISO 8601 to the second."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def dataset_path(root: Path, language: Language, operation: Operation, tier: Tier) -> Path:
    return root / "datasets" / language.value / operation.value / f"{tier.value}.json"


def save_dataset(root: Path, dataset: Dataset) -> Path:
    path = dataset_path(root, dataset.language, dataset.operation, dataset.tier)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(dataset.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)  # never a half-written dataset
    return path


def load_dataset(root: Path, language: Language, operation: Operation, tier: Tier) -> Dataset:
    """The dataset, or `DatasetMissing` naming its path."""
    path = dataset_path(root, language, operation, tier)
    if not path.is_file():
        raise DatasetMissing([path])
    return Dataset.model_validate_json(path.read_text(encoding="utf-8"))


def load_datasets(
    root: Path, languages: list[Language], operations: list[Operation], tier: Tier
) -> list[Dataset]:
    """Every Language × Operation dataset of `tier`; `DatasetMissing` naming all missing ones."""
    wanted = [(lang, op) for lang in languages for op in operations]
    missing = [
        dataset_path(root, lang, op, tier)
        for lang, op in wanted
        if not dataset_path(root, lang, op, tier).is_file()
    ]
    if missing:
        raise DatasetMissing(missing)
    return [load_dataset(root, lang, op, tier) for lang, op in wanted]


def list_datasets(root: Path) -> list[DatasetInfo]:
    """What datasets exist under `root`, in Language, Operation, Tier order. A file that can't
    be read as a dataset is skipped.
    """
    found = []
    for language in Language:
        for operation in Operation:
            for tier in Tier:
                path = dataset_path(root, language, operation, tier)
                if not path.is_file():
                    continue
                try:
                    dataset = Dataset.model_validate_json(path.read_text(encoding="utf-8"))
                except OSError, ValueError:  # unreadable or not a dataset: skipped
                    continue
                found.append(
                    DatasetInfo(
                        language=language,
                        operation=operation,
                        tier=tier,
                        cases=len(dataset.cases),
                        reference=dataset.reference,
                        created=dataset.created,
                    )
                )
    return found
