"""Golden datasets: the reference model writes varied inputs, then answers each one through the
app's own prompts and schemas (`OpenRouterLlm([reference])`), and that answer is the golden one.

Inputs come in batches of at most 25, de-duplicated by normalized Target, with the Targets
already used listed so later batches look elsewhere. An input whose golden answer fails is
dropped and replaced, so a dataset holds exactly its Tier's size. Each Tier is generated on its
own, in sequence, and the tiers of one Language × Operation share no Target with each other,
with the seed examples or with a tier file kept on disk. Each round's counts and every failure's
reason go to the evaluator's console log (`language_lab.evals.log`), tagged with the dataset.
"""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

import httpx

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError
from language_lab.evals.datasets import (
    TIER_SIZES,
    Case,
    Dataset,
    DatasetMissing,
    Operation,
    Tier,
    dataset_path,
    load_dataset,
    now,
    save_dataset,
)
from language_lab.evals.log import context, excerpt, logger
from language_lab.evals.operations import LANGUAGE_NAMES, VARIETY, OperationSpec, spec

BATCH_SIZE = 25
# Rounds of "write the inputs still missing, answer them" before a dataset is given up on
MAX_ROUNDS = 6

_INPUTS_PROMPT = """\
You write evaluation inputs for LanguageLab, a flashcard app for a Russian speaker learning
English and French. Each input is later sent to a language model doing one Operation, and its
answer is graded, so the inputs must be realistic, varied and unambiguous to grade.
Answer with the fields of the JSON Schema: cases, exactly the number of new inputs asked for,
every Target in the given Language, none repeating a Target already used.
"""


class GenerationFailed(Exception):
    """A dataset could not reach its Tier's size. Its message names the dataset, not content."""


def _inputs_prompt(op: OperationSpec, language: Language, count: int, used: list[str]) -> str:
    seeds = json.dumps(op.seeds.get(language, []), ensure_ascii=False)
    lines = [
        f"Language: {LANGUAGE_NAMES[language]}",
        f"Operation: {op.operation.value}",
        f"Inputs: {op.brief}",
        VARIETY,
        f"Examples of the input shape (do not reuse them): {seeds}",
        f"Write exactly {count} new inputs.",
    ]
    if used:
        lines.append(
            "Targets already used (do not repeat): " + json.dumps(used, ensure_ascii=False)
        )
    return "\n".join(lines)


class _Generator:
    def __init__(self, llm: OpenRouterLlm, limit: asyncio.Semaphore) -> None:
        self._llm = llm
        self._limit = limit

    async def _batch(
        self, op: OperationSpec, language: Language, count: int, used: list[str]
    ) -> list[dict]:
        try:
            async with self._limit:
                batch = await self._llm.complete(
                    _INPUTS_PROMPT,
                    _inputs_prompt(op, language, count, used),
                    "eval_inputs",
                    op.batch_schema(),
                    op.batch_model(),
                )
        except AppError as exc:
            logger.warning("input batch of %d failed: %s", count, exc.code.value)
            return []  # the round comes up short and the next one asks again
        return [case.model_dump(mode="json") for case in batch.cases]  # type: ignore[attr-defined]

    async def _golden(self, op: OperationSpec, language: Language, raw: dict) -> dict | None:
        try:
            async with self._limit:
                return await op.answer(self._llm, language, raw)
        except AppError as exc:
            logger.warning(
                "golden answer failed: %s, for input %s",
                exc.code.value,
                excerpt(json.dumps(raw, ensure_ascii=False), 200),
            )
            return None

    async def dataset(
        self,
        language: Language,
        operation: Operation,
        tier: Tier,
        reference: str,
        seen: set[str],
        used: list[str],
    ) -> Dataset:
        """One tier's dataset. `seen` (normalized Targets) and `used` (their text) are shared
        by every tier of the Language × Operation, so no Target lands in two tiers; updated.
        """
        op = spec(operation)
        size = TIER_SIZES[tier]
        cases: list[Case] = []
        for round_number in range(1, MAX_ROUNDS + 1):
            need = size - len(cases)
            if need <= 0:
                break
            counts = [min(BATCH_SIZE, need - start) for start in range(0, need, BATCH_SIZE)]
            batches = await asyncio.gather(
                *(self._batch(op, language, count, list(used)) for count in counts)
            )
            received = [raw for batch in batches for raw in batch]
            fresh: list[dict] = []
            for raw in received:
                key = op.parse_input(raw).key()
                if key and key not in seen and len(fresh) < need:
                    seen.add(key)
                    used.append(raw["target"])
                    fresh.append(raw)
            goldens = await asyncio.gather(*(self._golden(op, language, raw) for raw in fresh))
            for raw, golden in zip(fresh, goldens, strict=True):
                if golden is not None:
                    cases.append(Case(id=f"c{len(cases) + 1:03d}", input=raw, golden=golden))
            failed = sum(1 for golden in goldens if golden is None)
            logger.info(
                "round %d of %d: asked %d inputs, received %d, %d dropped (duplicate, already "
                "used, empty or over the count), %d goldens failed; %d of %d cases",
                round_number,
                MAX_ROUNDS,
                need,
                len(received),
                len(received) - len(fresh),
                failed,
                len(cases),
                size,
            )
        if len(cases) < size:
            raise GenerationFailed(
                f"{language.value}/{operation.value}/{tier.value}: "
                f"only {len(cases)} of {size} cases after {MAX_ROUNDS} rounds"
            )
        return Dataset(
            language=language,
            operation=operation,
            tier=tier,
            reference=reference,
            created=now(),
            cases=cases[:size],
        )


def _kept_inputs(root: Path, language: Language, operation: Operation, tier: Tier) -> list[dict]:
    """The inputs of a tier file on disk; none when it is missing or unreadable."""
    try:
        return [case.input for case in load_dataset(root, language, operation, tier).cases]
    except DatasetMissing, OSError, ValueError:
        return []


async def generate_datasets(
    root: Path,
    languages: list[Language],
    operations: list[Operation],
    tiers: list[Tier],
    *,
    reference: str,
    llm: OpenRouterLlm | None = None,
    api_key: str = "",
    force: bool = False,
    concurrency: int = 8,
    report: Callable[[str], None] = lambda line: None,
    transport: httpx.AsyncBaseTransport | None = None,
    busy_retries: int = 0,
) -> bool:
    """Generate each Language × Operation × Tier dataset under `root`, keeping an existing file
    unless `force`. `report` gets one line per dataset. True when none failed.

    `llm` is the reference model's client (an `OllamaLlm` for a local one), closed at the end;
    without one, an OpenRouter client of `reference` with `api_key`, `transport` and
    `busy_retries` (how often its calls wait out OpenRouter's "try later" refusals). `reference`
    is the name recorded in each dataset.
    """
    if llm is None:
        llm = OpenRouterLlm(
            api_key,
            [reference],
            transport=transport,
            diagnostics=logger,
            busy_retries=busy_retries,
        )
    generator = _Generator(llm, asyncio.Semaphore(concurrency))
    ok = True

    def regenerated(tier: Tier, path: Path) -> bool:
        return tier in tiers and (force or not path.exists())

    async def tiers_of(language: Language, operation: Operation) -> None:
        """The tiers of one Language × Operation, in sequence, sharing their Targets with each
        other, with the seed examples and with the tier files kept on disk.
        """
        nonlocal ok
        op = spec(operation)
        seen: set[str] = set()
        used: list[str] = []
        kept = [
            raw
            for tier in Tier
            if not regenerated(tier, dataset_path(root, language, operation, tier))
            for raw in _kept_inputs(root, language, operation, tier)
        ]
        for raw in [*op.seeds.get(language, []), *kept]:
            key = op.parse_input(raw).key()
            if key not in seen:
                seen.add(key)
                used.append(raw["target"])
        for tier in tiers:
            path = dataset_path(root, language, operation, tier)
            if not regenerated(tier, path):
                report(f"kept {path} (exists; --force to replace)")
                continue
            with context(f"gen {language.value}/{operation.value}/{tier.value}"):
                logger.info(
                    "generating %d cases with %s%s",
                    TIER_SIZES[tier],
                    reference,
                    " (replacing the file)" if path.exists() else "",
                )
                try:
                    dataset = await generator.dataset(
                        language, operation, tier, reference, seen, used
                    )
                    written = save_dataset(root, dataset)
                except GenerationFailed as exc:
                    ok = False
                    logger.error("failed with %s: %s", reference, exc)
                    report(f"failed {exc}")
                    continue
                except Exception:  # noqa: BLE001 -- a bug fails this slot, the others go on
                    ok = False
                    logger.exception("failed with %s: unexpected error", reference)
                    report(
                        f"failed {language.value}/{operation.value}/{tier.value}: unexpected error"
                    )
                    continue
                logger.info("wrote %s (%d cases)", written, len(dataset.cases))
            report(f"wrote {written} ({len(dataset.cases)} cases)")

    try:
        await asyncio.gather(*(tiers_of(lang, op) for lang in languages for op in operations))
    finally:
        await llm.aclose()
    return ok
