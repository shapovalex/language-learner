"""Plan evaluator-console-logs: `language-lab-eval` logs what it does and exactly why something
failed, to stderr, each line tagged with what it is about.

The runner and the generator over the `OpenRouterStub` transport, with the evaluator's logger as
the adapter's diagnostics, as the CLI builds them; and the CLI itself, end to end.
"""

import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import ErrorCode
from language_lab.evals import log
from language_lab.evals.cli import main as cli_main
from language_lab.evals.datasets import Operation, Tier
from language_lab.evals.generate import generate_datasets
from language_lab.evals.judge import OpenRouterJudge
from language_lab.evals.runner import Run, execute, new_run
from tests.support.aio import run as run_async
from tests.support.app_env import config_values
from tests.support.evals import (
    LUNA,
    MODEL_A,
    MODEL_B,
    NO_ENDPOINTS,
    REFUSAL,
    FakeJudge,
    OpenRouterStub,
    seed_datasets,
)
from tests.support.fixtures.settings import ConfigFiles
from tests.support.openrouter import API_KEY

pytestmark = pytest.mark.p1

EN, FR = Language.EN, Language.FR
TR = Operation.TRANSLATE
LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} (DEBUG|INFO|WARNING|ERROR) \[[^\]]+\] ")


@pytest.fixture(autouse=True)
def eval_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    caplog.set_level(logging.INFO, logger=log.LOGGER_NAME)
    yield caplog


def records(caplog: pytest.LogCaptureFixture, level: int | None = None) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if r.name == log.LOGGER_NAME and (level is None or r.levelno == level)
    ]


def messages(caplog: pytest.LogCaptureFixture, level: int | None = None) -> list[str]:
    return [r.getMessage() for r in records(caplog, level)]


def llm(model: str, stub: OpenRouterStub) -> OpenRouterLlm:
    return OpenRouterLlm(API_KEY, [model], transport=stub.transport, diagnostics=log.logger)


def run_over(tmp_path: Path, stub: OpenRouterStub, models: list[str], *, judge: Any = None) -> Run:
    datasets = seed_datasets(tmp_path, Tier.QUICK, languages=[EN], operations=[TR])
    run = new_run(Tier.QUICK, models, datasets, LUNA)
    run_async(
        execute(
            tmp_path,
            run,
            datasets,
            candidate=lambda m: llm(m, stub),
            judge=judge or OpenRouterJudge(llm(LUNA, stub)),
        )
    )
    return run


# --- the log itself


def test_a_line_has_time_level_and_context_tag(capsys: pytest.CaptureFixture[str]) -> None:
    log.configure()
    with log.context("gen fr/examples/quick"):
        log.logger.warning("something failed")

    [line] = [ln for ln in capsys.readouterr().err.splitlines() if "something failed" in ln]
    assert LINE.match(line)
    assert " WARNING [gen fr/examples/quick] something failed" in line


def test_the_context_is_restored_and_default_outside() -> None:
    assert log.current_context() == log.DEFAULT_CONTEXT
    with log.context("a"):
        with log.context("b"):
            assert log.current_context() == "b"
        assert log.current_context() == "a"
    assert log.current_context() == log.DEFAULT_CONTEXT


def test_configure_sets_info_or_debug_and_adds_one_handler() -> None:
    log.configure(verbose=True)
    assert log.logger.level == logging.DEBUG
    log.configure()
    assert log.logger.level == logging.INFO
    assert len(log.logger.handlers) == 1


def test_the_logger_is_outside_the_apps() -> None:
    assert not log.LOGGER_NAME.startswith("language_lab.")


def test_excerpt_cuts_at_2000_characters() -> None:
    assert log.excerpt("short") == "short"
    cut = log.excerpt("y" * 2500)
    assert cut.startswith("y" * 2000) and "y" * 2001 not in cut and "500 more chars" in cut


# --- runs


def test_a_run_logs_its_scope_each_case_and_a_summary(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: start a run."""
    run = run_over(tmp_path, OpenRouterStub(score=4), [MODEL_A, MODEL_B])

    info = messages(eval_log, logging.INFO)
    [start] = [m for m in info if m.startswith("starting:")]
    assert "tier quick" in start and f"{MODEL_A},{MODEL_B}" in start
    assert f"judge {LUNA}" in start and "4 cases" in start
    per_case = [m for m in info if "score 4" in m]
    assert len(per_case) == 4 and any(m.startswith("[4/4]") for m in per_case)
    assert all(re.search(r"\(\d+(\.\d+)? ms\)", m) for m in per_case)
    done = [m for m in info if m.startswith("done:")]
    assert len(done) == 2 and all("mean 4.00" in m for m in done)
    case_tags = {r.context for r in records(eval_log) if "score 4" in r.getMessage()}
    assert f"run {run.id} {MODEL_A} en/translate c001" in case_tags
    assert f"run {run.id} {MODEL_B} en/translate c002" in case_tags


def test_an_unservable_model_logs_openrouters_message_per_failed_case(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Acceptance: a model OpenRouter can't serve with structured outputs shows, per failed
    case, a line naming that model and OpenRouter's own error message. Matrix: HTTP error.
    """
    run = run_over(tmp_path, OpenRouterStub(unservable_models={MODEL_B}), [MODEL_A, MODEL_B])

    assert {r.error for r in run.results if r.model == MODEL_B} == {"llm_failed"}
    assert {r.score for r in run.results if r.model == MODEL_B} == {0}
    reasons = [
        r
        for r in records(eval_log, logging.WARNING)
        if NO_ENDPOINTS in r.getMessage() and MODEL_B in r.getMessage()
    ]
    assert len(reasons) == 2 and all("HTTP 404" in r.getMessage() for r in reasons)
    assert {r.context for r in reasons} == {
        f"run {run.id} {MODEL_B} en/translate c001",
        f"run {run.id} {MODEL_B} en/translate c002",
    }
    failed = [m for m in messages(eval_log, logging.WARNING) if "failed: llm_failed" in m]
    assert len(failed) == 2 and all(MODEL_B in m for m in failed)


def test_invalid_output_logs_each_attempt_then_the_case(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: invalid output."""
    run_over(tmp_path, OpenRouterStub(invalid_models={MODEL_A}), [MODEL_A])

    warnings = messages(eval_log, logging.WARNING)
    attempts = [m for m in warnings if "invalid output (attempt" in m]
    assert len(attempts) == 4
    assert all("not JSON" in m and "content: not json" in m for m in attempts)
    assert sum("failed: llm_invalid_output" in m for m in warnings) == 2


def test_a_refusal_is_logged_as_refused(tmp_path: Path, eval_log: pytest.LogCaptureFixture) -> None:
    """Matrix: refusal."""
    run_over(tmp_path, OpenRouterStub(refusing_models={MODEL_A}), [MODEL_A])

    refusals = [m for m in messages(eval_log, logging.WARNING) if "refused" in m]
    assert len(refusals) == 4 and all(REFUSAL in m and MODEL_A in m for m in refusals)


def test_a_judge_failure_is_tagged_as_judge_with_the_reason(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: judge failure. OpenRouter's reason, then the case's judge_failed."""
    run = run_over(tmp_path, OpenRouterStub(judge_fails=True), [MODEL_A])

    assert {r.error for r in run.results} == {"judge_failed"}
    judged = [r for r in records(eval_log, logging.WARNING) if " judge " in f" {r.context} "]
    upstream = [r for r in judged if "HTTP 500" in r.getMessage() and "down" in r.getMessage()]
    assert len(upstream) == 2 and all(LUNA in r.getMessage() for r in upstream)
    assert all(r.context.startswith(f"run {run.id} judge {LUNA} en/translate") for r in judged)
    assert sum("judge_failed" in m for m in messages(eval_log, logging.WARNING)) == 2


def test_a_judge_exception_names_its_type_and_message(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    run_over(tmp_path, OpenRouterStub(), [MODEL_A], judge=FakeJudge(fails=True))

    assert sum("RuntimeError: judge down" in m for m in messages(eval_log, logging.WARNING)) == 2


class _Broken:
    async def translate(self, *_: Any) -> Any:
        raise RuntimeError("a bug in the candidate")

    async def aclose(self) -> None:
        pass


def test_an_unexpected_exception_is_logged_with_its_traceback(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: unexpected exception. The case is still internal_error, scored 0."""
    datasets = seed_datasets(tmp_path, Tier.QUICK, languages=[EN], operations=[TR])
    run = new_run(Tier.QUICK, [MODEL_A], datasets, LUNA)

    run_async(execute(tmp_path, run, datasets, candidate=lambda m: _Broken(), judge=FakeJudge()))

    assert {r.error for r in run.results} == {ErrorCode.INTERNAL_ERROR.value}
    errors = records(eval_log, logging.ERROR)
    assert len(errors) == 2 and all(r.exc_info for r in errors)
    assert "a bug in the candidate" in eval_log.text


def test_a_failed_run_is_an_error_with_its_traceback(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from language_lab.evals import runner

    def broken(*_: Any) -> Any:
        raise RuntimeError("summary bug")

    monkeypatch.setattr(runner, "summarize", broken)

    run = run_over(tmp_path, OpenRouterStub(), [MODEL_A])

    assert run.status == "failed"
    [error] = records(eval_log, logging.ERROR)
    assert "run failed" in error.getMessage() and error.exc_info
    assert error.context == f"run {run.id}"


def test_the_run_file_holds_no_reason(tmp_path: Path) -> None:
    """Decision: reasons go to the console only, never into run files."""
    run = run_over(tmp_path, OpenRouterStub(unservable_models={MODEL_A}), [MODEL_A])

    saved = (tmp_path / "runs" / f"{run.id}.json").read_text(encoding="utf-8")
    assert NO_ENDPOINTS not in saved and "HTTP 404" not in saved


# --- generation


def test_generation_logs_each_round_and_why_a_dataset_failed(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: generation. Every golden fails: rounds, golden reasons, then the slot's ERROR."""
    stub = OpenRouterStub(golden_fails_every=1)

    ok = run_async(
        generate_datasets(
            tmp_path, [FR], [TR], [Tier.QUICK], api_key=API_KEY, reference=LUNA,
            transport=stub.transport,
        )
    )  # fmt: skip

    assert ok is False
    rounds = [r for r in records(eval_log, logging.INFO) if r.getMessage().startswith("round ")]
    assert len(rounds) == 6
    assert "asked 10 inputs, received 10" in rounds[0].getMessage()
    assert "10 goldens failed; 0 of 10 cases" in rounds[0].getMessage()
    assert {r.context for r in rounds} == {"gen fr/translate/quick"}
    goldens = [m for m in messages(eval_log, logging.WARNING) if "golden answer failed" in m]
    assert goldens and all("llm_invalid_output" in m for m in goldens)
    assert any("not JSON" in m and LUNA in m for m in messages(eval_log, logging.WARNING))
    [error] = records(eval_log, logging.ERROR)
    assert LUNA in error.getMessage() and "only 0 of 10 cases" in error.getMessage()
    assert error.context == "gen fr/translate/quick"


def test_generation_counts_duplicates_and_failed_batches(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    stub = OpenRouterStub(duplicate_inputs=2)

    run_async(
        generate_datasets(
            tmp_path, [FR], [TR], [Tier.QUICK], api_key=API_KEY, reference=LUNA,
            transport=stub.transport,
        )
    )  # fmt: skip

    [first] = [m for m in messages(eval_log, logging.INFO) if m.startswith("round 1 ")]
    assert "received 12, 2 dropped" in first
    assert any(m.startswith("wrote ") for m in messages(eval_log, logging.INFO))


def test_a_failed_input_batch_names_the_reason(
    tmp_path: Path, eval_log: pytest.LogCaptureFixture
) -> None:
    stub = OpenRouterStub(unservable_models={LUNA})

    run_async(
        generate_datasets(
            tmp_path, [FR], [TR], [Tier.QUICK], api_key=API_KEY, reference=LUNA,
            transport=stub.transport,
        )
    )  # fmt: skip

    warnings = messages(eval_log, logging.WARNING)
    assert any(NO_ENDPOINTS in m and "HTTP 404" in m for m in warnings)
    assert any(m.startswith("input batch of 10 failed: llm_failed") for m in warnings)


# --- the CLI


def main(argv: list[str], **kwargs: Any) -> int:
    with ThreadPoolExecutor(max_workers=1) as worker:
        return worker.submit(cli_main, argv, **kwargs).result()


@pytest.fixture
def keyed(config_files: ConfigFiles) -> str:
    """The OpenRouter key written to the home config."""
    values = config_values()
    config_files.write_home(values)
    return values["OPENROUTER_API_KEY"]


def test_run_prints_each_failure_reason_on_stderr(
    keyed: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Manual check, automated: each failure line on the console shows why."""
    seed_datasets(tmp_path, Tier.QUICK, languages=[FR], operations=[TR])
    stub = OpenRouterStub(unservable_models={MODEL_B})

    code = main(
        ["run", "--dir", str(tmp_path), "--tier", "quick", "--models", MODEL_B,
         "--language", "fr", "--operation", "translate"],
        transport=stub.transport,
    )  # fmt: skip

    assert code == 0
    captured = capsys.readouterr()
    reasons = [ln for ln in captured.err.splitlines() if NO_ENDPOINTS in ln]
    assert len(reasons) == 2
    assert all(LINE.match(ln) and " WARNING [run " in ln and MODEL_B in ln for ln in reasons)
    assert NO_ENDPOINTS not in captured.out


@pytest.mark.parametrize(
    "command",
    [["datasets"], ["run", "--tier", "quick", "--models", MODEL_A], ["runs"], ["models"],
     ["serve"]],
)  # fmt: skip
def test_every_subcommand_takes_verbose(command: list[str]) -> None:
    from language_lab.evals.cli import _parser

    for flag in ("-v", "--verbose"):
        assert _parser().parse_args([*command, flag]).verbose is True
    assert _parser().parse_args(command).verbose is False


def test_verbose_logs_the_prompts_and_answers_but_never_the_key(
    keyed: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Matrix: verbose."""
    seed_datasets(tmp_path, Tier.QUICK, languages=[FR], operations=[TR])
    stub = OpenRouterStub()

    try:
        main(
            ["run", "-v", "--dir", str(tmp_path), "--tier", "quick", "--models", MODEL_A,
             "--language", "fr", "--operation", "translate"],
            transport=stub.transport,
        )  # fmt: skip
    finally:
        log.configure()  # back to INFO for the tests after this one

    err = capsys.readouterr().err
    assert " DEBUG [" in err and "schema=translation" in err
    assert "fr seed 1" in err and "перевод" in err  # the Target and the answer
    assert "schema=eval_verdict" in err  # the judge's traffic too
    assert keyed not in err and "Bearer" not in err and "Authorization" not in err


def test_an_unexpected_generation_error_fails_its_slot_only_with_a_tagged_traceback(
    keyed: str,
    tmp_path: Path,
    eval_log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Matrix: unexpected exception, from the CLI. The quick slot fails, medium is written,
    and the command exits 1 instead of crashing.
    """
    from language_lab.evals import generate

    real_save = generate.save_dataset

    def save(root: Path, dataset: Any) -> Path:
        if dataset.tier == Tier.QUICK:
            raise OSError("disk full")
        return real_save(root, dataset)

    monkeypatch.setattr(generate, "save_dataset", save)

    code = main(
        ["datasets", "--dir", str(tmp_path), "--language", "fr", "--operation", "translate",
         "--tier", "quick", "--tier", "medium"],
        transport=OpenRouterStub().transport,
    )  # fmt: skip

    assert code == 1
    [error] = records(eval_log, logging.ERROR)
    assert error.context == "gen fr/translate/quick" and error.exc_info
    assert "unexpected error" in error.getMessage() and "disk full" in eval_log.text
    out = capsys.readouterr().out
    assert "failed fr/translate/quick: unexpected error" in out
    assert "wrote " in out and "medium.json" in out
