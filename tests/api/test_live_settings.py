"""Live settings (2026-12-06): a Setup save applies the provider keys without a restart.

- `PUT /api/config` with only provider keys → `{restartRequired: false}`, and the next Draft,
  audio and assessment use adapters rebuilt from the saved file.
- A changed server or Anki key (`RESTART_KEYS`) → `{restartRequired: true}`; the provider keys
  in the same save still apply.
- A refused save rebuilds nothing. Injected doubles are never replaced.
- `/api/capabilities` and the readiness Azure tile follow Azure being added or removed.
- A replaced adapter isn't closed when it is replaced: it closes at shutdown.
"""

import asyncio
import functools
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from language_lab import app as app_module
from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.app import create_app
from language_lab.settings import Settings, render_config
from tests.fakes.anki_store import FakeAnkiStore
from tests.fakes.llm import FakeLlm
from tests.fakes.speech import FakeSpeech, FakeTts, FakeVoiceCatalog
from tests.support.aio import run
from tests.support.audio import FR_FR_VOICE
from tests.support.drafts import GENERATE_API, GENERATED_VOCABULARY, generate_body
from tests.support.fixtures.settings import SettingsFactory
from tests.support.hosts import app_client
from tests.support.lifespan import LIFESPAN_BOUND_S, start_lifespan
from tests.support.openrouter import OpenRouterReplay, answer

pytestmark = [pytest.mark.p1]

OLD_KEY = "sk-or-old"
NEW_KEY = "sk-or-new"
AZURE_KEY = "az-live-key"
AZURE_REGION = "westeurope"


class Built:
    """Every provider adapter `create_app` builds, in order, as recording fakes."""

    def __init__(self) -> None:
        self.llms: list[RecordingLlm] = []
        self.openrouter_speech: list[RecordingTts] = []
        self.azure: list[RecordingAzure] = []


class RecordingLlm(FakeLlm):
    def __init__(self, key: str, models: list[str], native_language: str) -> None:
        super().__init__()
        self.key, self.models, self.closed = key, list(models), False
        self.native_language = native_language

    async def aclose(self) -> None:
        self.closed = True


class RecordingTts(FakeTts):
    def __init__(self, key: str, model: str) -> None:
        super().__init__()
        self.key, self.model, self.closed = key, model, False

    async def aclose(self) -> None:
        self.closed = True


class RecordingAzure(FakeSpeech):
    def __init__(self, key: str, region: str) -> None:
        super().__init__()
        self.key, self.region, self.closed = key, region, False

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> Built:
    record = Built()

    def llm(key: str, models: list[str], *, native_language: str) -> RecordingLlm:
        record.llms.append(adapter := RecordingLlm(key, models, native_language))
        return adapter

    def speech(key: str, model: str) -> RecordingTts:
        record.openrouter_speech.append(adapter := RecordingTts(key, model))
        return adapter

    def azure(key: str, region: str) -> RecordingAzure:
        record.azure.append(adapter := RecordingAzure(key, region))
        return adapter

    monkeypatch.setattr(app_module, "OpenRouterLlm", llm)
    monkeypatch.setattr(app_module, "OpenRouterSpeech", speech)
    monkeypatch.setattr(app_module, "AzureSpeech", azure)
    return record


def _env_file(tmp_path: Path, values: dict[str, str]) -> Path:
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir(exist_ok=True)
    path.write_text(render_config(False, values), encoding="utf-8")
    path.chmod(0o600)
    return path


@pytest.fixture
def settings(settings_factory: SettingsFactory) -> Settings:
    return settings_factory(env={})


def _app(settings: Settings, env_file: Path, **injected: Any):
    return create_app(
        settings.model_copy(update={"openrouter_api_key": SecretStr(OLD_KEY)}),
        anki_store=FakeAnkiStore(),
        config_path=env_file,
        voice_catalog=FakeVoiceCatalog(),
        **injected,
    )


def _save(client: TestClient, values: dict[str, str]):
    return client.put("/api/config", json={"values": values})


@pytest.mark.p0
def test_a_new_openrouter_key_is_used_by_the_next_draft_without_a_restart(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)

    response = _save(client, {"OPENROUTER_API_KEY": NEW_KEY})
    draft = client.post(GENERATE_API, json=generate_body("vocabulary"))

    assert (response.status_code, response.json()) == (200, {"restartRequired": False})
    assert draft.status_code == 201
    assert [llm.key for llm in built.llms] == [OLD_KEY, NEW_KEY]
    assert (len(built.llms[0].requests), len(built.llms[1].requests)) == (0, 1)


@pytest.mark.p0
def test_a_new_native_language_is_asked_for_by_the_next_draft_without_a_restart(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)
    before = client.get("/api/capabilities").json()["nativeLanguage"]

    response = _save(client, {"NATIVE_LANGUAGE": "uk"})
    draft = client.post(GENERATE_API, json=generate_body("vocabulary"))

    assert before == {"code": "ru", "name": "Russian"}
    assert (response.status_code, response.json()) == (200, {"restartRequired": False})
    assert draft.status_code == 201
    assert [llm.native_language for llm in built.llms] == ["Russian", "Ukrainian"]
    assert (len(built.llms[0].requests), len(built.llms[1].requests)) == (0, 1)
    assert client.get("/api/capabilities").json()["nativeLanguage"] == {
        "code": "uk",
        "name": "Ukrainian",
    }
    assert "NATIVE_LANGUAGE=uk" in env_file.read_text("utf-8")


@pytest.mark.p0
def test_after_a_native_language_save_the_openrouter_request_asks_for_it(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real adapter, rebuilt by the save, sends a system prompt in the new language."""
    replay = OpenRouterReplay([answer(GENERATED_VOCABULARY)])
    monkeypatch.setattr(
        app_module, "OpenRouterLlm", functools.partial(OpenRouterLlm, transport=replay.transport)
    )
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)

    _save(client, {"NATIVE_LANGUAGE": "uk"})
    draft = client.post(GENERATE_API, json=generate_body("vocabulary"))

    assert draft.status_code == 201
    (sent,) = replay.sent
    system = next(m["content"] for m in sent.body["messages"] if m["role"] == "system")
    assert "a Ukrainian speaker" in system
    assert "Russian speaker" not in system


@pytest.mark.parametrize("code", ["en", "fr", "xx"])
def test_an_unknown_native_language_is_refused_and_nothing_applied(
    settings: Settings, tmp_path: Path, built: Built, code: str
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)
    before = env_file.read_text("utf-8")

    response = _save(client, {"NATIVE_LANGUAGE": code})

    assert response.status_code == 422
    assert "NATIVE_LANGUAGE" in response.json()["error"]["details"]["fields"]
    assert env_file.read_text("utf-8") == before
    assert len(built.llms) == 1
    assert client.get("/api/capabilities").json()["nativeLanguage"]["code"] == "ru"


@pytest.mark.p0
def test_french_speech_switched_to_azure_is_spoken_by_azure_without_a_restart(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)
    assert built.azure == []

    response = _save(
        client,
        {
            "AZURE_SPEECH_KEY": AZURE_KEY,
            "AZURE_SPEECH_REGION": AZURE_REGION,
            "TTS_FR_PROVIDER": "azure",
            "TTS_FR_VOICE": FR_FR_VOICE,
        },
    )
    voices = client.get("/api/audio/voices", params={"language": "fr"})
    audio = client.post(
        "/api/audio/preview", json={"language": "fr", "voice": FR_FR_VOICE, "target": "Bonjour"}
    )

    assert response.json() == {"restartRequired": False}
    assert voices.json()["default"] == FR_FR_VOICE
    assert audio.status_code == 200
    (azure,) = built.azure
    assert (azure.key, azure.region) == (AZURE_KEY, AZURE_REGION)
    assert azure.requests == [("fr-FR", FR_FR_VOICE, "Bonjour")]
    assert all(speech.requests == [] for speech in built.openrouter_speech)


def test_a_changed_anki_key_asks_for_a_restart_and_still_applies_the_provider_keys(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)

    response = _save(client, {"ANKI_PREFIX": "Other", "OPENROUTER_API_KEY": NEW_KEY})

    assert (response.status_code, response.json()) == (200, {"restartRequired": True})
    assert [llm.key for llm in built.llms] == [OLD_KEY, NEW_KEY]
    assert client.get("/api/setup/readiness").json()["prefix"] == settings.anki_prefix


def test_an_unchanged_anki_key_needs_no_restart(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"ANKI_PREFIX": "Same"})
    client = app_client(_app(settings, env_file), settings)

    assert _save(client, {"ANKI_PREFIX": "Same"}).json() == {"restartRequired": False}


def test_a_refused_save_rebuilds_nothing(settings: Settings, tmp_path: Path, built: Built) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)
    before = (len(built.llms), len(built.openrouter_speech), len(built.azure))

    response = _save(client, {"OPENROUTER_API_KEY": NEW_KEY, "TTS_EN_PROVIDER": "nope"})

    assert response.status_code == 422
    assert (len(built.llms), len(built.openrouter_speech), len(built.azure)) == before
    assert NEW_KEY not in env_file.read_text("utf-8")


def test_injected_doubles_survive_a_save(settings: Settings, tmp_path: Path, built: Built) -> None:
    env_file = _env_file(tmp_path, {})
    llm, speech = FakeLlm(), FakeSpeech()
    client = app_client(_app(settings, env_file, llm=llm, tts=speech, assessor=speech), settings)

    _save(
        client,
        {
            "OPENROUTER_API_KEY": NEW_KEY,
            "AZURE_SPEECH_KEY": AZURE_KEY,
            "AZURE_SPEECH_REGION": AZURE_REGION,
            "TTS_EN_PROVIDER": "azure",
        },
    )
    client.post(GENERATE_API, json=generate_body("vocabulary"))

    assert (built.llms, built.openrouter_speech, built.azure) == ([], [], [])
    assert len(llm.requests) == 1
    assert client.get("/api/capabilities").json()["pronunciation"] is True


def _readiness_azure(client: TestClient) -> dict[str, Any]:
    checks = client.get("/api/setup/readiness").json()["checks"]
    return next(check for check in checks if check["id"] == "azure")


def test_capabilities_and_readiness_follow_azure_added_then_removed(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    client = app_client(_app(settings, env_file), settings)
    assert client.get("/api/capabilities").json()["pronunciation"] is False
    assert client.get("/api/pronunciation/en/queue").status_code == 409

    _save(client, {"AZURE_SPEECH_KEY": AZURE_KEY, "AZURE_SPEECH_REGION": AZURE_REGION})
    added = client.get("/api/capabilities").json()["pronunciation"]
    added_tile = _readiness_azure(client)
    queue = client.get("/api/pronunciation/en/queue")

    _save(client, {"AZURE_SPEECH_REGION": ""})
    removed = client.get("/api/capabilities").json()["pronunciation"]
    removed_tile = _readiness_azure(client)

    assert added is True
    assert (added_tile["ok"], added_tile["configured"]) == (True, True)
    assert queue.status_code == 200
    assert removed is False
    assert (removed_tile["ok"], removed_tile["configured"]) == (True, False)
    assert client.get("/api/pronunciation/en/queue").status_code == 409


def test_replaced_adapters_close_at_shutdown_not_before(
    settings: Settings, tmp_path: Path, built: Built
) -> None:
    env_file = _env_file(tmp_path, {"OPENROUTER_API_KEY": OLD_KEY})
    app = _app(settings, env_file)

    async def scenario() -> tuple[bool, bool, list[bool]]:
        stack = await start_lifespan(app)
        client = app_client(app, settings)
        await asyncio.to_thread(_save, client, {"OPENROUTER_API_KEY": NEW_KEY})
        old_closed_after_save = built.llms[0].closed
        new_closed_after_save = built.llms[1].closed
        await asyncio.wait_for(stack.aclose(), LIFESPAN_BOUND_S)
        everything = [*built.llms, *built.openrouter_speech, *built.azure]
        return old_closed_after_save, new_closed_after_save, [a.closed for a in everything]

    old_after_save, new_after_save, closed = run(scenario())

    assert (old_after_save, new_after_save) == (False, False)
    assert len(closed) == 4  # two text and two speech adapters, old and new
    assert all(closed)
