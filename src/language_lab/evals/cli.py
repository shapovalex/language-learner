"""`language-lab-eval`: generate golden datasets, run candidate models, list runs and models, and
serve the evaluator's UI.

    language-lab-eval datasets [--language L]... [--operation O]... [--tier T]... [--force]
    language-lab-eval run --tier T --models a/x,b/y [--language L]... [--operation O]...
    language-lab-eval runs
    language-lab-eval models [--search TEXT]
    language-lab-eval serve [--port 8788]

Every command takes `-v/--verbose`; `datasets`, `run` and `serve` take `--concurrency N` and
`--busy-retries N` (how often a call refused by OpenRouter's rate limit or in-flight budget is
waited out and retried; 0 never). The OpenRouter key is `OPENROUTER_API_KEY`, read through the
app's own config (`load_settings`). Stdout is counts, model ids and scores only: never a prompt or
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

from language_lab.adapters.openrouter import OpenRouterLlm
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


def api_key() -> str:
    """`OPENROUTER_API_KEY` from the app's config; exits 1 with a message when it can't."""
    path = eval_config_path()
    try:
        settings = load_settings(path)
    except ConfigError as exc:
        _fail(str(exc))
    except ValidationError as exc:
        _fail("\n".join(describe_errors(exc)))
    key = settings.openrouter_api_key.get_secret_value()
    if not key.strip():
        _fail(f"OPENROUTER_API_KEY is empty in {path}; set it to evaluate models")
    return key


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

    def with_concurrency(sub: argparse.ArgumentParser) -> None:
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
    run.add_argument("--models", required=True, help="comma-separated OpenRouter model ids")
    run.add_argument("--judge", default=REFERENCE_MODEL, help="judge model")
    with_concurrency(run)

    runs = commands.add_parser("runs", help="list saved runs", parents=[common])
    with_dir(runs)

    models = commands.add_parser(
        "models", help="list OpenRouter models with structured outputs", parents=[common]
    )
    models.add_argument("--search", default="", help="only ids or names containing this")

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


def _llm(
    key: str,
    model: str,
    transport: httpx.AsyncBaseTransport | None,
    busy_retries: int,
    *,
    candidate: bool = False,
) -> OpenRouterLlm:
    """`model` alone, its failures' reasons logged to the console, waiting out OpenRouter's
    "try later" refusals `busy_retries` times. A `candidate`'s waits are counted, so the runner
    leaves them out of its latency.
    """
    return OpenRouterLlm(
        key,
        [model],
        transport=transport,
        diagnostics=logger,
        busy_retries=busy_retries,
        sleep=counted_sleep() if candidate else None,
    )


def _datasets(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    key = api_key()
    ok = asyncio.run(
        generate_datasets(
            args.dir,
            _choices(args.language, Language),
            _choices(args.operation, Operation),
            _choices(args.tier, Tier),
            api_key=key,
            reference=args.reference,
            force=args.force,
            concurrency=args.concurrency,
            report=print,
            transport=transport,
            busy_retries=args.busy_retries,
        )
    )
    return 0 if ok else 1


def _run(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    models = _models(args.models)
    if not models:
        _fail("--models: give at least one OpenRouter model id")
    try:
        loaded = load_datasets(
            args.dir,
            _choices(args.language, Language),
            _choices(args.operation, Operation),
            Tier(args.tier),
        )
    except DatasetMissing as exc:
        _fail(f"{exc}; generate it with `language-lab-eval datasets`")
    key = api_key()
    run = new_run(Tier(args.tier), models, loaded, args.judge)
    asyncio.run(
        execute(
            args.dir,
            run,
            loaded,
            candidate=lambda model: _llm(key, model, transport, args.busy_retries, candidate=True),
            judge=OpenRouterJudge(_llm(key, args.judge, transport, args.busy_retries)),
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


def _list_models(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    try:
        found: list[ModelInfo] = asyncio.run(fetch_models(transport))
    except (httpx.HTTPError, ValueError) as exc:
        logger.error("OpenRouter's model list can't be read: %s: %s", type(exc).__name__, exc)
        _fail("OpenRouter's model list can't be read")
    needle = args.search.casefold()
    for model in found:
        if needle in model.id.casefold() or needle in model.name.casefold():
            print(
                f"{model.id:<50} in {model.prompt_price or '?'} out {model.completion_price or '?'}"
            )
    return 0


def _serve(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> int:
    key = api_key()

    async def generate(
        language: Language,
        operation: Operation,
        tier: Tier,
        force: bool,
        report: Callable[[str], None],
    ) -> bool:
        return await generate_datasets(
            args.dir,
            [language],
            [operation],
            [tier],
            api_key=key,
            reference=REFERENCE_MODEL,
            force=force,
            concurrency=args.concurrency,
            report=report,
            transport=transport,
            busy_retries=args.busy_retries,
        )

    async def answer(
        language: Language, operation: Operation, raw: dict[str, Any]
    ) -> dict[str, Any]:
        llm = _llm(key, REFERENCE_MODEL, transport, args.busy_retries)
        try:
            return await spec(operation).answer(llm, language, raw)
        finally:
            await llm.aclose()

    app = create_eval_app(
        args.dir,
        candidate=lambda model: _llm(key, model, transport, args.busy_retries, candidate=True),
        judge=lambda model: OpenRouterJudge(_llm(key, model, transport, args.busy_retries)),
        list_models=lambda: fetch_models(transport),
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
