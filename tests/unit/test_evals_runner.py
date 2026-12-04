"""Plan translation-model-evaluator: runs, scoring and the summary math."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.errors import ErrorCode
from language_lab.evals.datasets import Operation, Tier
from language_lab.evals.judge import OpenRouterJudge
from language_lab.evals.runner import (
    JUDGE_FAILED,
    CaseResult,
    Run,
    RunStatus,
    execute,
    list_runs,
    load_run,
    new_run,
    summarize,
)
from tests.fakes.llm import FakeLlm
from tests.support.aio import run as run_async
from tests.support.evals import LUNA, MODEL_A, MODEL_B, FakeJudge, OpenRouterStub, seed_datasets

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
