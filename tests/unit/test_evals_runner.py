"""Plan translation-model-evaluator: runs, scoring and the summary math."""

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import ErrorCode
from language_lab.evals.datasets import Operation, Tier
from language_lab.evals.judge import OpenRouterJudge
from language_lab.evals.log import LOGGER_NAME
from language_lab.evals.runner import (
    INFRA_FAILED,
    JUDGE_FAILED,
    CaseResult,
    Run,
    RunStatus,
    counted_sleep,
    execute,
    list_runs,
    load_run,
    new_run,
    save_run,
    summarize,
)
from tests.fakes.llm import FakeLlm
from tests.support.aio import run as run_async
from tests.support.evals import (
    LUNA,
    MODEL_A,
    MODEL_B,
    FakeJudge,
    OpenRouterStub,
    busy,
    in_flight,
    seed_datasets,
)

pytestmark = pytest.mark.p1

EN, FR = Language.EN, Language.FR
TR, GR = Operation.TRANSLATE, Operation.CHECK_GRAMMAR


def result(
    model: str,
    score: int | None,
    *,
    error: str | None = None,
    language: Language = EN,
    operation: Operation = TR,
) -> CaseResult:
    return CaseResult(
        model=model,
        language=language,
        operation=operation,
        case_id="c001",
        input={},
        golden={},
        answer=None,
        score=score,
        rationale=None,
        error=error,
        latency_ms=1.0,
    )


def test_mean_counts_failures_as_zero_and_leaves_judge_failures_out() -> None:
    results = [
        result(MODEL_A, 5),
        result(MODEL_A, 0, error=ErrorCode.LLM_INVALID_OUTPUT.value),
        result(MODEL_A, None, error=JUDGE_FAILED),
        result(MODEL_A, 4),
    ]

    summary = summarize(results, [MODEL_A], [EN], [TR])

    [overall] = summary.models
    assert (overall.mean, overall.cases, overall.scored) == (3.0, 4, 3)
    assert (overall.failures, overall.judge_failures) == (1, 1)


def test_models_rank_per_cell_and_overall_with_ties_sharing() -> None:
    results = [
        result(MODEL_A, 5, operation=TR),
        result(MODEL_B, 3, operation=TR),
        result(MODEL_A, 2, operation=GR),
        result(MODEL_B, 4, operation=GR),
    ]

    summary = summarize(results, [MODEL_A, MODEL_B], [EN], [TR, GR])

    ranks = {(c.operation, c.model): c.rank for c in summary.cells}
    assert ranks == {(TR, MODEL_A): 1, (TR, MODEL_B): 2, (GR, MODEL_B): 1, (GR, MODEL_A): 2}
    assert [(m.model, m.mean, m.rank) for m in summary.models] == [
        (MODEL_A, 3.5, 1),
        (MODEL_B, 3.5, 1),
    ]


def test_a_model_with_nothing_scored_has_no_mean_and_ranks_last() -> None:
    results = [result(MODEL_A, None, error=JUDGE_FAILED), result(MODEL_B, 1)]

    summary = summarize(results, [MODEL_A, MODEL_B], [EN], [TR])

    assert [(m.model, m.mean, m.rank) for m in summary.models] == [
        (MODEL_B, 1.0, 1),
        (MODEL_A, None, None),
    ]


def run_fakes(
    tmp_path: Path, candidates: dict[str, FakeLlm], judge: FakeJudge, **kwargs: Any
) -> Run:
    datasets = seed_datasets(tmp_path, Tier.QUICK, operations=[TR, GR])
    run = new_run(Tier.QUICK, list(candidates), datasets, LUNA)
    return run_async(
        execute(tmp_path, run, datasets, candidate=candidates.__getitem__, judge=judge, **kwargs)
    )


def test_two_models_are_scored_summarized_and_saved(tmp_path: Path) -> None:
    """AC: the summary ranks both per Language × Operation and overall; the file reloads."""
    judge = FakeJudge(lambda answer: 5 if answer.get("russian") == "перевод" else 3)
    candidates = {
        MODEL_A: FakeLlm(translate_reply={"russian": "перевод"}),
        MODEL_B: FakeLlm(translate_reply={"russian": "другое"}),
    }

    run = run_fakes(tmp_path, candidates, judge)

    assert run.status == RunStatus.DONE and run.completed == run.total == 16
    assert run.summary is not None
    cells = {(c.language, c.operation, c.model): (c.mean, c.rank) for c in run.summary.cells}
    assert cells[(FR, TR, MODEL_A)] == (5.0, 1)
    assert cells[(FR, TR, MODEL_B)] == (3.0, 2)
    assert [m.model for m in run.summary.models] == [MODEL_A, MODEL_B]
    assert all(r.latency_ms is not None for r in run.results)
    assert judge.closed
    assert load_run(tmp_path, run.id) == run
    assert [info.id for info in list_runs(tmp_path)] == [run.id]


def test_a_failed_candidate_scores_zero_and_never_reaches_the_judge(tmp_path: Path) -> None:
    judge = FakeJudge()
    candidates = {
        MODEL_A: FakeLlm(),
        MODEL_B: FakeLlm(error=ErrorCode.LLM_INVALID_OUTPUT),
    }

    run = run_fakes(tmp_path, candidates, judge)

    failed = [r for r in run.results if r.model == MODEL_B]
    assert {(r.score, r.error, r.answer) for r in failed} == {(0, "llm_invalid_output", None)}
    assert len(judge.calls) == 8  # model A's cases only
    [b] = [m for m in run.summary.models if m.model == MODEL_B]
    assert (b.mean, b.failures, b.scored) == (0.0, 8, 8)


def test_a_judge_failure_is_null_counted_and_out_of_the_mean(tmp_path: Path) -> None:
    run = run_fakes(tmp_path, {MODEL_A: FakeLlm()}, FakeJudge(fails=True))

    assert {(r.score, r.error) for r in run.results} == {(None, JUDGE_FAILED)}
    [a] = run.summary.models
    assert (a.mean, a.judge_failures, a.scored, a.rank) == (None, 8, 0, None)


def test_concurrency_is_capped(tmp_path: Path) -> None:
    in_flight = peak = 0

    class SlowLlm(FakeLlm):
        async def translate(self, language: Language, text: str):  # type: ignore[override]
            nonlocal in_flight, peak
            in_flight += 1
            peak = max(peak, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            return await super().translate(language, text)

    datasets = seed_datasets(tmp_path, Tier.QUICK, operations=[TR], size=10)
    run = new_run(Tier.QUICK, [MODEL_A], datasets, LUNA)
    run_async(
        execute(
            tmp_path,
            run,
            datasets,
            candidate=lambda _: SlowLlm(),
            judge=FakeJudge(),
            concurrency=3,
        )
    )

    assert run.completed == 20 and peak == 3


def test_over_openrouter_invalid_json_twice_is_llm_invalid_output(tmp_path: Path) -> None:
    """Matrix: candidate fails. Each candidate is its one model, with no fallback list."""
    stub = OpenRouterStub(invalid_models={MODEL_B}, score=5)
    datasets = seed_datasets(tmp_path, Tier.QUICK, languages=[EN], operations=[TR])
    run = new_run(Tier.QUICK, [MODEL_A, MODEL_B], datasets, LUNA)

    run_async(
        execute(
            tmp_path,
            run,
            datasets,
            candidate=lambda m: OpenRouterLlm("k", [m], transport=stub.transport),
            judge=OpenRouterJudge(OpenRouterLlm("k", [LUNA], transport=stub.transport)),
        )
    )

    by_model = {m.model: m for m in run.summary.models}
    assert (by_model[MODEL_A].mean, by_model[MODEL_A].rank) == (5.0, 1)
    assert (by_model[MODEL_B].mean, by_model[MODEL_B].failures) == (0.0, 2)
    assert {r.error for r in run.results if r.model == MODEL_B} == {"llm_invalid_output"}
    models_sent = [body["models"] for body in stub.sent]
    assert models_sent.count([MODEL_B]) == 4  # two cases, each asked twice
    assert all(len(models) == 1 for models in models_sent)
    assert len(stub.named("eval_verdict")) == 2  # model A's two cases only


def test_load_run_refuses_anything_but_a_run_id(tmp_path: Path) -> None:
    assert load_run(tmp_path, "../datasets/en/translate/quick") is None
    assert load_run(tmp_path, "20261204-120000-abcdef") is None


def test_a_file_that_is_not_a_run_is_skipped_when_listing(tmp_path: Path) -> None:
    run = run_fakes(tmp_path, {MODEL_A: FakeLlm()}, FakeJudge())
    (tmp_path / "runs" / "20000101-000000-abcdef.json").write_text("{}", encoding="utf-8")
    (tmp_path / "runs" / "20000101-000001-abcdef.json").write_text("not json", encoding="utf-8")

    assert [info.id for info in list_runs(tmp_path)] == [run.id]


async def _no_wait(seconds: float) -> None:
    return None


def run_over_stub(
    tmp_path: Path, stub: OpenRouterStub, busy_retries: int = 2, concurrency: int = 8
) -> Run:
    """Models A and B on the quick EN translate dataset (2 cases) over `stub`, as the evaluator
    builds its clients (busy retries on), never sleeping.
    """
    datasets = seed_datasets(tmp_path, Tier.QUICK, languages=[EN], operations=[TR])
    run = new_run(Tier.QUICK, [MODEL_A, MODEL_B], datasets, LUNA)

    def llm(model: str) -> OpenRouterLlm:
        return OpenRouterLlm(
            "k", [model], transport=stub.transport, busy_retries=busy_retries, sleep=_no_wait
        )

    return run_async(
        execute(
            tmp_path,
            run,
            datasets,
            candidate=llm,
            judge=OpenRouterJudge(llm(LUNA)),
            concurrency=concurrency,
        )
    )


def test_infra_failures_are_null_counted_apart_and_out_of_the_mean() -> None:
    results = [
        result(MODEL_A, 4),
        result(MODEL_A, None, error=INFRA_FAILED),
        result(MODEL_A, 0, error=ErrorCode.LLM_FAILED.value),
    ]

    [overall] = summarize(results, [MODEL_A], [EN], [TR]).models

    assert (overall.mean, overall.scored, overall.failures) == (2.0, 2, 1)
    assert (overall.infra_failures, overall.judge_failures) == (1, 0)


def test_in_flight_budget_refusals_that_clear_are_scored_normally(tmp_path: Path) -> None:
    """AC: the retries succeed, so those cases are scored normally."""
    stub = OpenRouterStub(score=5, scripted={MODEL_A: [in_flight("120"), busy()]})

    run = run_over_stub(tmp_path, stub)

    by_model = {m.model: m for m in run.summary.models}
    assert (by_model[MODEL_A].mean, by_model[MODEL_A].infra_failures) == (5.0, 0)
    assert {r.error for r in run.results} == {None}


def test_refusals_that_never_clear_are_infra_failed_not_scored(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Matrix: retries exhausted. 3 requests per case, `infra_failed`, null, out of the mean."""
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    stub = OpenRouterStub(
        score=5,
        refused={MODEL_A: busy()},
        scripted={MODEL_B: [busy(), busy(), busy()]},  # B's first case: refused 3 times
    )

    # one case at a time: a waiting case keeps its slot, so B's scripted refusals are one case's
    run = run_over_stub(tmp_path, stub, busy_retries=2, concurrency=1)

    a_results = [r for r in run.results if r.model == MODEL_A]
    assert {(r.score, r.error, r.answer) for r in a_results} == {(None, INFRA_FAILED, None)}
    assert [body["models"] for body in stub.sent].count([MODEL_A]) == 6
    by_model = {m.model: m for m in run.summary.models}
    a, b = by_model[MODEL_A], by_model[MODEL_B]
    assert (a.mean, a.scored, a.failures, a.infra_failures, a.rank) == (None, 0, 0, 2, None)
    # B answered one case (5) and was refused on the other: its mean is over the one it answered
    assert (b.mean, b.scored, b.failures, b.infra_failures) == (5.0, 1, 0, 1)
    assert len(stub.named("eval_verdict")) == 1
    infra_lines = [
        r.getMessage() for r in caplog.records if "not counted against the model" in r.getMessage()
    ]
    assert len(infra_lines) == 3
    assert all(
        r.levelno == logging.WARNING for r in caplog.records if "infra_failed" in r.getMessage()
    )


def test_a_402_out_of_credits_is_infra_failed_without_retry(tmp_path: Path) -> None:
    """Matrix: other 402."""
    stub = OpenRouterStub(refused={MODEL_A: busy(402, reason="insufficient_credits")})

    run = run_over_stub(tmp_path, stub)

    assert {r.error for r in run.results if r.model == MODEL_A} == {INFRA_FAILED}
    assert [body["models"] for body in stub.sent].count([MODEL_A]) == 2  # once per case


def test_other_upstream_failures_still_score_zero(tmp_path: Path) -> None:
    """Matrix: not busy. A 404 is the model's failure: `llm_failed`, 0, no retry."""
    stub = OpenRouterStub(unservable_models={MODEL_A})

    run = run_over_stub(tmp_path, stub)

    assert {(r.score, r.error) for r in run.results if r.model == MODEL_A} == {(0, "llm_failed")}
    assert [body["models"] for body in stub.sent].count([MODEL_A]) == 2


def test_a_judge_refused_by_openrouter_is_judge_failed(tmp_path: Path) -> None:
    stub = OpenRouterStub(refused={LUNA: busy()})

    run = run_over_stub(tmp_path, stub)

    assert {(r.score, r.error) for r in run.results} == {(None, JUDGE_FAILED)}
    assert all(m.infra_failures == 0 for m in run.summary.models)


def test_an_old_run_file_without_infra_failures_loads_with_0(tmp_path: Path) -> None:
    """Matrix: old run file."""
    run = run_fakes(tmp_path, {MODEL_A: FakeLlm()}, FakeJudge())
    path = tmp_path / "runs" / f"{run.id}.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    for stats in [*body["summary"]["models"], *body["summary"]["cells"]]:
        del stats["infra_failures"]
    path.write_text(json.dumps(body), encoding="utf-8")

    loaded = load_run(tmp_path, run.id)

    assert loaded is not None
    assert all(m.infra_failures == 0 for m in loaded.summary.models)
    assert all(c.infra_failures == 0 for c in loaded.summary.cells)


def test_latency_leaves_out_the_time_spent_waiting_out_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A case answered after one 120 s wait reports the model's time, not the account's wait."""
    now = [1000.0]

    async def clock_sleep(seconds: float) -> None:  # advances a fake clock, never waits
        now[0] += seconds

    # the runner's clock only: the event loop keeps the real one
    monkeypatch.setattr("language_lab.evals.runner.time", SimpleNamespace(monotonic=lambda: now[0]))
    stub = OpenRouterStub(scripted={MODEL_A: [busy(retry_after="120")]})
    datasets = seed_datasets(tmp_path, Tier.QUICK, languages=[EN], operations=[TR], size=1)
    run = new_run(Tier.QUICK, [MODEL_A], datasets, LUNA)

    def llm(model: str) -> OpenRouterLlm:
        return OpenRouterLlm(
            "k",
            [model],
            transport=stub.transport,
            busy_retries=2,
            sleep=counted_sleep(clock_sleep),
        )

    run_async(execute(tmp_path, run, datasets, candidate=llm, judge=FakeJudge()))

    [case] = run.results
    assert now[0] >= 1120.0  # the wait happened, on the fake clock
    assert (case.score, case.latency_ms) == (4, 0.0)


# --- Plan evaluator-ollama-totals-delete-reference: totals, latency, leaderboard


def timed(model: str, score: int | None, latency: float, *, error: str | None = None) -> CaseResult:
    return result(model, score, error=error).model_copy(update={"latency_ms": latency})


def test_totals_count_scored_cases_out_of_5_each_and_latency_skips_infra() -> None:
    """Matrix: Totals. `total`, `max_total` (5 × scored), mean latency without infra failures."""
    results = [
        timed(MODEL_A, 5, 100.0),
        timed(MODEL_A, 0, 300.0, error=ErrorCode.LLM_FAILED.value),
        timed(MODEL_A, None, 200.0, error=JUDGE_FAILED),
        timed(MODEL_A, None, 9000.0, error=INFRA_FAILED),
        timed(MODEL_A, 4, 400.0),
        timed(MODEL_B, None, 50.0, error=INFRA_FAILED),
    ]

    summary = summarize(results, [MODEL_A, MODEL_B], [EN], [TR])

    a, b = summary.models
    assert (a.model, a.total, a.max_total, a.latency_ms_mean) == (MODEL_A, 9, 15, 250.0)
    assert (b.model, b.total, b.max_total, b.latency_ms_mean) == (MODEL_B, 0, 0, None)
    [cell_a] = [c for c in summary.cells if c.model == MODEL_A]
    assert (cell_a.total, cell_a.max_total, cell_a.latency_ms_mean) == (9, 15, 250.0)


def test_a_done_run_has_a_leaderboard_in_rank_order_listed_too(tmp_path: Path) -> None:
    judge = FakeJudge(lambda answer: 5 if answer.get("russian") == "перевод" else 2)
    candidates = {
        MODEL_B: FakeLlm(translate_reply={"russian": "другое"}),
        MODEL_A: FakeLlm(translate_reply={"russian": "перевод"}),
    }

    run = run_fakes(tmp_path, candidates, judge)

    # MODEL_A: TR 4 × 5 and GR 4 × the judge's 2 (its grammar answer isn't "перевод")
    assert [(s.model, s.rank, s.total, s.max_total) for s in run.leaderboard] == [
        (MODEL_A, 1, 28, 40),
        (MODEL_B, 2, 16, 40),
    ]
    [info] = list_runs(tmp_path)
    assert info.leaderboard == run.leaderboard


def test_an_old_run_file_without_totals_shows_them_when_loaded(tmp_path: Path) -> None:
    """AC: an old run file without the new fields shows totals and latency when opened."""
    run = run_fakes(tmp_path, {MODEL_A: FakeLlm()}, FakeJudge(3))
    path = tmp_path / "runs" / f"{run.id}.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    del body["leaderboard"]
    for stats in [*body["summary"]["models"], *body["summary"]["cells"]]:
        for name in ("total", "max_total", "latency_ms_mean", "infra_failures"):
            del stats[name]
    path.write_text(json.dumps(body), encoding="utf-8")

    loaded = load_run(tmp_path, run.id)
    [info] = list_runs(tmp_path)

    assert loaded is not None and loaded.summary is not None
    [model] = loaded.summary.models
    assert (model.total, model.max_total) == (24, 40)
    assert model.latency_ms_mean is not None
    assert all(c.max_total == 10 and c.latency_ms_mean is not None for c in loaded.summary.cells)
    assert [(s.model, s.total, s.max_total) for s in info.leaderboard] == [(MODEL_A, 24, 40)]


def test_a_running_run_file_is_not_resummarized(tmp_path: Path) -> None:
    datasets = seed_datasets(tmp_path, Tier.QUICK, operations=[TR])
    run = new_run(Tier.QUICK, [MODEL_A], datasets, LUNA)
    save_run(tmp_path, run)

    loaded = load_run(tmp_path, run.id)
    assert loaded is not None and loaded.summary is None and loaded.leaderboard == []
