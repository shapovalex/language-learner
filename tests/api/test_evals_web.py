"""Plan translation-model-evaluator: the evaluator's JSON API over TestClient, with fake
candidates and a fake judge. A background run finishes before TestClient returns.
Plan evaluator-dataset-management: the dataset slots, the case editor and generation, with a
fake generator and a fake reference model. A generation, like a run, finishes before
TestClient returns; one held open is started from another thread.
"""

import json
import logging
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from language_lab.domain.catalog import Language
from language_lab.evals import log
from language_lab.evals.datasets import Operation, Tier, dataset_path, load_dataset
from language_lab.evals.models import ModelInfo, parse_models
from language_lab.evals.runner import RunStatus, load_run, new_run, save_run
from language_lab.evals.web import create_eval_app
from tests.fakes.llm import FakeLlm
from tests.support.evals import (
    LUNA,
    MODEL_A,
    MODEL_B,
    FakeAnswerer,
    FakeGenerator,
    FakeJudge,
    models_body,
    seed_datasets,
)

pytestmark = pytest.mark.p1

BASE = "http://127.0.0.1:8788"
ORIGIN = {"Origin": BASE}


async def _models() -> list[ModelInfo]:
    return parse_models(models_body())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    seed_datasets(tmp_path, Tier.QUICK)
    return tmp_path


@pytest.fixture
def generator(root: Path) -> FakeGenerator:
    return FakeGenerator(root)


@pytest.fixture
def answerer() -> FakeAnswerer:
    return FakeAnswerer()


@pytest.fixture
def client(root: Path, generator: FakeGenerator, answerer: FakeAnswerer) -> Iterator[TestClient]:
    app = create_eval_app(
        root,
        candidate=lambda model: FakeLlm(),
        judge=lambda model: FakeJudge(4),
        list_models=_models,
        generate=generator,
        answer=answerer,
    )
    with TestClient(app, base_url=BASE) as client:  # one loop, shared by concurrent requests
        yield client


def test_datasets_and_models(client: TestClient) -> None:
    datasets = client.get("/api/datasets").json()
    models = client.get("/api/models").json()

    assert len(datasets) == 36
    ready = [d for d in datasets if d["state"] == "ready"]
    assert len(ready) == 12 and {d["tier"] for d in ready} == {"quick"}
    assert {(d["cases"], d["size"]) for d in ready} == {(2, 10)}
    assert [m["id"] for m in models] == [MODEL_A, MODEL_B]


def test_a_started_run_finishes_and_is_listed_and_read(client: TestClient, root: Path) -> None:
    """Matrix: UI. Start a run; it is listed, and reads back with its summary and cases."""
    response = client.post(
        "/api/runs",
        json={"tier": "quick", "models": [MODEL_A, MODEL_B], "operations": ["translate"]},
        headers=ORIGIN,
    )

    assert response.status_code == 202
    run_id = response.json()["id"]
    [listed] = client.get("/api/runs").json()
    assert (listed["id"], listed["status"], listed["completed"]) == (run_id, "done", 8)
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["judge"] == LUNA and len(run["results"]) == 8
    assert [m["model"] for m in run["summary"]["models"]] == [MODEL_A, MODEL_B]
    assert {c["mean"] for c in run["summary"]["cells"]} == {4.0}
    saved = load_run(root, run_id)
    assert saved is not None and saved.model_dump(mode="json") == run  # reloads identically


def test_a_run_needing_a_missing_dataset_is_422_naming_it(client: TestClient) -> None:
    response = client.post(
        "/api/runs", json={"tier": "medium", "models": [MODEL_A]}, headers=ORIGIN
    )

    assert response.status_code == 422
    assert "en/generate_vocabulary/medium.json" in response.json()["detail"]


def test_a_repeated_language_or_operation_runs_once(client: TestClient) -> None:
    body = {
        "tier": "quick",
        "models": [MODEL_A],
        "languages": ["en", "en"],
        "operations": ["translate", "check_grammar", "translate"],
    }

    run_id = client.post("/api/runs", json=body, headers=ORIGIN).json()["id"]

    run = client.get(f"/api/runs/{run_id}").json()
    assert (run["languages"], run["operations"]) == (["en"], ["translate", "check_grammar"])
    assert run["total"] == len(run["results"]) == 4
    assert {c["cases"] for c in run["summary"]["cells"]} == {2}


def test_unreadable_files_do_not_break_the_lists(client: TestClient, root: Path) -> None:
    (root / "runs").mkdir(exist_ok=True)
    (root / "runs" / "20000101-000000-abcdef.json").write_text("{}", encoding="utf-8")
    (root / "datasets" / "en" / "translate" / "quick.json").write_text("{}", encoding="utf-8")

    runs = client.get("/api/runs")
    datasets = client.get("/api/datasets")

    assert runs.status_code == 200 and runs.json() == []
    assert datasets.status_code == 200 and len(datasets.json()) == 36
    states = {(d["language"], d["operation"], d["tier"]): d["state"] for d in datasets.json()}
    assert states[("en", "translate", "quick")] == "invalid"
    assert list(states.values()).count("ready") == 11


@pytest.mark.parametrize("models", [[], ["", "  "]])
def test_a_run_needs_a_model(client: TestClient, models: list[str]) -> None:
    response = client.post("/api/runs", json={"tier": "quick", "models": models}, headers=ORIGIN)

    assert response.status_code == 422


@pytest.mark.parametrize("run_id", ["20261204-120000-abcdef", "nope", "..%2Fdatasets"])
def test_an_unknown_run_is_404(client: TestClient, run_id: str) -> None:
    assert client.get(f"/api/runs/{run_id}").status_code == 404


def test_a_run_left_running_by_an_ended_process_reads_as_interrupted(
    client: TestClient, root: Path
) -> None:
    datasets = seed_datasets(root, Tier.QUICK, operations=[Operation.TRANSLATE])
    stale = new_run(Tier.QUICK, [MODEL_A], datasets, LUNA)
    save_run(root, stale)

    run = client.get(f"/api/runs/{stale.id}").json()

    assert (run["status"], run["error"]) == (RunStatus.FAILED, "interrupted")
    assert client.get("/api/runs").json()[0]["status"] == "failed"


def test_foreign_hosts_and_origins_are_refused(client: TestClient) -> None:
    body = {"tier": "quick", "models": [MODEL_A]}

    assert client.get("/api/runs", headers={"Host": "evil.example:8788"}).status_code == 403
    assert client.post("/api/runs", json=body).status_code == 403  # no Origin
    foreign = {"Origin": "http://evil.example"}
    assert client.post("/api/runs", json=body, headers=foreign).status_code == 403


def test_the_page_and_its_assets_are_served(client: TestClient) -> None:
    page = client.get("/")

    assert page.status_code == 200 and "LanguageLab evaluator" in page.text
    assert client.get("/static/eval.js").status_code == 200
    assert client.get("/static/eval.css").status_code == 200


# Plan evaluator-dataset-management

EN_TRANSLATE = "/api/datasets/en/translate/quick"


def _slot(client: TestClient, lang: str, op: str, tier: str) -> dict[str, Any]:
    return next(
        d
        for d in client.get("/api/datasets").json()
        if (d["language"], d["operation"], d["tier"]) == (lang, op, tier)
    )


def test_a_dataset_reads_back_with_its_cases(client: TestClient) -> None:
    """Matrix: Examine."""
    dataset = client.get(EN_TRANSLATE).json()

    assert (dataset["language"], dataset["operation"], dataset["tier"]) == (
        "en",
        "translate",
        "quick",
    )
    assert [c["id"] for c in dataset["cases"]] == ["c001", "c002"]
    assert dataset["cases"][0]["input"] == {"target": "en seed 1"}
    assert dataset["cases"][0]["golden"] == {"russian": "перевод"}


@pytest.mark.parametrize(
    "url",
    [
        "/api/datasets/de/translate/quick",
        "/api/datasets/en/nope/quick",
        "/api/datasets/en/translate/huge",
        "/api/datasets/en/translate/medium",  # a slot with no file
    ],
)
def test_an_unknown_slot_or_missing_file_is_404(client: TestClient, url: str) -> None:
    assert client.get(url).status_code == 404


def test_a_corrected_case_is_saved_and_stamped(client: TestClient, root: Path) -> None:
    """Matrix: Correct."""
    body = {"input": {"target": "Break a leg!"}, "golden": {"russian": "Ни пуха ни пера!"}}

    response = client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN)

    assert response.status_code == 200
    saved = response.json()
    assert saved["updated"] is not None
    assert saved["cases"][0] == {"id": "c001", **body}
    on_disk = load_dataset(root, Language.EN, Operation.TRANSLATE, Tier.QUICK)
    assert on_disk.cases[0].golden == {"russian": "Ни пуха ни пера!"}
    assert _slot(client, "en", "translate", "quick")["updated"] == saved["updated"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"input": {"target": "x"}, "golden": {"russian": ""}}, "golden.russian"),
        ({"input": {"target": "x"}, "golden": {"nope": 1}}, "golden.russian"),
        ({"input": {"tgt": "x"}, "golden": {"russian": "да"}}, "input.t"),
        ({"input": "x", "golden": {"russian": "да"}}, "input"),
    ],
)
def test_an_invalid_case_is_422_naming_the_field_and_nothing_is_saved(
    client: TestClient, root: Path, body: dict, field: str
) -> None:
    path = dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK)
    before = path.read_bytes()

    response = client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN)

    assert response.status_code == 422
    assert response.json()["detail"].startswith(field)
    assert path.read_bytes() == before


def test_a_case_body_that_is_not_json_is_422(client: TestClient) -> None:
    response = client.put(
        f"{EN_TRANSLATE}/cases/c001",
        content=b"{not json",
        headers={**ORIGIN, "Content-Type": "application/json"},
    )

    assert response.status_code == 422


def test_an_unknown_case_is_404(client: TestClient) -> None:
    body = {"input": {"target": "x"}, "golden": {"russian": "да"}}

    assert client.put(f"{EN_TRANSLATE}/cases/c099", json=body, headers=ORIGIN).status_code == 404
    assert client.delete(f"{EN_TRANSLATE}/cases/c099", headers=ORIGIN).status_code == 404


def test_cases_are_added_and_deleted_but_never_the_last(client: TestClient) -> None:
    """Matrix: Add / delete case."""
    body = {"input": {"target": "new one"}, "golden": {"russian": "новый"}}

    added = client.post(f"{EN_TRANSLATE}/cases", json=body, headers=ORIGIN)
    assert added.status_code == 201
    assert [c["id"] for c in added.json()["cases"]] == ["c001", "c002", "c003"]

    for case_id in ("c001", "c003"):
        assert client.delete(f"{EN_TRANSLATE}/cases/{case_id}", headers=ORIGIN).status_code == 200
    last = client.delete(f"{EN_TRANSLATE}/cases/c002", headers=ORIGIN)

    assert last.status_code == 422 and "at least one case" in last.json()["detail"]
    assert [c["id"] for c in client.get(EN_TRANSLATE).json()["cases"]] == ["c002"]


def test_ask_reference_answers_an_input_without_saving(
    client: TestClient, root: Path, answerer: FakeAnswerer
) -> None:
    """Matrix: Re-answer."""
    path = dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK)
    before = path.read_bytes()

    response = client.post(
        f"{EN_TRANSLATE}/answer", json={"input": {"target": "hi"}}, headers=ORIGIN
    )

    assert response.status_code == 200
    assert response.json() == {"golden": {"russian": "ответ на hi"}}
    assert answerer.inputs == [{"target": "hi"}]
    assert path.read_bytes() == before


def test_ask_reference_validates_the_input(client: TestClient, answerer: FakeAnswerer) -> None:
    response = client.post(f"{EN_TRANSLATE}/answer", json={"input": {}}, headers=ORIGIN)

    assert response.status_code == 422 and response.json()["detail"].startswith("input.target")
    assert answerer.inputs == []


def test_a_reference_failure_is_its_error_code(client: TestClient, answerer: FakeAnswerer) -> None:
    answerer.fails = True

    response = client.post(
        f"{EN_TRANSLATE}/answer", json={"input": {"target": "hi"}}, headers=ORIGIN
    )

    assert response.status_code == 502 and response.json()["detail"] == "llm_failed"


def test_generating_a_missing_slot_makes_it_ready(
    client: TestClient, generator: FakeGenerator
) -> None:
    """Matrix: Create."""
    response = client.post(
        "/api/datasets/fr/examples/medium/generate", json={"force": False}, headers=ORIGIN
    )

    assert response.status_code == 202 and response.json()["state"] == "generating"
    slot = _slot(client, "fr", "examples", "medium")
    assert (slot["state"], slot["cases"], slot["size"]) == ("ready", 30, 30)
    assert generator.calls == [(Language.FR, Operation.EXAMPLES, Tier.MEDIUM, False)]


def test_a_failed_generation_is_shown_and_writes_nothing(
    client: TestClient, root: Path, generator: FakeGenerator
) -> None:
    generator.fails = True

    client.post("/api/datasets/fr/translate/medium/generate", json={}, headers=ORIGIN)

    slot = _slot(client, "fr", "translate", "medium")
    assert slot["state"] == "failed" and "only 3 of 10 cases" in slot["error"]
    assert not dataset_path(root, Language.FR, Operation.TRANSLATE, Tier.MEDIUM).exists()


def test_regenerating_needs_force_and_replaces_the_file(
    client: TestClient, generator: FakeGenerator
) -> None:
    """Matrix: Regenerate."""
    url = f"{EN_TRANSLATE}/generate"

    assert client.post(url, json={"force": False}, headers=ORIGIN).status_code == 409
    assert client.post(url, json={"force": True}, headers=ORIGIN).status_code == 202

    slot = _slot(client, "en", "translate", "quick")
    assert (slot["state"], slot["cases"]) == ("ready", 10)
    assert client.get(EN_TRANSLATE).json()["cases"][0]["input"] == {"target": "en generated 1"}


def test_a_generating_slot_cannot_be_edited_or_started_again(
    client: TestClient, generator: FakeGenerator
) -> None:
    generator.release.clear()
    body = {"input": {"target": "x"}, "golden": {"russian": "да"}}
    url = f"{EN_TRANSLATE}/generate"

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(client.post, url, json={"force": True}, headers=ORIGIN)
        assert generator.started.wait(10)
        try:
            assert _slot(client, "en", "translate", "quick")["state"] == "generating"
            assert client.post(url, json={"force": True}, headers=ORIGIN).status_code == 409
            put = client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN)
            assert put.status_code == 409
            assert (
                client.post(f"{EN_TRANSLATE}/cases", json=body, headers=ORIGIN).status_code == 409
            )
            assert client.delete(f"{EN_TRANSLATE}/cases/c001", headers=ORIGIN).status_code == 409
        finally:
            generator.release.set()
        assert first.result(10).status_code == 202

    assert _slot(client, "en", "translate", "quick")["state"] == "ready"
    assert client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN).status_code == 200
    assert len(generator.calls) == 1


def test_the_dataset_routes_are_behind_the_origin_guard(client: TestClient) -> None:
    body = {"input": {"target": "x"}, "golden": {"russian": "да"}}
    foreign = {"Origin": "http://evil.example"}

    assert client.put(f"{EN_TRANSLATE}/cases/c001", json=body).status_code == 403
    assert client.post(f"{EN_TRANSLATE}/cases", json=body, headers=foreign).status_code == 403
    assert client.delete(f"{EN_TRANSLATE}/cases/c001", headers=foreign).status_code == 403
    assert client.post(f"{EN_TRANSLATE}/answer", json={"input": body["input"]}).status_code == 403
    assert client.post(f"{EN_TRANSLATE}/generate", json={}, headers=foreign).status_code == 403
    assert client.get(EN_TRANSLATE, headers={"Host": "evil.example"}).status_code == 403


def test_a_run_uses_the_edited_case_and_a_past_run_keeps_its_copy(client: TestClient) -> None:
    """Acceptance: a run carries the edited input and golden; a saved report doesn't change."""
    run_body = {
        "tier": "quick",
        "models": [MODEL_A],
        "languages": ["en"],
        "operations": ["translate"],
    }
    before_id = client.post("/api/runs", json=run_body, headers=ORIGIN).json()["id"]
    edit = {"input": {"target": "Break a leg!"}, "golden": {"russian": "Ни пуха ни пера!"}}
    client.put(f"{EN_TRANSLATE}/cases/c001", json=edit, headers=ORIGIN)

    after_id = client.post("/api/runs", json=run_body, headers=ORIGIN).json()["id"]

    after = client.get(f"/api/runs/{after_id}").json()
    [edited] = [r for r in after["results"] if r["case_id"] == "c001"]
    assert (edited["input"], edited["golden"]) == (edit["input"], edit["golden"])
    before = client.get(f"/api/runs/{before_id}").json()
    [kept] = [r for r in before["results"] if r["case_id"] == "c001"]
    assert kept["input"] == {"target": "en seed 1"} and kept["golden"] == {"russian": "перевод"}


def test_a_sibling_tier_cannot_be_edited_or_generated_while_one_generates(
    client: TestClient, generator: FakeGenerator
) -> None:
    """Tiers of one Language × Operation share no Target, so one generates at a time."""
    generator.release.clear()
    body = {"input": {"target": "x"}, "golden": {"russian": "да"}}

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(
            client.post, "/api/datasets/en/translate/medium/generate", json={}, headers=ORIGIN
        )
        assert generator.started.wait(10)
        try:
            sibling = client.post(
                "/api/datasets/en/translate/comprehensive/generate", json={}, headers=ORIGIN
            )
            assert sibling.status_code == 409
            put = client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN)
            assert put.status_code == 409
            other = client.put(
                "/api/datasets/fr/translate/quick/cases/c001", json=body, headers=ORIGIN
            )
            assert other.status_code == 200  # another language is independent
        finally:
            generator.release.set()
        assert first.result(10).status_code == 202

    assert client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN).status_code == 200
    assert len(generator.calls) == 1


def test_a_failed_regeneration_keeps_the_file_and_an_edit_clears_the_failure(
    client: TestClient, generator: FakeGenerator
) -> None:
    generator.fails = True
    client.post(f"{EN_TRANSLATE}/generate", json={"force": True}, headers=ORIGIN)

    slot = _slot(client, "en", "translate", "quick")
    assert (slot["state"], slot["cases"], slot["size"]) == ("failed", 2, 10)
    assert "only 3 of 10 cases" in slot["error"]
    assert client.get(EN_TRANSLATE).status_code == 200  # still open-able

    body = {"input": {"target": "x"}, "golden": {"russian": "да"}}
    assert client.put(f"{EN_TRANSLATE}/cases/c001", json=body, headers=ORIGIN).status_code == 200

    slot = _slot(client, "en", "translate", "quick")
    assert (slot["state"], slot["error"]) == ("ready", None)


# Plan evaluator-console-logs: the request log, background starts and ends, and exceptions


@pytest.fixture
def eval_log(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, logger=log.LOGGER_NAME)
    return caplog


def _logged(caplog: pytest.LogCaptureFixture, level: int | None = None) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if r.name == log.LOGGER_NAME and (level is None or r.levelno == level)
    ]


def test_each_api_request_is_logged_with_method_path_status_and_time(
    client: TestClient, eval_log: pytest.LogCaptureFixture
) -> None:
    client.get("/api/runs")
    client.get("/api/runs/20000101-000000-abcdef")
    client.get("/api/runs", headers={"Host": "evil.example:8788"})

    lines = [r for r in _logged(eval_log, logging.INFO) if r.context == "api"]
    texts = [r.getMessage() for r in lines]
    assert re.fullmatch(r"GET /api/runs 200 \d+(\.\d+)? ms", texts[0])
    assert texts[1].startswith("GET /api/runs/20000101-000000-abcdef 404 ")
    assert texts[2].startswith("GET /api/runs 403 ")  # refused requests too


def test_the_page_and_assets_are_logged_at_debug_only(
    client: TestClient, eval_log: pytest.LogCaptureFixture
) -> None:
    client.get("/")

    [line] = [r for r in _logged(eval_log) if r.getMessage().startswith("GET / ")]
    assert line.levelno == logging.DEBUG


def test_a_background_run_logs_its_start_and_end(
    client: TestClient, eval_log: pytest.LogCaptureFixture
) -> None:
    run_id = client.post(
        "/api/runs", json={"tier": "quick", "models": [MODEL_A], "operations": ["translate"]},
        headers=ORIGIN,
    ).json()["id"]  # fmt: skip

    tagged = [r.getMessage() for r in _logged(eval_log) if r.context == f"run {run_id}"]
    assert "background run started" in tagged
    assert any(m.startswith("starting: tier quick") for m in tagged)
    assert "background run finished: done" in tagged


def test_a_background_generation_logs_its_start_end_and_failure(
    client: TestClient, generator: FakeGenerator, eval_log: pytest.LogCaptureFixture
) -> None:
    client.post("/api/datasets/fr/examples/medium/generate", json={}, headers=ORIGIN)
    generator.fails = True
    client.post("/api/datasets/fr/translate/medium/generate", json={}, headers=ORIGIN)

    ok = [r.getMessage() for r in _logged(eval_log) if r.context == "gen fr/examples/medium"]
    assert ok == [f"background generation started with {LUNA}", "background generation finished"]
    [error] = [
        r for r in _logged(eval_log, logging.ERROR) if r.context == "gen fr/translate/medium"
    ]
    assert "only 3 of 10 cases" in error.getMessage()


def test_an_exception_in_a_background_generation_is_logged_with_its_traceback(
    client: TestClient, generator: FakeGenerator, eval_log: pytest.LogCaptureFixture
) -> None:
    """Matrix: unexpected exception. The slot is failed as today."""
    generator.raises = True

    client.post("/api/datasets/fr/translate/medium/generate", json={}, headers=ORIGIN)

    assert _slot(client, "fr", "translate", "medium")["state"] == "failed"
    [error] = [r for r in _logged(eval_log, logging.ERROR) if r.exc_info]
    assert "unexpected error" in error.getMessage() and "generator bug" in eval_log.text


def test_an_exception_in_a_route_is_logged_with_its_traceback(
    root: Path, eval_log: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from language_lab.evals import web

    def broken(_: Path) -> Any:
        raise RuntimeError("route bug")

    monkeypatch.setattr(web, "list_slots", broken)
    app = create_eval_app(
        root, candidate=lambda model: FakeLlm(), judge=lambda model: FakeJudge(4),
        list_models=_models,
    )  # fmt: skip
    with TestClient(app, base_url=BASE, raise_server_exceptions=False) as client:
        assert client.get("/api/datasets").status_code == 500

    [error] = _logged(eval_log, logging.ERROR)
    assert error.getMessage() == "GET /api/datasets failed: unexpected error"
    assert error.exc_info and error.context == "api"


def test_a_reference_failure_is_logged_with_its_code(
    client: TestClient, answerer: FakeAnswerer, eval_log: pytest.LogCaptureFixture
) -> None:
    answerer.fails = True

    client.post(f"{EN_TRANSLATE}/answer", json={"input": {"target": "hi"}}, headers=ORIGIN)

    [warning] = _logged(eval_log, logging.WARNING)
    assert warning.getMessage() == f"reference answer of {LUNA} failed: llm_failed"
    assert warning.context == "ask en/translate"


# Plan evaluator-ollama-totals-delete-reference


def test_deleting_a_ready_dataset_removes_its_file(client: TestClient, root: Path) -> None:
    """Matrix: Delete dataset. File removed, slot missing; a second delete is 404."""
    path = dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK)

    response = client.delete(EN_TRANSLATE, headers=ORIGIN)

    assert response.status_code == 200
    assert (response.json()["state"], response.json()["cases"]) == ("missing", None)
    assert not path.exists()
    assert _slot(client, "en", "translate", "quick")["state"] == "missing"
    assert client.delete(EN_TRANSLATE, headers=ORIGIN).status_code == 404
    assert client.delete("/api/datasets/xx/translate/quick", headers=ORIGIN).status_code == 404


def test_a_past_run_keeps_its_copy_of_a_deleted_dataset(client: TestClient) -> None:
    body = {"tier": "quick", "models": [MODEL_A], "operations": ["translate"]}
    run_id = client.post("/api/runs", json=body, headers=ORIGIN).json()["id"]

    assert client.delete(EN_TRANSLATE, headers=ORIGIN).status_code == 200

    run = client.get(f"/api/runs/{run_id}").json()
    assert len([r for r in run["results"] if r["language"] == "en"]) == 2


def test_a_dataset_cannot_be_deleted_while_a_sibling_generates(
    client: TestClient, root: Path, generator: FakeGenerator
) -> None:
    """Matrix: Delete dataset while generating → 409."""
    generator.release.clear()
    url = "/api/datasets/en/translate/medium/generate"

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(client.post, url, json={}, headers=ORIGIN)
        assert generator.started.wait(10)
        try:
            assert client.delete(EN_TRANSLATE, headers=ORIGIN).status_code == 409
        finally:
            generator.release.set()
        assert first.result(10).status_code == 202

    assert dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK).exists()


def test_deleting_clears_a_stale_failure(client: TestClient, generator: FakeGenerator) -> None:
    generator.fails = True
    client.post(f"{EN_TRANSLATE}/generate", json={"force": True}, headers=ORIGIN)
    assert _slot(client, "en", "translate", "quick")["state"] == "failed"

    client.delete(EN_TRANSLATE, headers=ORIGIN)

    slot = _slot(client, "en", "translate", "quick")
    assert (slot["state"], slot["error"]) == ("missing", None)


def test_delete_is_behind_the_origin_guard(client: TestClient, root: Path) -> None:
    assert client.delete(EN_TRANSLATE).status_code == 403
    assert client.delete(EN_TRANSLATE, headers={"Origin": "http://evil.example"}).status_code == 403
    assert dataset_path(root, Language.EN, Operation.TRANSLATE, Tier.QUICK).exists()


def test_generate_and_ask_use_the_reference_given(
    client: TestClient, generator: FakeGenerator, answerer: FakeAnswerer
) -> None:
    """Matrix: Other reference. The dataset records it; without one it is the default."""
    local = "ollama/qwen3:8b"

    client.post(
        "/api/datasets/fr/examples/medium/generate", json={"reference": local}, headers=ORIGIN
    )
    client.post("/api/datasets/fr/translate/medium/generate", json={}, headers=ORIGIN)
    client.post(
        f"{EN_TRANSLATE}/answer",
        json={"input": {"target": "hi"}, "reference": f"  {local} "},
        headers=ORIGIN,
    )

    assert generator.references == [local, LUNA]
    assert _slot(client, "fr", "examples", "medium")["reference"] == local
    assert answerer.references == [local]


def test_a_failed_generation_with_another_reference_writes_nothing(
    client: TestClient, root: Path, generator: FakeGenerator
) -> None:
    generator.fails = True

    client.post(
        "/api/datasets/fr/translate/medium/generate",
        json={"reference": "ollama/qwen3:8b"},
        headers=ORIGIN,
    )

    assert _slot(client, "fr", "translate", "medium")["state"] == "failed"
    assert not dataset_path(root, Language.FR, Operation.TRANSLATE, Tier.MEDIUM).exists()


@pytest.mark.parametrize("reference", ["", "   "])
def test_a_blank_reference_is_422(
    client: TestClient, generator: FakeGenerator, answerer: FakeAnswerer, reference: str
) -> None:
    generate = client.post(
        "/api/datasets/fr/translate/medium/generate",
        json={"reference": reference},
        headers=ORIGIN,
    )
    answer = client.post(
        f"{EN_TRANSLATE}/answer",
        json={"input": {"target": "hi"}, "reference": reference},
        headers=ORIGIN,
    )

    assert generate.status_code == answer.status_code == 422
    assert generator.calls == [] and answerer.inputs == []


def _models_app(root: Path, hosted: Any, local: Any) -> TestClient:
    return TestClient(
        create_eval_app(
            root,
            candidate=lambda model: FakeLlm(),
            judge=lambda model: FakeJudge(4),
            list_models=hosted,
            list_local_models=local,
        ),
        base_url=BASE,
    )


async def _local() -> list[ModelInfo]:
    return [ModelInfo(id="ollama/qwen3:8b", name="qwen3:8b (Ollama, local)")]


async def _down() -> list[ModelInfo]:
    raise ConnectionError("down")


def test_the_model_list_is_openrouters_then_ollamas(root: Path) -> None:
    with _models_app(root, _models, _local) as client:
        assert [m["id"] for m in client.get("/api/models").json()] == [
            MODEL_A,
            MODEL_B,
            "ollama/qwen3:8b",
        ]


def test_either_model_list_alone_when_the_other_cannot_be_read(root: Path) -> None:
    with _models_app(root, _models, _down) as client:
        assert [m["id"] for m in client.get("/api/models").json()] == [MODEL_A, MODEL_B]
    with _models_app(root, _down, _local) as client:
        assert [m["id"] for m in client.get("/api/models").json()] == ["ollama/qwen3:8b"]
    with _models_app(root, _down, _down) as client:
        assert client.get("/api/models").status_code == 502


def test_openrouters_list_is_cached_only_once_read(root: Path) -> None:
    calls = []

    async def flaky() -> list[ModelInfo]:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("blip")
        return await _models()

    with _models_app(root, flaky, _local) as client:
        assert [m["id"] for m in client.get("/api/models").json()] == ["ollama/qwen3:8b"]
        assert len(client.get("/api/models").json()) == 3
        assert len(client.get("/api/models").json()) == 3

    assert len(calls) == 2


def test_the_runs_list_carries_each_models_rank_mean_and_total(client: TestClient) -> None:
    """Matrix: Totals, in the runs list."""
    body = {"tier": "quick", "models": [MODEL_A, MODEL_B], "operations": ["translate"]}
    run_id = client.post("/api/runs", json=body, headers=ORIGIN).json()["id"]

    [listed] = client.get("/api/runs").json()
    run = client.get(f"/api/runs/{run_id}").json()

    standings = [
        (s["model"], s["rank"], s["mean"], s["total"], s["max_total"])
        for s in listed["leaderboard"]
    ]
    assert standings == [(MODEL_A, 1, 4.0, 16, 20), (MODEL_B, 1, 4.0, 16, 20)]
    [overall_a, _] = run["summary"]["models"]
    assert (overall_a["total"], overall_a["max_total"]) == (16, 20)
    assert overall_a["latency_ms_mean"] is not None


def test_an_old_run_file_reads_back_with_totals(client: TestClient, root: Path) -> None:
    """AC: an old run file without the new fields shows totals and latency."""
    body = {"tier": "quick", "models": [MODEL_A], "operations": ["translate"]}
    run_id = client.post("/api/runs", json=body, headers=ORIGIN).json()["id"]
    path = root / "runs" / f"{run_id}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["leaderboard"]
    for stats in [*saved["summary"]["models"], *saved["summary"]["cells"]]:
        for name in ("total", "max_total", "latency_ms_mean"):
            del stats[name]
    path.write_text(json.dumps(saved), encoding="utf-8")

    run = client.get(f"/api/runs/{run_id}").json()
    [listed] = client.get("/api/runs").json()

    assert run["summary"]["models"][0]["max_total"] == 20
    assert run["summary"]["cells"][0]["latency_ms_mean"] is not None
    assert listed["leaderboard"][0]["total"] == 16
