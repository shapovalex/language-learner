"""Plan translation-model-evaluator: the evaluator's JSON API over TestClient, with fake
candidates and a fake judge. A background run finishes before TestClient returns.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from language_lab.evals.datasets import Operation, Tier
from language_lab.evals.models import ModelInfo, parse_models
from language_lab.evals.runner import RunStatus, load_run, new_run, save_run
from language_lab.evals.web import create_eval_app
from tests.fakes.llm import FakeLlm
from tests.support.evals import LUNA, MODEL_A, MODEL_B, FakeJudge, models_body, seed_datasets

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
def client(root: Path) -> TestClient:
    app = create_eval_app(
        root,
        candidate=lambda model: FakeLlm(),
        judge=lambda model: FakeJudge(4),
        list_models=_models,
    )
    return TestClient(app, base_url=BASE)


def test_datasets_and_models(client: TestClient) -> None:
    datasets = client.get("/api/datasets").json()
    models = client.get("/api/models").json()

    assert len(datasets) == 12 and {d["tier"] for d in datasets} == {"quick"}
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
    assert datasets.status_code == 200 and len(datasets.json()) == 11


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
