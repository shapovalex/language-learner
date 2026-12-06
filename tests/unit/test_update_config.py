"""Default model lists (2026-12-05): `update_config` edits the active `.env` for the Setup screen.

Validated before any write (an invalid or unsafe value names its key and leaves the file as it
was); written atomically, mode 0600, keeping comments, order and unknown lines; a missing key
is appended; a blank secret keeps the current one; a key the process env sets is refused.
"""

import os
import stat
from pathlib import Path

import pytest

from language_lab import settings as settings_module
from language_lab.settings import (
    EDITABLE_KEYS,
    SECRET_KEYS,
    ConfigUpdateError,
    config_fields,
    render_config,
    update_config,
)
from tests.support.app_env import dotenv_keys
from tests.support.fixtures.settings import SettingsFactory

pytestmark = [pytest.mark.p1]

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / "src" / "language_lab" / "env.example"


@pytest.fixture
def env_file(settings_factory: SettingsFactory, tmp_path: Path) -> Path:
    """A template `.env` with a key and an unknown line, the app env cleared."""
    settings_factory()  # clears the app's variables, HOME and cwd into tmp_path
    path = tmp_path / "config" / ".env"
    path.parent.mkdir()
    text = render_config(False, {"OPENROUTER_API_KEY": "sk-or-v1-secret"})
    path.write_text(text + "MY_OWN_NOTE=keep-me\n", encoding="utf-8")
    path.chmod(0o644)
    return path


def test_editable_keys_are_the_template_keys_but_dev() -> None:
    assert set(EDITABLE_KEYS) == dotenv_keys(ENV_EXAMPLE) - {"LANGUAGE_LAB_DEV"}
    assert SECRET_KEYS == {"OPENROUTER_API_KEY", "AZURE_SPEECH_KEY"}


def test_update_replaces_in_place_keeping_comments_and_unknown_lines(env_file: Path) -> None:
    before = env_file.read_text(encoding="utf-8")

    settings = update_config(env_file, {"OPENROUTER_MODELS": "anthropic/claude-haiku-5.5"})

    after = env_file.read_text(encoding="utf-8")
    assert settings.openrouter_models == ["anthropic/claude-haiku-5.5"]
    changed = [
        (old, new)
        for old, new in zip(before.splitlines(), after.splitlines(), strict=True)
        if old != new
    ]
    assert changed == [
        (
            "OPENROUTER_MODELS=anthropic/claude-opus-5.5",
            "OPENROUTER_MODELS=anthropic/claude-haiku-5.5",
        )
    ]
    assert "MY_OWN_NOTE=keep-me" in after


def test_every_dotenv_form_of_a_key_is_replaced_in_place(env_file: Path) -> None:
    env_file.write_text(
        "export ANKI_PREFIX=Old1\n  ANKI_PREFIX = Old2\nANKI_PREFIX_X=keep\n", encoding="utf-8"
    )

    settings = update_config(env_file, {"ANKI_PREFIX": "LabNew"})

    assert settings.anki_prefix == "LabNew"
    assert env_file.read_text(encoding="utf-8") == (
        "ANKI_PREFIX=LabNew\nANKI_PREFIX=LabNew\nANKI_PREFIX_X=keep\n"
    )


def test_missing_key_is_appended(env_file: Path) -> None:
    env_file.write_text("# mine\nOPENROUTER_API_KEY=sk-x", encoding="utf-8")  # no final newline

    update_config(env_file, {"ANKI_PREFIX": "LabTest"})

    assert env_file.read_text(encoding="utf-8") == (
        "# mine\nOPENROUTER_API_KEY=sk-x\nANKI_PREFIX=LabTest\n"
    )


def test_written_file_is_mode_600(env_file: Path) -> None:
    update_config(env_file, {"AZURE_SPEECH_REGION": "westeurope"})

    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_write_is_atomic_through_a_temp_file(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file is replaced by rename, never truncated in place; no temp file is left."""
    replaced: list[tuple[str, str]] = []
    real_replace = os.replace

    def spy(src: str, dst: object) -> None:
        replaced.append((str(src), str(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(settings_module.os, "replace", spy)

    update_config(env_file, {"AZURE_SPEECH_REGION": "westeurope"})

    assert len(replaced) == 1
    src, dst = replaced[0]
    assert Path(src).parent == env_file.parent and dst == str(env_file)
    assert sorted(p.name for p in env_file.parent.iterdir()) == [".env"]


def test_blank_secret_keeps_the_current_one(env_file: Path) -> None:
    settings = update_config(env_file, {"OPENROUTER_API_KEY": "", "AZURE_SPEECH_KEY": ""})

    assert settings.openrouter_api_key.get_secret_value() == "sk-or-v1-secret"
    assert "OPENROUTER_API_KEY=sk-or-v1-secret" in env_file.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("values", "key"),
    [
        ({"LANGUAGE_LAB_PORT": "abc"}, "LANGUAGE_LAB_PORT"),
        ({"TTS_EN_PROVIDER": "google"}, "TTS_EN_PROVIDER"),
        ({"ANKI_PREFIX": "1bad"}, "ANKI_PREFIX"),
        ({"OPENROUTER_MODELS": "a/x #comment"}, "OPENROUTER_MODELS"),
        ({"AZURE_SPEECH_REGION": "west europe"}, "AZURE_SPEECH_REGION"),
        ({"OPENROUTER_API_KEY": "sk-$HOME"}, "OPENROUTER_API_KEY"),
        ({"LANGUAGE_LAB_DEV": "1"}, "LANGUAGE_LAB_DEV"),
        ({"SOMETHING_ELSE": "x"}, "SOMETHING_ELSE"),
    ],
)
def test_invalid_or_unsafe_value_names_the_key_and_writes_nothing(
    env_file: Path, values: dict[str, str], key: str
) -> None:
    before = env_file.read_bytes()
    mode = env_file.stat().st_mode

    with pytest.raises(ConfigUpdateError) as caught:
        update_config(env_file, {"AZURE_SPEECH_REGION": "westeurope", **values})

    assert list(caught.value.errors) == [key]
    for value in values.values():
        assert value not in caught.value.errors[key]  # never the value (R-06)
    assert env_file.read_bytes() == before
    assert env_file.stat().st_mode == mode


def test_dev_mode_refuses_the_release_prefix(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGUAGE_LAB_DEV", "1")
    before = env_file.read_bytes()

    with pytest.raises(ConfigUpdateError) as caught:
        update_config(env_file, {"ANKI_PREFIX": "languagelab"})

    assert list(caught.value.errors) == ["ANKI_PREFIX"]
    assert env_file.read_bytes() == before


def test_key_set_by_the_process_env_is_refused(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANKI_PREFIX", "FromEnv")
    before = env_file.read_bytes()

    with pytest.raises(ConfigUpdateError) as caught:
        update_config(env_file, {"ANKI_PREFIX": "FromScreen"})

    assert caught.value.errors == {"ANKI_PREFIX": "set by environment; change it there"}
    assert env_file.read_bytes() == before


def test_fields_never_carry_a_secret_and_mark_env_overrides(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANKI_PREFIX", "FromEnv")

    fields = {field["key"]: field for field in config_fields(env_file)}

    assert list(fields) == list(EDITABLE_KEYS)
    assert fields["OPENROUTER_API_KEY"] == {
        "key": "OPENROUTER_API_KEY",
        "secret": True,
        "env": False,
        "set": True,
    }
    assert fields["AZURE_SPEECH_KEY"]["set"] is False
    assert fields["ANKI_PREFIX"] == {
        "key": "ANKI_PREFIX",
        "secret": False,
        "env": True,
        "value": "FromEnv",
    }
    assert fields["OPENROUTER_MODELS"]["value"] == "anthropic/claude-opus-5.5"
    assert "sk-or-v1-secret" not in repr(fields)


def test_missing_key_shows_its_default(env_file: Path) -> None:
    env_file.write_text("OPENROUTER_API_KEY=sk\n", encoding="utf-8")

    fields = {field["key"]: field for field in config_fields(env_file)}

    assert fields["LANGUAGE_LAB_PORT"]["value"] == "8787"
    assert fields["OPENROUTER_TTS_MODEL"]["value"] == "microsoft/mai-voice-2.1"
    assert fields["OPENROUTER_MODELS"]["value"] == ""
