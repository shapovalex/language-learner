"""Plan translation-model-evaluator: one journey through the evaluator's page.

The evaluator runs on its own loopback port over seeded quick datasets, with fake candidates (a
`FakeLlm` per model) and a fake judge that grades model A's translations 5 and the rest 3.
Pick the models and the scope, Start, watch the run finish, read the model × (lang, op) table,
drill into a cell's cases, and reload the page on the run.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from language_lab.evals.datasets import Tier
from language_lab.evals.models import ModelInfo, parse_models
from language_lab.evals.web import create_eval_app
from tests.fakes.llm import FakeLlm
from tests.support.evals import MODEL_A, MODEL_B, FakeJudge, models_body, seed_datasets, serve_app

pytestmark = pytest.mark.p1

GOOD = "хороший перевод"


async def _models() -> list[ModelInfo]:
    return parse_models(models_body())


@pytest.fixture
def eval_url(tmp_path: Path) -> Iterator[str]:
    seed_datasets(tmp_path, Tier.QUICK)

    def candidate(model: str) -> FakeLlm:
        reply = {"russian": GOOD if model == MODEL_A else "перевод"}
        return FakeLlm(translate_reply=reply)

    app = create_eval_app(
        tmp_path,
        candidate=candidate,
        judge=lambda model: FakeJudge(lambda answer: 5 if answer.get("russian") == GOOD else 3),
        list_models=_models,
    )
    with serve_app(app) as url:
        yield url


def test_start_a_run_read_the_report_and_drill_into_a_cell(page: Page, eval_url: str) -> None:
    page.goto(eval_url)
    page.get_by_label("Tier").select_option("quick")
    for model in (MODEL_A, MODEL_B):
        page.get_by_label("Add model").fill(model)
        page.get_by_role("button", name="Add", exact=True).click()
    chosen = page.get_by_role("list", name="Candidate models").get_by_role("listitem")
    expect(chosen).to_contain_text([MODEL_A, MODEL_B])
    for operation in (
        "generate_vocabulary",
        "generate_sentence",
        "check_grammar",
        "examples",
        "example_choices",
    ):
        page.get_by_label(operation, exact=True).uncheck()
    page.get_by_label("fr", exact=True).uncheck()

    page.get_by_role("button", name="Start").click()

    meta = page.locator("#report-meta")
    expect(meta).to_contain_text("done")
    expect(meta).to_contain_text("4/4 cases")
    summary = page.locator("#summary")
    expect(summary.locator("tbody th")).to_have_text([MODEL_A, MODEL_B])
    expect(summary.locator("thead th")).to_have_text(["Model", "Overall", "en / translate"])
    translate_a = page.get_by_role("button", name=f"{MODEL_A} en translate")
    expect(translate_a).to_have_text("#1 5.00 · 0 fail · 0 judge")
    expect(page.get_by_role("button", name=f"{MODEL_B} en translate")).to_have_text(
        "#2 3.00 · 0 fail · 0 judge"
    )
    expect(page.locator("#runs tbody tr")).to_have_count(1)

    translate_a.click()

    cases = page.locator("#case-table tbody tr")
    expect(page.locator("#cases-heading")).to_have_text(f"Cases: {MODEL_A}, en / translate")
    expect(cases).to_have_count(2)
    expect(cases.first).to_contain_text("c001")
    expect(cases.first).to_contain_text(GOOD)
    expect(cases.first).to_contain_text("Graded.")

    page.reload()

    expect(page.locator("#report-meta")).to_contain_text("done")
    expect(page.get_by_role("button", name=f"{MODEL_A} en translate")).to_have_text(
        "#1 5.00 · 0 fail · 0 judge"
    )
