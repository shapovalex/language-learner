"""Plan translation-model-evaluator: one journey through the evaluator's page.

The evaluator runs on its own loopback port over seeded quick datasets, with fake candidates (a
`FakeLlm` per model) and a fake judge that grades model A's translations 5 and the rest 3.
Pick the models and the scope, Start, watch the run finish, read the model × (lang, op) table,
drill into a cell's cases, and reload the page on the run.

Plan evaluator-dataset-management: generate a missing dataset with a fake generator, open it,
ask the fake reference model to re-answer an input, fix a golden answer, and reload to see it
saved. Regenerate a ready dataset: a dismissed confirm sends nothing, an accepted one replaces
the file.

Plan evaluator-ollama-totals-delete-reference: the report's cells and the runs list show
totals and latency; delete a dataset (a dismissed confirm sends nothing); generate one with a
non-default reference model, which the slot then names.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from language_lab.domain.catalog import Language
from language_lab.evals.datasets import Operation, Tier, dataset_path
from language_lab.evals.models import ModelInfo, parse_models
from language_lab.evals.web import create_eval_app
from tests.fakes.llm import FakeLlm
from tests.support.evals import (
    MODEL_A,
    MODEL_B,
    FakeAnswerer,
    FakeGenerator,
    FakeJudge,
    models_body,
    seed_datasets,
    serve_app,
)
from tests.support.network import record_requests

pytestmark = pytest.mark.p1

GOOD = "хороший перевод"
LOCAL = "ollama/qwen3:8b"


def cell_text(figures: str) -> re.Pattern[str]:
    """A report cell: `figures` (rank, mean, total), any mean latency, then the counts."""
    return re.compile(rf"^{re.escape(figures)} · \d+ ms · 0 fail · 0 judge · 0 infra$")


async def _models() -> list[ModelInfo]:
    return parse_models(models_body())


@pytest.fixture
def generator(tmp_path: Path) -> FakeGenerator:
    return FakeGenerator(tmp_path)


@pytest.fixture
def eval_url(tmp_path: Path, generator: FakeGenerator) -> Iterator[str]:
    seed_datasets(tmp_path, Tier.QUICK)

    def candidate(model: str) -> FakeLlm:
        reply = {"russian": GOOD if model == MODEL_A else "перевод"}
        return FakeLlm(translate_reply=reply)

    app = create_eval_app(
        tmp_path,
        candidate=candidate,
        judge=lambda model: FakeJudge(lambda answer: 5 if answer.get("russian") == GOOD else 3),
        list_models=_models,
        generate=generator,
        answer=FakeAnswerer(),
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
    expect(translate_a).to_have_text(cell_text("#1 5.00 · 10/10"))
    expect(page.get_by_role("button", name=f"{MODEL_B} en translate")).to_have_text(
        cell_text("#2 3.00 · 6/10")
    )
    expect(page.locator("#runs tbody tr")).to_have_count(1)
    expect(page.locator("#runs tbody td.scores div")).to_have_text(
        [f"#1 {MODEL_A} 5.00 (10/10)", f"#2 {MODEL_B} 3.00 (6/10)"]
    )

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
        cell_text("#1 5.00 · 10/10")
    )


def test_generate_a_dataset_fix_a_golden_answer_and_see_it_saved(page: Page, eval_url: str) -> None:
    page.goto(eval_url)
    slot = page.locator('[data-slot="fr translate medium"]')
    expect(slot.locator(".state")).to_have_text("missing (30)")

    page.get_by_role("button", name="Generate fr translate medium").click()

    expect(slot.locator(".state")).to_have_text("ready 30 / 30")
    page.get_by_role("button", name="Open fr translate medium").click()
    expect(page.locator("#dataset-heading")).to_have_text("Dataset fr / translate / medium")
    expect(page.locator("#dataset-cases article[data-case]")).to_have_count(30)
    expect(page.get_by_label("Input c002", exact=True)).to_have_value(
        '{\n  "target": "fr generated 2"\n}'
    )

    page.get_by_role("button", name="Ask reference c002").click()
    expect(page.get_by_label("Golden c002", exact=True)).to_have_value(
        '{\n  "russian": "ответ на fr generated 2"\n}'
    )

    unsaved = '{"russian": "ещё не сохранено"}'
    page.get_by_label("Golden c003", exact=True).fill(unsaved)
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Delete c004").click()
    expect(page.locator('article[data-case="c004"]')).to_have_count(0)
    expect(page.get_by_label("Golden c003", exact=True)).to_have_value(unsaved)

    page.get_by_label("New input", exact=True).fill('{"target": "added"}')
    page.get_by_label("New golden", exact=True).fill('{"russian": "добавлено"}')
    page.get_by_role("button", name="Add case", exact=True).click()
    expect(page.get_by_label("Golden c031", exact=True)).to_have_value(
        '{\n  "russian": "добавлено"\n}'
    )
    expect(page.get_by_label("New input", exact=True)).to_have_value('{\n  "target": ""\n}')
    expect(page.get_by_label("Golden c003", exact=True)).to_have_value(unsaved)
    expect(page.locator("#dataset-cases article[data-case]")).to_have_count(30)

    golden = page.get_by_label("Golden c001", exact=True)
    golden.fill('{"russian": ""}')
    page.get_by_role("button", name="Save c001").click()
    case = page.locator('article[data-case="c001"]')
    expect(case.get_by_role("alert")).to_contain_text("golden.russian")

    golden.fill('{"russian": "исправленный перевод"}')
    page.get_by_role("button", name="Save c001").click()
    expect(case.get_by_role("status")).to_have_text("Saved.")
    expect(case.get_by_role("alert")).to_have_text("")
    expect(golden).to_have_value('{\n  "russian": "исправленный перевод"\n}')

    page.reload()

    expect(slot.locator(".meta")).to_contain_text("updated")
    page.get_by_role("button", name="Open fr translate medium").click()
    expect(page.get_by_label("Golden c001", exact=True)).to_have_value(
        '{\n  "russian": "исправленный перевод"\n}'
    )
    expect(page.get_by_label("Golden c002", exact=True)).to_have_value(
        '{\n  "russian": "перевод"\n}'
    )


def test_regenerate_asks_first_and_replaces_the_dataset(
    page: Page, eval_url: str, tmp_path: Path, generator: FakeGenerator
) -> None:
    """Matrix: Regenerate. A cancelled confirm sends nothing; an accepted one forces a fresh
    generation over the ready file.
    """
    path = dataset_path(tmp_path, Language.EN, Operation.TRANSLATE, Tier.QUICK)
    before = path.read_bytes()
    page.goto(eval_url)
    slot = page.locator('[data-slot="en translate quick"]')
    expect(slot.locator(".state")).to_have_text("ready 2 / 10")
    requests = record_requests(page)
    regenerate = page.get_by_role("button", name="Regenerate en translate quick")

    page.once("dialog", lambda dialog: dialog.dismiss())
    regenerate.click()
    page.evaluate("0")  # a round trip: the click handler has run past the confirm

    assert not [url for url in requests if url.endswith("/generate")]
    assert generator.calls == []
    assert path.read_bytes() == before
    expect(slot.locator(".state")).to_have_text("ready 2 / 10")

    page.once("dialog", lambda dialog: dialog.accept())
    regenerate.click()

    expect(slot.locator(".state")).to_have_text("ready 10 / 10")
    assert generator.calls == [(Language.EN, Operation.TRANSLATE, Tier.QUICK, True)]
    assert [url for url in requests if url.endswith("/api/datasets/en/translate/quick/generate")]
    assert path.read_bytes() != before


def test_delete_a_dataset_after_confirming(
    page: Page, eval_url: str, tmp_path: Path, generator: FakeGenerator
) -> None:
    """Matrix: Delete dataset. Cancel sends nothing; confirm removes the file, slot missing."""
    path = dataset_path(tmp_path, Language.FR, Operation.CHECK_GRAMMAR, Tier.QUICK)
    page.goto(eval_url)
    slot = page.locator('[data-slot="fr check_grammar quick"]')
    expect(slot.locator(".state")).to_have_text("ready 2 / 10")
    requests = record_requests(page)
    delete = page.get_by_role("button", name="Delete fr check_grammar quick")

    page.once("dialog", lambda dialog: dialog.dismiss())
    delete.click()
    page.evaluate("0")  # a round trip: the click handler has run past the confirm

    assert not [url for url in requests if url.endswith("/api/datasets/fr/check_grammar/quick")]
    assert path.exists()

    page.once("dialog", lambda dialog: dialog.accept())
    delete.click()

    expect(slot.locator(".state")).to_have_text("missing (10)")
    expect(page.get_by_role("button", name="Delete fr check_grammar quick")).to_have_count(0)
    expect(page.get_by_role("button", name="Generate fr check_grammar quick")).to_be_visible()
    assert not path.exists()
    assert generator.calls == []


def test_generate_a_dataset_with_another_reference_model(
    page: Page, eval_url: str, generator: FakeGenerator
) -> None:
    """Matrix: Other reference. The slot then names it."""
    page.goto(eval_url)
    page.get_by_label("Reference model").fill(LOCAL)
    slot = page.locator('[data-slot="en examples medium"]')

    page.get_by_role("button", name="Generate en examples medium").click()

    expect(slot.locator(".state")).to_have_text("ready 30 / 30")
    expect(slot.locator(".meta")).to_contain_text(LOCAL)
    assert generator.references == [LOCAL]
