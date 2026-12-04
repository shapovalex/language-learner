"""The evaluator's data contract: Operations, Tiers, golden Cases and Datasets, and where they live.

A dataset is one Language × Operation × Tier, in `<dir>/datasets/{lang}/{operation}/{tier}.json`.
The three Tiers are independent datasets, each generated on its own: a smaller Tier is never a
slice of a larger one. A Case's `input` is the Operation's input model on the wire and its
`golden` the reference model's answer, `model_dump(by_alias=True)` of the app's answer model.

Cases edited by hand (the UI's dataset editor) go through `replace_case`, `add_case` and
`delete_case`: the one place that validates them against the Operation and saves atomically.
`delete_dataset` removes a whole slot's file.
"""

import re
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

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
    updated: str | None = None  # stamped by a hand edit; absent in a file never edited
    cases: list[Case]


class DatasetInfo(_Record):
    language: Language
    operation: Operation
    tier: Tier
    cases: int
    reference: str
    created: str


class SlotState(StrEnum):
    MISSING = "missing"
    READY = "ready"
    INVALID = "invalid"  # a file that can't be read as a dataset
    GENERATING = "generating"
    FAILED = "failed"


class DatasetSlot(_Record):
    """One Language × Operation × Tier and what its file holds. `size` is the Tier's nominal
    size; `cases` what the file has, which a hand edit can change.
    """

    language: Language
    operation: Operation
    tier: Tier
    state: SlotState
    size: int
    cases: int | None = None
    reference: str | None = None
    created: str | None = None
    updated: str | None = None
    error: str | None = None


class UnknownCase(Exception):
    """No case with that id in the dataset."""


class CaseInvalid(ValueError):
    """An edit the dataset can't take. Its message names the field and what is wrong."""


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


def list_slots(root: Path) -> list[DatasetSlot]:
    """All 36 Language × Operation × Tier slots, in that order: `missing`, `ready` or
    `invalid` by what is on disk.
    """
    slots = []
    for language in Language:
        for operation in Operation:
            for tier in Tier:
                slot = DatasetSlot(
                    language=language,
                    operation=operation,
                    tier=tier,
                    state=SlotState.MISSING,
                    size=TIER_SIZES[tier],
                )
                path = dataset_path(root, language, operation, tier)
                if path.is_file():
                    try:
                        dataset = Dataset.model_validate_json(path.read_text(encoding="utf-8"))
                    except OSError, ValueError:
                        slot.state = SlotState.INVALID
                        slot.error = "not a readable dataset"
                    else:
                        slot.state = SlotState.READY
                        slot.cases = len(dataset.cases)
                        slot.reference = dataset.reference
                        slot.created = dataset.created
                        slot.updated = dataset.updated
                slots.append(slot)
    return slots


def _errors(field: str, exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join([field, *(str(part) for part in error['loc'])])}: {error['msg']}"
        for error in exc.errors()
    )


def validate_input(operation: Operation, raw_input: Any) -> dict[str, Any]:
    """`raw_input` on the wire after validating it as the Operation's input model;
    `CaseInvalid` naming the field that is wrong.
    """
    from language_lab.evals.operations import spec  # operations imports this module

    if not isinstance(raw_input, dict):
        raise CaseInvalid("input: must be a JSON object")
    try:
        return spec(operation).parse_input(raw_input).model_dump(mode="json")
    except ValidationError as exc:
        raise CaseInvalid(_errors("input", exc)) from None


def validate_golden(operation: Operation, golden: Any) -> dict[str, Any]:
    """`golden` on the wire after validating it as the Operation's answer model."""
    from language_lab.evals.operations import spec

    if not isinstance(golden, dict):
        raise CaseInvalid("golden: must be a JSON object")
    try:
        return spec(operation).parse_answer(golden).model_dump(by_alias=True, mode="json")
    except ValidationError as exc:
        raise CaseInvalid(_errors("golden", exc)) from None


def validate_case(operation: Operation, raw_input: Any, golden: Any) -> tuple[dict, dict]:
    """`(input, golden)` validated as the Operation's input and answer models."""
    return validate_input(operation, raw_input), validate_golden(operation, golden)


def _edited(root: Path, dataset: Dataset, cases: list[Case]) -> Dataset:
    edited = dataset.model_copy(update={"cases": cases, "updated": now()})
    save_dataset(root, edited)
    return edited


def _index(dataset: Dataset, case_id: str) -> int:
    for index, case in enumerate(dataset.cases):
        if case.id == case_id:
            return index
    raise UnknownCase(case_id)


_CASE_ID = re.compile(r"^c(\d+)$")


def _next_id(dataset: Dataset) -> str:
    numbers = [int(m.group(1)) for case in dataset.cases if (m := _CASE_ID.match(case.id))]
    return f"c{max(numbers, default=0) + 1:03d}"


def replace_case(
    root: Path,
    language: Language,
    operation: Operation,
    tier: Tier,
    case_id: str,
    raw_input: Any,
    golden: Any,
) -> Dataset:
    """Replace one case's input and golden answer; the saved dataset. `DatasetMissing`,
    `UnknownCase` or `CaseInvalid`, and then nothing is saved.
    """
    dataset = load_dataset(root, language, operation, tier)
    index = _index(dataset, case_id)
    parsed_input, parsed_golden = validate_case(operation, raw_input, golden)
    cases = list(dataset.cases)
    cases[index] = Case(id=case_id, input=parsed_input, golden=parsed_golden)
    return _edited(root, dataset, cases)


def add_case(
    root: Path, language: Language, operation: Operation, tier: Tier, raw_input: Any, golden: Any
) -> Dataset:
    """Append a case with the id one past the highest `c###`; the saved dataset."""
    dataset = load_dataset(root, language, operation, tier)
    parsed_input, parsed_golden = validate_case(operation, raw_input, golden)
    case = Case(id=_next_id(dataset), input=parsed_input, golden=parsed_golden)
    return _edited(root, dataset, [*dataset.cases, case])


def delete_case(
    root: Path, language: Language, operation: Operation, tier: Tier, case_id: str
) -> Dataset:
    """Remove one case; `CaseInvalid` for the last one, as a dataset keeps at least one."""
    dataset = load_dataset(root, language, operation, tier)
    index = _index(dataset, case_id)
    if len(dataset.cases) == 1:
        raise CaseInvalid("cases: a dataset keeps at least one case")
    return _edited(root, dataset, [c for i, c in enumerate(dataset.cases) if i != index])


def delete_dataset(root: Path, language: Language, operation: Operation, tier: Tier) -> Path:
    """Remove the dataset's file, readable or not; the path removed. `DatasetMissing` when there
    is none. Past runs keep their own copies of its cases.
    """
    path = dataset_path(root, language, operation, tier)
    if not path.is_file():
        raise DatasetMissing([path])
    path.unlink()
    return path
