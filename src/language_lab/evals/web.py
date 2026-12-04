"""The evaluator's web UI: one page and a small JSON API, served on loopback by `serve`.

- `GET /api/datasets`: all 36 dataset slots: missing, ready, invalid, generating or failed.
- `GET /api/datasets/{lang}/{op}/{tier}`: one dataset with its cases; 404 when there is none.
- `PUT …/cases/{id}`, `POST …/cases`, `DELETE …/cases/{id}`: edit a case, validated against the
  Operation (422 naming the field, nothing saved); 409 while the slot is generating.
- `DELETE /api/datasets/{lang}/{op}/{tier}`: remove the slot's file; 404 when there is none,
  409 while the slot is generating. Past runs keep their own copies.
- `POST …/answer`: `{input, reference}`, the reference model's answer to `input`, not saved.
- `POST …/generate`: `{force, reference}`, generate the slot with the reference model in the
  background. `reference` defaults to `openai/gpt-6-luna` in both; any model id works,
  `ollama/<name>` too.
- `GET /api/models`: OpenRouter's structured-output models, then Ollama's installed ones (as
  `ollama/<name>`), for the model pickers; either alone when the other can't be read.
- `POST /api/runs`: start a run in the background; 422 naming any missing dataset.
- `GET /api/runs`: every run, newest first, live progress for running ones.
- `GET /api/runs/{id}`: one run with its results and summary; 404 when unknown.

A request whose Host isn't loopback is refused, and so is a POST whose Origin isn't its own
Host, so no other site can start a (paid) run. Each API request (method, path, status, ms), the
start and end of background runs and generations, and every failure's reason go to the
evaluator's console log (`language_lab.evals.log`), never to the browser.
"""

import logging
import time
from collections.abc import Awaitable, Callable
from enum import StrEnum
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from language_lab.domain.catalog import Language
from language_lab.domain.errors import AppError
from language_lab.evals.datasets import (
    REFERENCE_MODEL,
    CaseInvalid,
    Dataset,
    DatasetMissing,
    DatasetSlot,
    Operation,
    SlotState,
    Tier,
    UnknownCase,
    add_case,
    dataset_path,
    delete_case,
    delete_dataset,
    list_slots,
    load_dataset,
    load_datasets,
    replace_case,
    validate_input,
)
from language_lab.evals.judge import Judge
from language_lab.evals.log import context, logger
from language_lab.evals.models import ModelInfo
from language_lab.evals.runner import (
    DEFAULT_CONCURRENCY,
    CandidateFactory,
    Run,
    RunInfo,
    RunStatus,
    execute,
    list_runs,
    load_run,
    new_run,
)

STATIC = files("language_lab.evals") / "static"
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
# A saved run still "running" that this server isn't running: its process ended mid-run
INTERRUPTED = "interrupted"

type JudgeFactory = Callable[[str], Judge]
type ModelLister = Callable[[], Awaitable[list[ModelInfo]]]
# Generate one slot: (language, operation, tier, force, reference, report) -> True when it
# succeeded
type DatasetGenerator = Callable[
    [Language, Operation, Tier, bool, str, Callable[[str], None]], Awaitable[bool]
]
# The reference model's answer to one input, on the wire: (language, operation, reference,
# input); raises AppError when it fails
type Answerer = Callable[[Language, Operation, str, dict[str, Any]], Awaitable[dict[str, Any]]]
type Slot = tuple[Language, Operation, Tier]

GENERATION_FAILED = "generation failed"


async def _no_generator(*_: object) -> bool:
    raise RuntimeError("dataset generation isn't available")


async def _no_answerer(*_: object) -> dict[str, Any]:
    raise RuntimeError("the reference model isn't available")


async def _no_local_models() -> list[ModelInfo]:
    return []


def _model_id(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("a model id, not blank")
    return value


type ModelId = Annotated[str, AfterValidator(_model_id)]


class CaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: Any
    golden: Any


class AnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: Any
    reference: ModelId = REFERENCE_MODEL


class GenerateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False
    reference: ModelId = REFERENCE_MODEL


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: Tier
    models: list[str] = Field(min_length=1)
    languages: list[Language] = Field(default_factory=lambda: list(Language), min_length=1)
    operations: list[Operation] = Field(default_factory=lambda: list(Operation), min_length=1)
    judge: str = Field(REFERENCE_MODEL, min_length=1)

    @field_validator("models")
    @classmethod
    def _no_blank_models(cls, models: list[str]) -> list[str]:
        models = [model.strip() for model in models if model.strip()]
        if not models:
            raise ValueError("at least one model")
        return models

    @field_validator("languages", "operations")
    @classmethod
    def _once_each(cls, values: list[StrEnum]) -> list[StrEnum]:
        return list(dict.fromkeys(values))  # a repeat would run, and pay for, every case twice


def _hostname(host: str) -> str:
    return urlsplit(f"//{host}").hostname or ""


def _permitted(request: Request) -> bool:
    host = request.headers.get("host", "")
    if _hostname(host) not in _LOOPBACK:
        return False
    if request.method != "GET":
        origin = request.headers.get("origin")
        if origin is None or urlsplit(origin).netloc != host:
            return False
    return True


def create_eval_app(
    root: Path,
    *,
    candidate: CandidateFactory,
    judge: JudgeFactory,
    list_models: ModelLister,
    list_local_models: ModelLister = _no_local_models,
    generate: DatasetGenerator = _no_generator,
    answer: Answerer = _no_answerer,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> FastAPI:
    """The UI over the data under `root`. `candidate(model)` and `judge(model)` build what a run
    calls; `list_models()` (OpenRouter's) and `list_local_models()` (Ollama's) feed the pickers;
    `generate` writes one dataset slot and `answer` asks a reference model, both for the
    dataset editor.
    """
    app = FastAPI(title="LanguageLab evaluator", docs_url=None, redoc_url=None, openapi_url=None)
    active: dict[str, Run] = {}
    models_cache: list[ModelInfo] = []
    # Generation state lives here only: after a restart a slot is missing or ready, never stuck
    generating: set[Slot] = set()
    failed: dict[Slot, str] = {}

    @app.middleware("http")
    async def loopback_only(request: Request, call_next: Callable) -> Response:
        if not _permitted(request):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        return await call_next(request)

    # Added after loopback_only, so it wraps it and logs refused requests too
    @app.middleware("http")
    async def request_log(request: Request, call_next: Callable) -> Response:
        path = request.url.path
        started = time.monotonic()
        with context("api"):
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("%s %s failed: unexpected error", request.method, path)
                raise
            ms = round((time.monotonic() - started) * 1000, 1)
            level = logging.INFO if path.startswith("/api/") else logging.DEBUG
            logger.log(level, "%s %s %d %s ms", request.method, path, response.status_code, ms)
        return response

    def shown(run: Run) -> Run:
        if run.status == RunStatus.RUNNING and run.id not in active:
            return run.model_copy(update={"status": RunStatus.FAILED, "error": INTERRUPTED})
        return run

    def shown_info(info: RunInfo) -> RunInfo:
        if info.status == RunStatus.RUNNING and info.id not in active:
            return info.model_copy(update={"status": RunStatus.FAILED})
        return info

    def slot_of(language: str, operation: str, tier: str) -> Slot:
        try:
            return Language(language), Operation(operation), Tier(tier)
        except ValueError:
            raise HTTPException(404, "unknown dataset") from None

    def editable(slot: Slot) -> None:
        # Any tier of the Language × Operation: a generation excludes its siblings' Targets
        language, operation, _ = slot
        if any((language, operation, tier) in generating for tier in Tier):
            raise HTTPException(409, "a dataset of this language and operation is being generated")

    def edited(slot: Slot, change: Callable[[], Dataset]) -> Dataset:
        dataset = edit(change)
        failed.pop(slot, None)  # the file is good again: a stale failure no longer applies
        return dataset

    def edit(change: Callable[[], Dataset]) -> Dataset:
        try:
            return change()
        except DatasetMissing:
            raise HTTPException(404, "no such dataset") from None
        except UnknownCase:
            raise HTTPException(404, "no such case") from None
        except CaseInvalid as exc:
            raise HTTPException(422, str(exc)) from None
        except OSError, ValueError:
            raise HTTPException(409, "the dataset file can't be read; regenerate it") from None

    @app.get("/api/datasets")
    async def datasets() -> list[DatasetSlot]:
        slots = list_slots(root)
        for slot in slots:
            key = (slot.language, slot.operation, slot.tier)
            if key in generating:
                slot.state = SlotState.GENERATING
            elif key in failed:
                slot.state = SlotState.FAILED
                slot.error = failed[key]
        return slots

    @app.get("/api/datasets/{language}/{operation}/{tier}")
    async def dataset(language: str, operation: str, tier: str) -> Dataset:
        return edit(lambda: load_dataset(root, *slot_of(language, operation, tier)))

    @app.put("/api/datasets/{language}/{operation}/{tier}/cases/{case_id}")
    async def put_case(
        language: str, operation: str, tier: str, case_id: str, body: CaseBody
    ) -> Dataset:
        slot = slot_of(language, operation, tier)
        editable(slot)
        return edited(slot, lambda: replace_case(root, *slot, case_id, body.input, body.golden))

    @app.post("/api/datasets/{language}/{operation}/{tier}/cases", status_code=201)
    async def post_case(language: str, operation: str, tier: str, body: CaseBody) -> Dataset:
        slot = slot_of(language, operation, tier)
        editable(slot)
        return edited(slot, lambda: add_case(root, *slot, body.input, body.golden))

    @app.delete("/api/datasets/{language}/{operation}/{tier}/cases/{case_id}")
    async def remove_case(language: str, operation: str, tier: str, case_id: str) -> Dataset:
        slot = slot_of(language, operation, tier)
        editable(slot)
        return edited(slot, lambda: delete_case(root, *slot, case_id))

    @app.delete("/api/datasets/{language}/{operation}/{tier}")
    async def remove_dataset(language: str, operation: str, tier: str) -> DatasetSlot:
        slot = slot_of(language, operation, tier)
        editable(slot)
        try:
            path = delete_dataset(root, *slot)
        except DatasetMissing:
            raise HTTPException(404, "no such dataset") from None
        failed.pop(slot, None)
        logger.info("deleted %s", path)
        return next(s for s in list_slots(root) if (s.language, s.operation, s.tier) == slot)

    @app.post("/api/datasets/{language}/{operation}/{tier}/answer")
    async def ask_reference(
        language: str, operation: str, tier: str, body: AnswerBody
    ) -> dict[str, Any]:
        lang, op, _ = slot_of(language, operation, tier)
        try:
            raw = validate_input(op, body.input)
        except CaseInvalid as exc:
            raise HTTPException(422, str(exc)) from None
        with context(f"ask {lang.value}/{op.value}"):
            try:
                golden = await answer(lang, op, body.reference, raw)
            except AppError as exc:
                logger.warning("reference answer of %s failed: %s", body.reference, exc.code.value)
                raise HTTPException(502, exc.code.value) from None
            except Exception:  # noqa: BLE001 -- shown as a code, never as upstream text
                logger.exception("reference answer of %s failed: unexpected error", body.reference)
                raise HTTPException(502, "reference_failed") from None
        return {"golden": golden}

    @app.post("/api/datasets/{language}/{operation}/{tier}/generate", status_code=202)
    async def start_generation(
        language: str, operation: str, tier: str, body: GenerateBody, background: BackgroundTasks
    ) -> DatasetSlot:
        slot = slot_of(language, operation, tier)
        editable(slot)
        if not body.force and dataset_path(root, *slot).exists():
            raise HTTPException(409, "the dataset exists; regenerate it to replace it")
        generating.add(slot)
        failed.pop(slot, None)

        name = f"{slot[0].value}/{slot[1].value}/{slot[2].value}"

        async def go() -> None:
            failures: list[str] = []

            def report(line: str) -> None:
                if line.startswith("failed "):
                    failures.append(line.removeprefix("failed "))

            with context(f"gen {name}"):
                logger.info(
                    "background generation started with %s%s",
                    body.reference,
                    " (force)" if body.force else "",
                )
                try:
                    ok = await generate(*slot, body.force, body.reference, report)
                except Exception:  # noqa: BLE001 -- kept as a state; the traceback is logged
                    logger.exception("background generation failed: unexpected error")
                    ok = False
                finally:
                    generating.discard(slot)
                if ok:
                    logger.info("background generation finished")
                else:
                    failed[slot] = "; ".join(failures) or GENERATION_FAILED
                    logger.error("background generation failed: %s", failed[slot])

        background.add_task(go)
        return next(
            s.model_copy(update={"state": SlotState.GENERATING})
            for s in list_slots(root)
            if (s.language, s.operation, s.tier) == slot
        )

    @app.get("/api/models")
    async def models() -> list[ModelInfo]:
        # OpenRouter's list is cached once read; Ollama's is read each time (local, cheap,
        # and a model pulled meanwhile shows up)
        hosted_ok = bool(models_cache)
        if not hosted_ok:
            try:
                models_cache.extend(await list_models())
                hosted_ok = True
            except Exception as exc:  # noqa: BLE001 -- the picker still takes typed model ids
                logger.warning(
                    "OpenRouter's model list can't be read: %s: %s", type(exc).__name__, exc
                )
        try:
            local = await list_local_models()
        except Exception as exc:  # noqa: BLE001 -- most setups have no Ollama
            logger.info(
                "Ollama's model list can't be read (is Ollama running?): %s: %s",
                type(exc).__name__,
                exc,
            )
            if not hosted_ok:
                raise HTTPException(502, "no model list can be read") from None
            local = []
        return [*models_cache, *local]

    @app.post("/api/runs", status_code=202)
    async def start(body: RunRequest, background: BackgroundTasks) -> RunInfo:
        try:
            loaded = load_datasets(root, body.languages, body.operations, body.tier)
        except DatasetMissing as exc:
            raise HTTPException(422, str(exc)) from None
        run = new_run(body.tier, body.models, loaded, body.judge)
        active[run.id] = run

        async def go() -> None:
            with context(f"run {run.id}"):
                logger.info("background run started")
                try:
                    await execute(
                        root,
                        run,
                        loaded,
                        candidate=candidate,
                        judge=judge(body.judge),
                        concurrency=concurrency,
                    )
                except Exception:  # noqa: BLE001 -- a background task has no caller to tell
                    logger.exception("background run failed: unexpected error")
                else:
                    level = logging.INFO if run.status == RunStatus.DONE else logging.ERROR
                    logger.log(level, "background run finished: %s", run.status.value)
                finally:
                    active.pop(run.id, None)

        background.add_task(go)
        return run.info()

    @app.get("/api/runs")
    async def runs() -> list[RunInfo]:
        saved = [
            active[info.id].info() if info.id in active else shown_info(info)
            for info in list_runs(root)
        ]
        known = {info.id for info in saved}
        live = [run.info() for run in active.values() if run.id not in known]
        return sorted([*live, *saved], key=lambda info: info.id, reverse=True)

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str) -> Run:
        if run_id in active:
            return active[run_id]
        run = load_run(root, run_id)
        if run is None:
            raise HTTPException(404, "unknown run")
        return shown(run)

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    page = (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/", include_in_schema=False)
    async def index() -> HTMLResponse:
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    return app
