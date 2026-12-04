"""Plan translation-model-evaluator: `language-lab-eval` end to end over the OpenRouter stub."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from language_lab.evals.cli import main as cli_main
from language_lab.evals.runner import load_run
from tests.support.app_env import config_values
from tests.support.evals import MODEL_A, MODEL_B, OpenRouterStub, busy, models_body
from tests.support.fixtures.settings import ConfigFiles

pytestmark = pytest.mark.p1


def main(argv: list[str], **kwargs: Any) -> int:
    """The command in its own thread: it runs its own event loop, which Playwright's running
    loop in this thread would refuse (see `tests.support.aio`).
    """
    with ThreadPoolExecutor(max_workers=1) as worker:
        return worker.submit(cli_main, argv, **kwargs).result()


@pytest.fixture
def keyed(config_files: ConfigFiles) -> ConfigFiles:
    config_files.write_home(config_values())
    return config_files


def test_no_key_exits_1_with_a_message(
    config_files: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Matrix: no key."""
    config_files.write_home(config_values(OPENROUTER_API_KEY=""))

    with pytest.raises(SystemExit) as caught:
        main(["datasets", "--dir", str(tmp_path / "evals")])

    assert caught.value.code == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().err
    assert not (tmp_path / "evals").exists()


def test_without_dev_mode_or_a_home_config_the_repo_env_is_read(
    config_files: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run from the repository without LANGUAGE_LAB_DEV: the dev `./.env` holds the key."""
    config_files.write_repo(config_values(OPENROUTER_API_KEY=""))

    with pytest.raises(SystemExit) as caught:
        main(["datasets", "--dir", str(tmp_path / "evals")])

    # It got as far as the key in ./.env, not "no config at ~/.config/..."
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert "OPENROUTER_API_KEY is empty" in err
    assert str(config_files.repo) in err


def test_run_with_a_missing_dataset_exits_1_naming_it(
    keyed: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Matrix: run. Missing dataset → exit 1 naming it."""
    with pytest.raises(SystemExit) as caught:
        main(["run", "--dir", str(tmp_path), "--tier", "quick", "--models", MODEL_A])

    assert caught.value.code == 1
    assert str(Path("datasets") / "en" / "generate_vocabulary" / "quick.json") in (
        capsys.readouterr().err
    )


def test_datasets_then_run_then_runs(
    keyed: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Matrix: generate datasets, then run two models on the quick tier."""
    stub = OpenRouterStub(invalid_models={MODEL_B})
    root = str(tmp_path / "evals")
    scope = ["--language", "en", "--operation", "translate"]

    assert main(["datasets", "--dir", root, *scope], transport=stub.transport) == 0
    out = capsys.readouterr().out
    assert out.count("wrote ") == 3

    models = f"{MODEL_A},{MODEL_B}"
    code = main(
        ["run", "--dir", root, "--tier", "quick", "--models", models, *scope],
        transport=stub.transport,
    )

    assert code == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[1].split()[:3] == ["1", MODEL_A, "4.00"]
    assert lines[2].split()[:3] == ["2", MODEL_B, "0.00"]
    assert "en / translate" in out
    run_id = out.strip().rsplit("/", 1)[1].removesuffix(".json")
    run = load_run(Path(root), run_id)
    assert run is not None and run.total == 20 and len(run.results) == 20
    # nothing but counts, ids and scores on stdout: no input, golden or answer (AD-15)
    assert "перевод" not in out and "target" not in out

    assert main(["runs", "--dir", root]) == 0
    assert run_id in capsys.readouterr().out


def test_models_lists_structured_output_models_only(capsys: pytest.CaptureFixture[str]) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=models_body()))

    assert main(["models"], transport=transport) == 0

    ids = [line.split()[0] for line in capsys.readouterr().out.splitlines()]
    assert ids == [MODEL_A, MODEL_B]


def test_run_file_is_plain_json(keyed: ConfigFiles, tmp_path: Path) -> None:
    stub = OpenRouterStub()
    root = tmp_path / "evals"
    scope = ["--language", "fr", "--operation", "check_grammar", "--tier", "quick"]
    main(["datasets", "--dir", str(root), *scope], transport=stub.transport)

    main(
        ["run", "--dir", str(root), *scope, "--models", MODEL_A],
        transport=stub.transport,
    )

    [path] = (root / "runs").glob("*.json")
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body["status"] == "done" and body["summary"]["models"][0]["mean"] == 4.0


@pytest.mark.parametrize("value", ["0", "-1", "x"])
def test_concurrency_below_1_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    for command in (["datasets"], ["run", "--tier", "quick", "--models", MODEL_A], ["serve"]):
        with pytest.raises(SystemExit) as caught:
            main([*command, "--dir", str(tmp_path), "--concurrency", value])

        assert caught.value.code == 2
        assert "--concurrency" in capsys.readouterr().err


def _seeded(stub: OpenRouterStub, root: Path) -> list[str]:
    scope = ["--language", "fr", "--operation", "translate", "--tier", "quick"]
    assert main(["datasets", "--dir", str(root), *scope], transport=stub.transport) == 0
    return scope


def test_busy_retries_0_sends_once_and_the_summary_counts_infra(
    keyed: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Matrix: no retry. One request per case, `infra_failed`, in the summary's infra column."""
    stub = OpenRouterStub()
    root = tmp_path / "evals"
    scope = _seeded(stub, root)
    stub.refused[MODEL_A] = busy(retry_after="1")
    capsys.readouterr()

    code = main(
        ["run", "--dir", str(root), *scope, "--models", MODEL_A, "--busy-retries", "0"],
        transport=stub.transport,
    )

    assert code == 0
    assert [body["models"] for body in stub.sent].count([MODEL_A]) == 10
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split()[-1] == "infra"
    # rank, model, mean, scored, fail, judge, infra
    assert lines[1].split() == ["-", MODEL_A, "-", "0", "0", "0", "10"]


def test_busy_retries_reaches_the_candidate_clients(
    keyed: ConfigFiles, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--busy-retries 1`: a refusal with `Retry-After: 0` is waited out (no real wait) once."""
    stub = OpenRouterStub(score=5)
    root = tmp_path / "evals"
    scope = _seeded(stub, root)
    stub.scripted[MODEL_A] = [busy(retry_after="0")]
    capsys.readouterr()

    code = main(
        ["run", "--dir", str(root), *scope, "--models", MODEL_A, "--busy-retries", "1"],
        transport=stub.transport,
    )

    assert code == 0
    assert [body["models"] for body in stub.sent].count([MODEL_A]) == 11
    assert capsys.readouterr().out.splitlines()[1].split() == [
        "1",
        MODEL_A,
        "5.00",
        "10",
        "0",
        "0",
        "0",
    ]


@pytest.mark.parametrize("value", ["-1", "x"])
def test_busy_retries_below_0_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    for command in (["datasets"], ["run", "--tier", "quick", "--models", MODEL_A], ["serve"]):
        with pytest.raises(SystemExit) as caught:
            main([*command, "--dir", str(tmp_path), "--busy-retries", value])

        assert caught.value.code == 2
        assert "--busy-retries" in capsys.readouterr().err
