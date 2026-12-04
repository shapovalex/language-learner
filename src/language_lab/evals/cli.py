"""`language-lab-eval`: generate golden datasets, run candidate models, list runs and models, and
serve the evaluator's UI.

    language-lab-eval datasets [--language L]... [--operation O]... [--tier T]... [--force]
    language-lab-eval run --tier T --models a/x,b/y [--language L]... [--operation O]...
    language-lab-eval runs
    language-lab-eval models [--search TEXT]
    language-lab-eval serve [--port 8788]

Every command takes `-v/--verbose`; `datasets`, `run` and `serve` take `--concurrency N` and
`--busy-retries N` (how often a call refused by OpenRouter's rate limit or in-flight budget is
waited out and retried; 0 never). A model id `ollama/<name>` is a local Ollama model
(`language_lab.evals.ollama`), at `--ollama-url`, else `OLLAMA_HOST`, else localhost:11434.
The OpenRouter key is `OPENROUTER_API_KEY`, read through the app's own config (`load_settings`),
and needed only when an OpenRouter model is used: `serve` starts without it, and an OpenRouter
call then fails, saying why. Stdout is counts, model ids and scores only: never a prompt or
an answer (AD-15). Stderr is the console log (`language_lab.evals.log`): what the command is
doing and exactly why something failed; with `--verbose`, each request's prompts and each answer.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

import httpx
import uvicorn
from pydantic import ValidationError

from language_lab.adapters.openrouter import LlmUnavailable, OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.evals.datasets import (
    DEFAULT_DIR,
    REFERENCE_MODEL,
    DatasetMissing,
    Operation,
    Tier,
    load_datasets,
)
from language_lab.evals.generate import generate_datasets
from language_lab.evals.judge import OpenRouterJudge
from language_lab.evals.log import configure, logger
from language_lab.evals.models import ModelInfo, fetch_models
from language_lab.evals.ollama import OllamaLlm, fetch_ollama_models, is_ollama, ollama_url
from language_lab.evals.operations import spec
from language_lab.evals.runner import (
    DEFAULT_CONCURRENCY,
    Run,
    RunStatus,
    counted_sleep,
    execute,
    list_runs,
    new_run,
)
from language_lab.evals.web import create_eval_app
from language_lab.settings import (
    ConfigError,
    active_config_path,
    config_path,
    describe_errors,
    load_settings,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8788
# How often a call waits out OpenRouter's rate limit or in-flight budget refusal and retries
DEFAULT_BUSY_RETRIES = 5
# Why an OpenRouter call fails under a `serve` started without a key: read once, at the start
KEYLESS_REASON = (
    "OPENROUTER_API_KEY was not set when the evaluator started; set it and restart serve"
)


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def eval_config_path() -> Path:
    """The `.env` the evaluator reads: the current mode's, or else the dev `./.env`.

    The evaluator is a development tool, usually run from the repository without
    `LANGUAGE_LAB_DEV`, where the only config is the dev one.
    """
    path = active_config_path()
    if not path.is_file() and config_path(dev=True).is_file():
        return config_path(dev=True)
    return path


def _read_key() -> tuple[str, str]:
    """`(key, why)`: `OPENROUTER_API_KEY` from the app's config, or `""` and why there is none."""
    path = eval_config_path()
    try:
        settings = load_settings(path)
    except ConfigError as exc:
        return "", str(exc)
    except ValidationError as exc:
        return "", "\n".join(describe_errors(exc))
    key = settings.openrouter_api_key.get_secret_value()
    if not key.strip():
        return "", f"OPENROUTER_API_KEY is empty in {path}; set it to evaluate OpenRouter models"
    return key, ""


def api_key() -> str:
    """`OPENROUTER_API_KEY` from the app's config; exits 1 with a message when it can't."""
    key, why = _read_key()
    if not key:
        _fail(why)
    return key


def key_for(models: Sequence[str]) -> str:
    """The key when any of `models` is an OpenRouter model (exits 1 without one), else `""`:
    a run or a generation with only `ollama/` models needs no key.
    """
    return api_key() if any(not is_ollama(model) for model in models) else ""


def _choices[E: (Language, Operation, Tier)](values: list[str] | None, kind: type[E]) -> list[E]:
    return [kind(v) for v in dict.fromkeys(values)] if values else list(kind)


def _positive(value: str) -> int:
    """An argparse type: an integer of at least 1 (a Semaphore of 0 would never start a call)."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {number}")
    return number


def _not_negative(value: str) -> int:
    """An argparse type: an integer of at least 0."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from None
    if number < 0:
        raise argparse.ArgumentTypeError(f"must be at least 0, not {number}")
    return number


def _models(value: str) -> list[str]:
    return list(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="language-lab-eval", description="Evaluate OpenRouter models on LanguageLab's tasks."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="log each request's prompts and each answer (DEBUG)",
    )

    def with_dir(sub: argparse.ArgumentParser) -> None:
        sub.add_argument(
            "--dir", type=Path, default=DEFAULT_DIR, help="data directory (default ./evals)"
        )

    def with_scope(sub: argparse.ArgumentParser) -> None:
        sub.add_argument(
            "--language", action="append", choices=[v.value for v in Language],
            help="repeatable; default all",
        )  # fmt: skip
        sub.add_argument(
            "--operation", action="append", choices=[v.value for v in Operation],
            help="repeatable; default all",
        )  # fmt: skip

    def with_ollama(sub: argparse.ArgumentParser) -> None:
        sub.add_argument(
            "--ollama-url",
            default=None,
            help="Ollama server for ollama/<name> models (default $OLLAMA_HOST, else "
            "http://localhost:11434)",
        )

    def with_concurrency(sub: argparse.ArgumentParser) -> None:
        with_ollama(sub)
        sub.add_argument(
            "--concurrency", type=_positive, default=DEFAULT_CONCURRENCY, help="calls in flight"
        )
        sub.add_argument(
            "--busy-retries",
            type=_not_negative,
            default=DEFAULT_BUSY_RETRIES,
            help="times to wait out and retry OpenRouter's rate limit or in-flight budget "
            f"refusal (default {DEFAULT_BUSY_RETRIES}; 0: no retry)",
        )

    datasets = commands.add_parser("datasets", help="generate golden datasets", parents=[common])
    with_dir(datasets)
    with_scope(datasets)
    datasets.add_argument(
        "--tier", action="append", choices=[v.value for v in Tier], help="repeatable; default all"
    )
    datasets.add_argument("--reference", default=REFERENCE_MODEL, help="reference model")
    datasets.add_argument("--force", action="store_true", help="replace existing datasets")
    with_concurrency(datasets)

    run = commands.add_parser(
        "run", help="run candidate models on a tier's datasets", parents=[common]
    )
    with_dir(run)
    with_scope(run)
    run.add_argument("--tier", required=True, choices=[v.value for v in Tier])
    run.add_argument(
        "--models", required=True, help="comma-separated model ids (OpenRouter, or ollama/<name>)"
    )
    run.add_argument("--judge", default=REFERENCE_MODEL, help="judge model")
    with_concurrency(run)

    runs = commands.add_parser("runs", help="list saved runs", parents=[common])
    with_dir(runs)

    models = commands.add_parser(
        "models",
        help="list OpenRouter models with structured outputs and Ollama's installed models",
        parents=[common],
    )
    models.add_argument("--search", default="", help="only ids or names containing this")
    with_ollama(models)

    serve = commands.add_parser("serve", help="serve the evaluator UI", parents=[common])
    with_dir(serve)
    serve.add_argument("--host", default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    with_concurrency(serve)
    return parser


def _mean(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def print_summary(run: Run) -> None:
    """The summary table: one row per model, overall then per Language × Operation."""
    if run.summary is None:
        return
    print(
        f"{'rank':>4}  {'model':<40} {'mean':>5} {'scored':>7} {'fail':>5} {'judge':>6} "
        f"{'infra':>6}"
    )
    for m in run.summary.models:
        rank = "-" if m.rank is None else str(m.rank)
        print(
            f"{rank:>4}  {m.model:<40} {_mean(m.mean):>5} {m.scored:>7} "
            f"{m.failures:>5} {m.judge_failures:>6} {m.infra_failures:>6}"
        )
    for language in run.languages:
        for operation in run.operations:
            print(f"\n{language.value} / {operation.value}")
            for c in run.summary.cells:
                if c.language == language and c.operation == operation:
                    rank = "-" if c.rank is None else str(c.rank)
                    print(
                        f"{rank:>4}  {c.model:<40} {_mean(c.mean):>5} {c.scored:>7} "
                        f"{c.failures:>5} {c.judge_failures:>6} {c.infra_failures:>6}"
                    )


class _KeylessLlm(OpenRouterLlm):
    """An OpenRouter model asked for while there is no key (only under `serve`): every call
    fails at once, logging why. The model never sees it, so a run counts it as infra.
    """

    def __init__(self, model: str, why: str) -> None:
        super().__init__("", [model], diagnostics=logger)
        self._why = why

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        logger.error("%s: not called: %s", self._named, self._why)
        raise LlmUnavailable


def _llm(
    key: str,
    model: str,
    transport: httpx.AsyncBaseTransport | None,
    busy_retries: int,
    *,
    ollama: str = "",
    candidate: bool = False,
) -> OpenRouterLlm:
    """`model` alone, its failures' reasons logged to the console: an `ollama/` model on the
    Ollama server at `ollama`, else an OpenRouter one, waiting out its "try later" refusals
    `busy_retries` times. A `candidate`'s waits are counted, so the runner leaves them out of
    its latency. An OpenRouter model without a `key` fails each call, saying why.
    """
    if is_ollama(model):
        return OllamaLlm(
            model,
            ollama or ollama_url(),
            transport=transport,
            diagnostics=logger,
            sleep=counted_sleep() if candidate else None,
        )
    if not key:
        return _KeylessLlm(model, KEYLESS_REASON)
    return OpenRouterLlm(
        key,
        [model],
        transport=transport,
        diagnostics=logger,
        busy_retries=busy_retries,
        sleep=counted_sleep() if candidate else None,
    )


def _datasets(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    key = key_for([args.reference])
    ollama = ollama_url(args.ollama_url)
    ok = asyncio.run(
        generate_datasets(
            args.dir,
            _choices(args.language, Language),
            _choices(args.operation, Operation),
            _choices(args.tier, Tier),
            reference=args.reference,
            llm=_llm(key, args.reference, transport, args.busy_retries, ollama=ollama),
            force=args.force,
            concurrency=args.concurrency,
            report=print,
        )
    )
    return 0 if ok else 1


def _run(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    models = _models(args.models)
    if not models:
        _fail("--models: give at least one model id")
    try:
        loaded = load_datasets(
            args.dir,
            _choices(args.language, Language),
            _choices(args.operation, Operation),
            Tier(args.tier),
        )
    except DatasetMissing as exc:
        _fail(f"{exc}; generate it with `language-lab-eval datasets`")
    key = key_for([*models, args.judge])
    ollama = ollama_url(args.ollama_url)
    run = new_run(Tier(args.tier), models, loaded, args.judge)
    asyncio.run(
        execute(
            args.dir,
            run,
            loaded,
            candidate=lambda model: _llm(
                key, model, transport, args.busy_retries, ollama=ollama, candidate=True
            ),
            judge=OpenRouterJudge(
                _llm(key, args.judge, transport, args.busy_retries, ollama=ollama)
            ),
            concurrency=args.concurrency,
        )
    )
    if run.status != RunStatus.DONE:
        _fail(f"run {run.id} failed: {run.error}")
    print_summary(run)
    print(f"\nsaved {args.dir / 'runs' / f'{run.id}.json'}")
    return 0


def _runs(args: argparse.Namespace) -> int:
    for info in list_runs(args.dir):
        print(
            f"{info.id}  {info.status.value:<8} {info.tier.value:<13} "
            f"{info.completed}/{info.total}  {','.join(info.models)}"
        )
    return 0


async def all_models(
    ollama: str, transport: httpx.AsyncBaseTransport | None = None
) -> list[ModelInfo]:
    """OpenRouter's structured-output models, then Ollama's installed ones. Either list alone
    when the other can't be read (logged); raises `RuntimeError` when neither can.
    """
    hosted, local = await asyncio.gather(
        fetch_models(transport), fetch_ollama_models(ollama, transport), return_exceptions=True
    )
    if isinstance(hosted, BaseException):
        logger.warning(
            "OpenRouter's model list can't be read: %s: %s", type(hosted).__name__, hosted
        )
    if isinstance(local, BaseException):
        logger.info(
            "Ollama's model list can't be read at %s (is Ollama running?): %s: %s",
            ollama,
            type(local).__name__,
            local,
        )
    if isinstance(hosted, BaseException) and isinstance(local, BaseException):
        raise RuntimeError("neither OpenRouter's nor Ollama's model list can be read")
    return [
        *([] if isinstance(hosted, BaseException) else hosted),
        *([] if isinstance(local, BaseException) else local),
    ]


def _list_models(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    try:
        found = asyncio.run(all_models(ollama_url(args.ollama_url), transport))
    except RuntimeError as exc:
        _fail(str(exc))
    needle = args.search.casefold()
    for model in found:
        if needle in model.id.casefold() or needle in model.name.casefold():
            print(
                f"{model.id:<50} in {model.prompt_price or '?'} out {model.completion_price or '?'}"
            )
    return 0


def _serve(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    key, why = _read_key()
    if not key:
        logger.warning("%s; only ollama/ models can be called: set it and restart serve", why)
    ollama = ollama_url(args.ollama_url)

    def llm(model: str, *, candidate: bool = False) -> OpenRouterLlm:
        return _llm(key, model, transport, args.busy_retries, ollama=ollama, candidate=candidate)

    async def generate(
        language: Language,
        operation: Operation,
        tier: Tier,
        force: bool,
        reference: str,
        report: Callable[[str], None],
    ) -> bool:
        return await generate_datasets(
            args.dir,
            [language],
            [operation],
            [tier],
            reference=reference,
            llm=llm(reference),
            force=force,
            concurrency=args.concurrency,
            report=report,
        )

    async def answer(
        language: Language, operation: Operation, reference: str, raw: dict[str, Any]
    ) -> dict[str, Any]:
        client = llm(reference)
        try:
            return await spec(operation).answer(client, language, raw)
        finally:
            await client.aclose()

    app = create_eval_app(
        args.dir,
        candidate=lambda model: llm(model, candidate=True),
        judge=lambda model: OpenRouterJudge(llm(model)),
        list_models=lambda: fetch_models(transport),
        list_local_models=lambda: fetch_ollama_models(ollama, transport),
        generate=generate,
        answer=answer,
        concurrency=args.concurrency,
    )
    print(f"LanguageLab evaluator at http://{args.host}:{args.port}/", flush=True)
    logger.info("serving %s on http://%s:%d/", args.dir, args.host, args.port)
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, log_level="warning")
    return 0


def main(
    argv: Sequence[str] | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> int:
    """The command's exit code. `transport` replaces the network, for tests."""
    args = _parser().parse_args(argv)
    configure(args.verbose)
    match args.command:
        case "datasets":
            return _datasets(args, transport)
        case "run":
            return _run(args, transport)
        case "runs":
            return _runs(args)
        case "models":
            return _list_models(args, transport)
        case _:
            return _serve(args, transport)


def entry() -> None:
    sys.exit(main())
