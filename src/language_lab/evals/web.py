"""The evaluator's web UI: one page and a small JSON API, served on loopback by `serve`.

- `GET /api/datasets`: the datasets under `--dir`.
- `GET /api/models`: OpenRouter's structured-output models, for the candidate picker.
- `POST /api/runs`: start a run in the background; 422 naming any missing dataset.
- `GET /api/runs`: every run, newest first, live progress for running ones.
- `GET /api/runs/{id}`: one run with its results and summary; 404 when unknown.

A request whose Host isn't loopback is refused, and so is a POST whose Origin isn't its own
Host, so no other site can start a (paid) run. Nothing is logged (AD-15).
"""

from collections.abc import Awaitable, Callable
from enum import StrEnum
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from language_lab.domain.catalog import Language
from language_lab.evals.datasets import (
    REFERENCE_MODEL,
    DatasetInfo,
    DatasetMissing,
    Operation,
    Tier,
    list_datasets,
    load_datasets,
)
from language_lab.evals.judge import Judge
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
    concurrency: int = DEFAULT_CONCURRENCY,
) -> FastAPI:
    """The UI over the data under `root`. `candidate(model)` and `judge(model)` build what a run
    calls; `list_models()` feeds the picker.
    """
    app = FastAPI(title="LanguageLab evaluator", docs_url=None, redoc_url=None, openapi_url=None)
    active: dict[str, Run] = {}
    models_cache: list[ModelInfo] = []

    @app.middleware("http")
    async def loopback_only(request: Request, call_next: Callable) -> Response:
        if not _permitted(request):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        return await call_next(request)

    def shown(run: Run) -> Run:
        if run.status == RunStatus.RUNNING and run.id not in active:
            return run.model_copy(update={"status": RunStatus.FAILED, "error": INTERRUPTED})
        return run

    def shown_info(info: RunInfo) -> RunInfo:
        if info.status == RunStatus.RUNNING and info.id not in active:
            return info.model_copy(update={"status": RunStatus.FAILED})
        return info

    @app.get("/api/datasets")
    async def datasets() -> list[DatasetInfo]:
        return list_datasets(root)

    @app.get("/api/models")
    async def models() -> list[ModelInfo]:
        if not models_cache:
            try:
                models_cache.extend(await list_models())
            except Exception:  # noqa: BLE001 -- the picker still takes typed model ids
                raise HTTPException(502, "OpenRouter's model list can't be read") from None
        return models_cache

    @app.post("/api/runs", status_code=202)
    async def start(body: RunRequest, background: BackgroundTasks) -> RunInfo:
        try:
            loaded = load_datasets(root, body.languages, body.operations, body.tier)
        except DatasetMissing as exc:
            raise HTTPException(422, str(exc)) from None
        run = new_run(body.tier, body.models, loaded, body.judge)
        active[run.id] = run

        async def go() -> None:
            try:
                await execute(
                    root,
                    run,
                    loaded,
                    candidate=candidate,
                    judge=judge(body.judge),
                    concurrency=concurrency,
                )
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
