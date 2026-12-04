"""Runs: every candidate model on every Case of a Tier's datasets, graded by the judge.

A candidate is the app's `Llm` port over that one model (no fallback list), so a run measures the
production prompts and schemas. A candidate's failure (`llm_failed`, `llm_invalid_output`, ...)
scores 0 with its error code and never reaches the judge. A call OpenRouter refused for account
reasons even after waiting (`LlmUnavailable`) is `infra_failed`: the model never saw it, so it
is not scored, left out of means and counted apart. A judge failure leaves the score null
(`judge_failed`): it is left out of means and counted apart. At most `concurrency` cases are in
flight, each one call at a time. Latency is the candidate call's wall time, less the time it
spent waiting out OpenRouter's "try later" refusals (see `counted_sleep`).

A model's mean, per Language × Operation cell and overall, is over its scored cases, failures
included as 0 (infra and judge failures are not scored). Models are ranked by mean in each
cell and overall, ties sharing a rank. Next to the mean are its `total` (the sum of the scored
cases' scores) and `max_total` (5 × scored), so runs with different failure counts still
compare, and `latency_ms_mean` over every case but infra failures. A run's `leaderboard` is the
overall ranking in short, for the runs list. A done run's summary is recomputed from its
results whenever it is loaded, so older files show the newer aggregates too.

Runs are saved to `<dir>/runs/{run_id}.json`. Progress and every failure's reason go to the
evaluator's console log (`language_lab.evals.log`), never into the run file.
"""

import asyncio
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from language_lab.adapters.openrouter import LlmUnavailable
from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.evals.datasets import Dataset, Operation, Tier, now
from language_lab.evals.judge import MAX_SCORE, Judge
from language_lab.evals.log import context, logger
from language_lab.evals.operations import spec
from language_lab.ports.llm import Llm

DEFAULT_CONCURRENCY = 8
JUDGE_FAILED = "judge_failed"
INFRA_FAILED = "infra_failed"
FAILED_SCORE = 0

_RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")

# Seconds the current case spent waiting out "try later" refusals; each case is its own task
_slept: ContextVar[float] = ContextVar("slept", default=0.0)

type Sleep = Callable[[float], Awaitable[None]]
type CandidateFactory = Callable[[str], Llm]
type Progress = Callable[[Run], None]


class RunStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseResult(_Record):
    model: str
    language: Language
    operation: Operation
    case_id: str
    input: dict[str, Any]
    golden: dict[str, Any]
    answer: dict[str, Any] | None
    score: int | None
    rationale: str | None
    error: str | None
    latency_ms: float | None


class _Stats(_Record):
    model: str
    cases: int
    scored: int
    failures: int  # candidate failures, scored 0
    judge_failures: int  # not scored
    infra_failures: int = 0  # OpenRouter refused the call: not scored (older runs have none)
    mean: float | None
    rank: int | None
    total: int = 0  # sum of the scored cases' scores (older files: recomputed on load)
    max_total: int = 0  # MAX_SCORE × scored
    latency_ms_mean: float | None = None  # over every case but infra failures


class Cell(_Stats):
    language: Language
    operation: Operation


class ModelSummary(_Stats):
    pass


class Summary(_Record):
    models: list[ModelSummary]  # in rank order
    cells: list[Cell]  # Language, Operation, then rank order


class Standing(_Record):
    """One model's overall place in a run, for the runs list."""

    model: str
    rank: int | None
    mean: float | None
    total: int
    max_total: int


class RunInfo(_Record):
    id: str
    created: str
    finished: str | None
    status: RunStatus
    tier: Tier
    models: list[str]
    languages: list[Language]
    operations: list[Operation]
    judge: str
    total: int
    completed: int
    leaderboard: list[Standing] = []  # in rank order, once the run is done


class Run(RunInfo):
    results: list[CaseResult]
    summary: Summary | None
    error: str | None

    def info(self) -> RunInfo:
        return RunInfo.model_validate(self.model_dump(include=set(RunInfo.model_fields)))


def counted_sleep(sleep: Sleep = asyncio.sleep) -> Sleep:
    """A `sleep` for a candidate's `OpenRouterLlm` that adds each wait to the current case's
    count, so the runner leaves account waits out of the model's latency.
    """

    async def wrapped(seconds: float) -> None:
        _slept.set(_slept.get() + seconds)
        await sleep(seconds)

    return wrapped


def new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{secrets.token_hex(3)}"


def is_run_id(value: str) -> bool:
    return bool(_RUN_ID.fullmatch(value))


def new_run(tier: Tier, models: list[str], datasets: list[Dataset], judge: str) -> Run:
    """A running Run of `models` (de-duplicated, in order) over `datasets`, nothing done yet."""
    models = list(dict.fromkeys(models))
    return Run(
        id=new_run_id(),
        created=now(),
        finished=None,
        status=RunStatus.RUNNING,
        tier=tier,
        models=models,
        languages=list(dict.fromkeys(d.language for d in datasets)),
        operations=list(dict.fromkeys(d.operation for d in datasets)),
        judge=judge,
        total=len(models) * sum(len(d.cases) for d in datasets),
        completed=0,
        results=[],
        summary=None,
        error=None,
    )


def _mean(scores: list[int]) -> float | None:
    return round(sum(scores) / len(scores), 3) if scores else None


def _stats(results: list[CaseResult]) -> dict[str, Any]:
    scores = [r.score for r in results if r.score is not None]
    latencies = [
        r.latency_ms for r in results if r.latency_ms is not None and r.error != INFRA_FAILED
    ]
    return {
        "cases": len(results),
        "scored": len(scores),
        "failures": sum(1 for r in results if r.score == FAILED_SCORE and r.error),
        "judge_failures": sum(1 for r in results if r.error == JUDGE_FAILED),
        "infra_failures": sum(1 for r in results if r.error == INFRA_FAILED),
        "mean": _mean(scores),
        "total": sum(scores),
        "max_total": MAX_SCORE * len(scores),
        "latency_ms_mean": round(sum(latencies) / len(latencies), 1) if latencies else None,
    }


def _ranked[S: _Stats](rows: Iterable[S]) -> list[S]:
    """`rows` by mean, best first (no mean last), each with its competition rank."""
    ordered = sorted(rows, key=lambda s: (s.mean is None, -(s.mean or 0.0)))
    ranked: list[S] = []
    for index, row in enumerate(ordered):
        if row.mean is None:
            rank = None
        elif ranked and ranked[-1].mean == row.mean:
            rank = ranked[-1].rank
        else:
            rank = index + 1
        ranked.append(row.model_copy(update={"rank": rank}))
    return ranked


def summarize(
    results: list[CaseResult],
    models: list[str],
    languages: list[Language],
    operations: list[Operation],
) -> Summary:
    def of(model: str, language: Language | None = None, operation: Operation | None = None):
        return [
            r
            for r in results
            if r.model == model
            and (language is None or r.language == language)
            and (operation is None or r.operation == operation)
        ]

    cells = [
        cell
        for language in languages
        for operation in operations
        for cell in _ranked(
            Cell(
                model=model,
                language=language,
                operation=operation,
                rank=None,
                **_stats(of(model, language, operation)),
            )
            for model in models
        )
    ]
    overall = _ranked(ModelSummary(model=m, rank=None, **_stats(of(m))) for m in models)
    return Summary(models=overall, cells=cells)


def leaderboard(summary: Summary) -> list[Standing]:
    return [
        Standing(model=m.model, rank=m.rank, mean=m.mean, total=m.total, max_total=m.max_total)
        for m in summary.models
    ]


def resummarize(run: Run) -> Run:
    """`run` with its summary and leaderboard computed from its results, when it is done."""
    if run.status == RunStatus.DONE:
        run.summary = summarize(run.results, run.models, run.languages, run.operations)
        run.leaderboard = leaderboard(run.summary)
    return run


def _order(result: CaseResult, run: Run) -> tuple[int, int, int, str]:
    return (
        run.models.index(result.model),
        run.languages.index(result.language),
        run.operations.index(result.operation),
        result.case_id,
    )


async def _close(resource: object) -> None:
    close = getattr(resource, "aclose", None)
    if close is not None:
        await close()


async def execute(
    root: Path,
    run: Run,
    datasets: list[Dataset],
    *,
    candidate: CandidateFactory,
    judge: Judge,
    concurrency: int = DEFAULT_CONCURRENCY,
    on_progress: Progress | None = None,
) -> Run:
    """Run every model of `run` on every Case of `datasets`, grade each answer with `judge`,
    and save `run` under `root` when it starts and when it ends. Closes the candidates and the
    judge. Updates `run` in place as cases finish and returns it.
    """
    with context(f"run {run.id}"):
        logger.info(
            "starting: tier %s, models %s, judge %s, languages %s, operations %s, %d cases",
            run.tier.value,
            ",".join(run.models),
            run.judge,
            ",".join(language.value for language in run.languages),
            ",".join(operation.value for operation in run.operations),
            run.total,
        )
        return await _execute(
            root,
            run,
            datasets,
            candidate=candidate,
            judge=judge,
            concurrency=concurrency,
            on_progress=on_progress,
        )


async def _execute(
    root: Path,
    run: Run,
    datasets: list[Dataset],
    *,
    candidate: CandidateFactory,
    judge: Judge,
    concurrency: int,
    on_progress: Progress | None,
) -> Run:
    save_run(root, run)
    candidates = {model: candidate(model) for model in run.models}
    limit = asyncio.Semaphore(concurrency)

    async def one(model: str, dataset: Dataset, index: int) -> None:
        case = dataset.cases[index]
        cell = f"{dataset.language.value}/{dataset.operation.value} {case.id}"
        with context(f"run {run.id} {model} {cell}"):
            await graded(model, dataset, index, cell)

    async def graded(model: str, dataset: Dataset, index: int, cell: str) -> None:
        case = dataset.cases[index]
        op = spec(dataset.operation)
        result: dict[str, Any] = {
            "model": model,
            "language": dataset.language,
            "operation": dataset.operation,
            "case_id": case.id,
            "input": case.input,
            "golden": case.golden,
            "answer": None,
            "score": None,
            "rationale": None,
            "error": None,
            "latency_ms": None,
        }
        async with limit:
            _slept.set(0.0)
            started = time.monotonic()
            try:
                answer = await op.answer(candidates[model], dataset.language, case.input)
            except LlmUnavailable:
                result.update(error=INFRA_FAILED)  # not the model's doing: not scored
            except AppError as exc:
                result.update(score=FAILED_SCORE, error=exc.code.value)
            except Exception:  # noqa: BLE001 -- any candidate failure is a 0, never a crash
                logger.exception("%s: unexpected error in the candidate call", model)
                result.update(score=FAILED_SCORE, error=ErrorCode.INTERNAL_ERROR.value)
            else:
                result["answer"] = answer
            elapsed = time.monotonic() - started - _slept.get()  # the model's time, not waits
            result["latency_ms"] = round(max(elapsed, 0.0) * 1000, 1)
            if result["answer"] is not None:
                with context(f"run {run.id} judge {run.judge} {cell} (of {model})"):
                    try:
                        verdict = await judge.grade(
                            dataset.language, dataset.operation, case.input, case.golden, answer
                        )
                    except AppError as exc:
                        logger.warning("judge %s failed: %s", run.judge, exc.code.value)
                        result["error"] = JUDGE_FAILED
                    except Exception as exc:  # noqa: BLE001 -- not scored, counted apart
                        logger.warning(
                            "judge %s failed: %s: %s", run.judge, type(exc).__name__, exc
                        )
                        result["error"] = JUDGE_FAILED
                    else:
                        result.update(score=verdict.score, rationale=verdict.rationale)
        run.results.append(CaseResult.model_validate(result))
        run.completed += 1
        progress = f"[{run.completed}/{run.total}]"
        if result["error"] == INFRA_FAILED:
            logger.warning(
                "%s %s: infra_failed: OpenRouter refused the call, not counted against the model "
                "(%s ms)",
                progress,
                model,
                result["latency_ms"],
            )
        elif result["answer"] is None:
            logger.warning(
                "%s %s: failed: %s, score %s (%s ms)",
                progress,
                model,
                result["error"],
                result["score"],
                result["latency_ms"],
            )
        elif result["error"] == JUDGE_FAILED:
            logger.warning("%s %s: answered, not scored: %s", progress, model, JUDGE_FAILED)
        else:
            logger.info(
                "%s %s: score %s (%s ms)", progress, model, result["score"], result["latency_ms"]
            )
        if on_progress is not None:
            on_progress(run)

    try:
        await asyncio.gather(
            *(
                one(model, dataset, index)
                for model in run.models
                for dataset in datasets
                for index in range(len(dataset.cases))
            )
        )
        run.results.sort(key=lambda r: _order(r, run))
        run.summary = summarize(run.results, run.models, run.languages, run.operations)
        run.leaderboard = leaderboard(run.summary)
        run.status = RunStatus.DONE
        for m in run.summary.models:
            logger.info(
                "done: #%s %s mean %s, total %d/%d, %d scored, %d failed, %d judge failures, "
                "%d infra",
                "-" if m.rank is None else m.rank,
                m.model,
                "-" if m.mean is None else f"{m.mean:.2f}",
                m.total,
                m.max_total,
                m.scored,
                m.failures,
                m.judge_failures,
                m.infra_failures,
            )
    except Exception:  # noqa: BLE001 -- a bug fails the run, recorded in the file as a code
        logger.exception("run failed: unexpected error")
        run.status = RunStatus.FAILED
        run.error = ErrorCode.INTERNAL_ERROR.value
    finally:
        run.finished = now()
        try:
            for llm in candidates.values():
                await _close(llm)
            await _close(judge)
        finally:
            save_run(root, run)
    return run


def runs_dir(root: Path) -> Path:
    return root / "runs"


def save_run(root: Path, run: Run) -> Path:
    path = runs_dir(root) / f"{run.id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_run(root: Path, run_id: str) -> Run | None:
    """The saved run, or None when `run_id` isn't a run id or names no file."""
    if not is_run_id(run_id):
        return None
    path = runs_dir(root) / f"{run_id}.json"
    if not path.is_file():
        return None
    return resummarize(Run.model_validate_json(path.read_text(encoding="utf-8")))


def list_runs(root: Path) -> list[RunInfo]:
    """Every saved run, newest first; a file that can't be read as a run is skipped."""
    paths = sorted(runs_dir(root).glob("*.json"), reverse=True)
    infos = []
    for path in paths:
        if not is_run_id(path.stem):
            continue
        try:
            run = resummarize(Run.model_validate_json(path.read_text(encoding="utf-8")))
        except OSError, ValueError:  # unreadable or not a run: skipped, never a crash
            continue
        infos.append(run.info())
    return infos
