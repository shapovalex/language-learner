"""Default model lists (2026-12-05): the Setup screen's Configuration API.

- `GET /api/config` → `{fields: [{key, secret, env, value? | set?}], suggestions: {text,
  speech, nativeLanguages, cardFronts}, path}`: no secret value, ever.
- `PUT /api/config` `{values}` → `{restartRequired}`: true only when a server or Anki key
  (`RESTART_KEYS`) changed, the provider keys applying at once; or 422 `validation_failed` with
  `details.fields` naming each refused key, the file unchanged.
- The PUT goes through the AD-16 Origin allow-list.
- `GET /api/config/voices?provider=&language=&model=` → `{voices: [{name, locale,
  displayName}]}` from the VoiceCatalog; 422 for a bad provider or language, or openrouter
  without a model; a catalog failure is the error envelope. No key in any response or log line.
"""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from language_lab import app as app_module
from language_lab.app import create_app
from language_lab.domain.audio import Voice
from language_lab.domain.catalog import NATIVE_LANGUAGES
from language_lab.domain.errors import MESSAGES, AppError, ErrorCode
from language_lab.features.config import voices as voices_module
from language_lab.features.config.voices import SavedConfigVoiceCatalog, VoiceCatalog
from language_lab.model_catalog import SPEECH_MODELS, TEXT_MODELS
from language_lab.settings import Settings, load_settings, render_config
from tests.fakes.anki_store import FakeAnkiStore
from tests.fakes.llm import FakeLlm
from tests.fakes.speech import FakeSpeech, FakeVoiceCatalog
from tests.support.fixtures.settings import SettingsFactory
from tests.support.hosts import FOREIGN_HOST, app_client

pytestmark = [pytest.mark.p1]

OPENROUTER_SECRET = "sk-or-v1-do-not-leak"
AZURE_SECRET = "azure-do-not-leak"


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir()
    text = render_config(
        False, {"OPENROUTER_API_KEY": OPENROUTER_SECRET, "AZURE_SPEECH_KEY": AZURE_SECRET}
    )
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


@pytest.fixture
def settings(settings_factory: SettingsFactory) -> Settings:
    return settings_factory()


def _client(
    settings: Settings,
    env_file: Path,
    *,
    same_origin: bool = True,
    voice_catalog: VoiceCatalog | None = None,
) -> TestClient:
    app = create_app(
        settings,
        anki_store=FakeAnkiStore(),
        llm=FakeLlm(),
        tts=FakeSpeech(),
        assessor=FakeSpeech(),
        config_path=env_file,
        voice_catalog=voice_catalog if voice_catalog is not None else FakeVoiceCatalog(),
    )
    return app_client(app, settings, same_origin=same_origin)


@pytest.fixture
def client(settings: Settings, env_file: Path) -> TestClient:
    return _client(settings, env_file)


def _fields(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/config")
    assert response.status_code == 200
    return {field["key"]: field for field in response.json()["fields"]}


def _refused(client: TestClient, values: dict[str, str]) -> dict[str, str]:
    response = client.put("/api/config", json={"values": values})
    assert response.status_code == 422
    error = response.json()["error"]
    assert (error["code"], error["message"]) == (
        ErrorCode.VALIDATION_FAILED.value,
        MESSAGES[ErrorCode.VALIDATION_FAILED],
    )
    return error["details"]["fields"]


def test_get_lists_fields_suggestions_and_path(client: TestClient, env_file: Path) -> None:
    body = client.get("/api/config").json()

    assert body["path"] == str(env_file)
    assert [s["id"] for s in body["suggestions"]["text"]] == [m.id for m in TEXT_MODELS]
    assert [s["id"] for s in body["suggestions"]["speech"]] == [m.id for m in SPEECH_MODELS]
    haiku = next(s for s in body["suggestions"]["text"] if s["id"].endswith("haiku-5.5"))
    assert haiku["label"] == "claude-haiku-5.5 (speed)"
    voxtral = next(s for s in body["suggestions"]["speech"] if "voxtral" in s["id"])
    assert (voxtral["enVoice"], voxtral["frVoice"]) == ("en_paul_neutral", "fr_marie_neutral")


def test_get_suggests_the_native_languages_in_order(client: TestClient) -> None:
    body = client.get("/api/config").json()

    native = body["suggestions"]["nativeLanguages"]
    assert [s["id"] for s in native] == list(NATIVE_LANGUAGES)
    assert native[1] == {"id": "uk", "label": "Ukrainian"}
    assert _fields(client)["NATIVE_LANGUAGE"] == {
        "key": "NATIVE_LANGUAGE",
        "secret": False,
        "env": False,
        "value": "ru",
    }


@pytest.mark.p0
def test_a_native_language_round_trips_through_the_file(client: TestClient, env_file: Path) -> None:
    response = client.put("/api/config", json={"values": {"NATIVE_LANGUAGE": "uk"}})

    assert (response.status_code, response.json()) == (200, {"restartRequired": False})
    assert "NATIVE_LANGUAGE=uk\n" in env_file.read_text("utf-8")
    assert _fields(client)["NATIVE_LANGUAGE"]["value"] == "uk"
    assert load_settings(env_file).native_language == "uk"


@pytest.mark.p0
@pytest.mark.parametrize("code", ["en", "fr", "xx"])
def test_an_unlisted_native_language_is_refused_and_nothing_written(
    client: TestClient, env_file: Path, code: str
) -> None:
    before = env_file.read_text("utf-8")

    fields = _refused(client, {"NATIVE_LANGUAGE": code})

    # The reason lists the codes, never the value given (R-06)
    assert fields == {"NATIVE_LANGUAGE": f"must be one of {', '.join(NATIVE_LANGUAGES)}"}
    assert env_file.read_text("utf-8") == before


def test_get_suggests_the_card_fronts_translation_first(client: TestClient) -> None:
    body = client.get("/api/config").json()

    assert body["suggestions"]["cardFronts"] == [
        {"id": "translation", "label": "Translation in your language"},
        {"id": "explanation", "label": "Explanation in the card's language"},
    ]
    fields = _fields(client)
    for key in ("CARD_FRONT_EN", "CARD_FRONT_FR"):
        assert fields[key] == {"key": key, "secret": False, "env": False, "value": "translation"}


@pytest.mark.p0
def test_a_card_front_round_trips_through_the_file_without_a_restart(
    client: TestClient, env_file: Path
) -> None:
    response = client.put("/api/config", json={"values": {"CARD_FRONT_EN": "explanation"}})

    assert (response.status_code, response.json()) == (200, {"restartRequired": False})
    assert "CARD_FRONT_EN=explanation\n" in env_file.read_text("utf-8")
    assert _fields(client)["CARD_FRONT_EN"]["value"] == "explanation"
    assert _fields(client)["CARD_FRONT_FR"]["value"] == "translation"
    assert load_settings(env_file).card_front_en == "explanation"


@pytest.mark.p0
def test_an_unknown_card_front_is_refused_and_nothing_written(
    client: TestClient, env_file: Path
) -> None:
    before = env_file.read_text("utf-8")

    fields = _refused(client, {"CARD_FRONT_FR": "foo"})

    assert fields == {"CARD_FRONT_FR": "Input should be 'translation' or 'explanation'"}
    assert env_file.read_text("utf-8") == before


@pytest.mark.p0
def test_get_never_carries_a_secret(client: TestClient) -> None:
    response = client.get("/api/config")

    assert OPENROUTER_SECRET not in response.text
    assert AZURE_SECRET not in response.text
    fields = {field["key"]: field for field in response.json()["fields"]}
    assert fields["OPENROUTER_API_KEY"] == {
        "key": "OPENROUTER_API_KEY",
        "secret": True,
        "env": False,
        "set": True,
    }
    assert "value" not in fields["AZURE_SPEECH_KEY"]


@pytest.mark.p0
def test_pick_suggestion_writes_one_model_and_applies_it_live(
    client: TestClient, env_file: Path
) -> None:
    response = client.put(
        "/api/config", json={"values": {"OPENROUTER_MODELS": "anthropic/claude-haiku-5.5"}}
    )

    assert (response.status_code, response.json()) == (200, {"restartRequired": False})
    assert "OPENROUTER_MODELS=anthropic/claude-haiku-5.5\n" in env_file.read_text("utf-8")
    assert load_settings(env_file).openrouter_models == ["anthropic/claude-haiku-5.5"]


def test_after_a_restart_drafts_use_the_saved_model(
    client: TestClient, env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app built from the saved file (a restart) hands OpenRouter the picked model only."""
    client.put("/api/config", json={"values": {"OPENROUTER_MODELS": "anthropic/claude-haiku-5.5"}})
    built: list[list[str]] = []

    class RecordingLlm:
        def __init__(self, key: str, models: list[str], *, native_language: str) -> None:
            built.append(models)

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(app_module, "OpenRouterLlm", RecordingLlm)
    create_app(load_settings(env_file), anki_store=FakeAnkiStore(), tts=FakeSpeech())

    assert built == [["anthropic/claude-haiku-5.5"]]


def test_custom_model_is_written_as_given(client: TestClient, env_file: Path) -> None:
    response = client.put("/api/config", json={"values": {"OPENROUTER_MODELS": "x-ai/grok-5"}})

    assert response.status_code == 200
    assert "OPENROUTER_MODELS=x-ai/grok-5\n" in env_file.read_text("utf-8")


def test_existing_multi_model_list_shows_as_is_and_survives_an_untouched_save(
    client: TestClient, env_file: Path
) -> None:
    text = env_file.read_text("utf-8").replace(
        "OPENROUTER_MODELS=anthropic/claude-opus-5.5", "OPENROUTER_MODELS=a/x,b/y"
    )
    env_file.write_text(text, "utf-8")

    assert _fields(client)["OPENROUTER_MODELS"]["value"] == "a/x,b/y"
    response = client.put("/api/config", json={"values": {"AZURE_SPEECH_REGION": "westeurope"}})

    assert response.status_code == 200
    assert "OPENROUTER_MODELS=a/x,b/y\n" in env_file.read_text("utf-8")


def test_blank_secret_keeps_the_current_one(client: TestClient, env_file: Path) -> None:
    response = client.put("/api/config", json={"values": {"OPENROUTER_API_KEY": ""}})

    assert response.status_code == 200
    assert f"OPENROUTER_API_KEY={OPENROUTER_SECRET}\n" in env_file.read_text("utf-8")


@pytest.mark.parametrize(
    ("values", "key"),
    [
        ({"LANGUAGE_LAB_PORT": "abc"}, "LANGUAGE_LAB_PORT"),
        ({"TTS_FR_PROVIDER": "google"}, "TTS_FR_PROVIDER"),
    ],
)
def test_invalid_value_is_422_naming_the_key(
    client: TestClient, env_file: Path, values: dict[str, str], key: str
) -> None:
    before = env_file.read_bytes()

    assert list(_refused(client, values)) == [key]
    assert env_file.read_bytes() == before


def test_release_prefix_in_dev_mode_is_422(
    settings_factory: SettingsFactory, env_file: Path
) -> None:
    settings = settings_factory(env={"LANGUAGE_LAB_DEV": "1"}, anki_prefix="LanguageLabDev")
    client = _client(settings, env_file)
    before = env_file.read_bytes()

    assert list(_refused(client, {"ANKI_PREFIX": "LanguageLab"})) == ["ANKI_PREFIX"]
    assert env_file.read_bytes() == before


@pytest.mark.parametrize("value", ["a/x #note", "a/x b/y"])
def test_unsafe_value_is_422_naming_the_key(client: TestClient, env_file: Path, value: str) -> None:
    before = env_file.read_bytes()

    fields = _refused(client, {"OPENROUTER_MODELS": value})

    assert list(fields) == ["OPENROUTER_MODELS"]
    assert value not in fields["OPENROUTER_MODELS"]
    assert env_file.read_bytes() == before


def test_dev_flag_is_not_editable(client: TestClient, env_file: Path) -> None:
    before = env_file.read_bytes()

    assert list(_refused(client, {"LANGUAGE_LAB_DEV": "1"})) == ["LANGUAGE_LAB_DEV"]
    assert env_file.read_bytes() == before


def test_key_set_by_environment_is_read_only(
    settings_factory: SettingsFactory, env_file: Path
) -> None:
    settings = settings_factory(env={"ANKI_PREFIX": "FromEnv"})
    client = _client(settings, env_file)
    before = env_file.read_bytes()

    field = _fields(client)["ANKI_PREFIX"]
    fields = _refused(client, {"ANKI_PREFIX": "FromScreen"})

    assert (field["env"], field["value"]) == (True, "FromEnv")
    assert fields == {"ANKI_PREFIX": "set by environment; change it there"}
    assert env_file.read_bytes() == before


def test_speech_model_change_is_written_with_its_voices(client: TestClient, env_file: Path) -> None:
    """The screen selects the model's voices from its list; the server writes what it is sent."""
    model = next(m for m in SPEECH_MODELS if m.id == "elevenlabs/eleven-v4-turbo")
    values = {
        "OPENROUTER_TTS_MODEL": model.id,
        "TTS_EN_VOICE": model.en_voice,
        "TTS_FR_VOICE": model.fr_voice,
    }

    response = client.put("/api/config", json={"values": values})

    assert response.status_code == 200
    settings = load_settings(env_file)
    assert (settings.openrouter_tts_model, settings.tts_en_voice, settings.tts_fr_voice) == (
        model.id,
        model.en_voice,
        model.fr_voice,
    )


@pytest.mark.p0
@pytest.mark.parametrize("origin", [None, f"http://{FOREIGN_HOST}"])
def test_put_from_a_foreign_or_missing_origin_is_refused(
    settings: Settings, env_file: Path, origin: str | None
) -> None:
    client = _client(settings, env_file, same_origin=False)
    before = env_file.read_bytes()
    headers = {"origin": origin} if origin else {}

    response = client.put("/api/config", json={"values": {"ANKI_PREFIX": "Evil"}}, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == ErrorCode.FORBIDDEN_ORIGIN.value
    assert env_file.read_bytes() == before


# GET /api/config/voices


@pytest.fixture
def catalog() -> FakeVoiceCatalog:
    return FakeVoiceCatalog()


@pytest.fixture
def voices_client(settings: Settings, env_file: Path, catalog: FakeVoiceCatalog) -> TestClient:
    return _client(settings, env_file, voice_catalog=catalog)


def test_voices_for_an_openrouter_model(
    voices_client: TestClient, catalog: FakeVoiceCatalog
) -> None:
    response = voices_client.get(
        "/api/config/voices",
        params={
            "provider": "openrouter",
            "language": "en",
            "model": "mistralai/voxtral-mini-tts-3-0",
        },
    )

    assert response.status_code == 200
    names = [voice["name"] for voice in response.json()["voices"]]
    assert "en_paul_neutral" in names
    assert response.json()["voices"][0] == {
        "name": "en_jane_calm",
        "locale": "en-US",
        "displayName": "en_jane_calm",
    }
    assert catalog.calls == [("openrouter", "mistralai/voxtral-mini-tts-3-0", ("en-US",))]


def test_voices_for_azure_list_its_french_locales_in_order(
    voices_client: TestClient, catalog: FakeVoiceCatalog
) -> None:
    response = voices_client.get(
        "/api/config/voices", params={"provider": "azure", "language": "fr"}
    )

    assert response.status_code == 200
    assert [(v["name"], v["locale"]) for v in response.json()["voices"]] == [
        ("fr-CA-SylvieNeural", "fr-CA"),
        ("fr-CA-JeanNeural", "fr-CA"),
        ("fr-FR-DeniseNeural", "fr-FR"),
    ]
    assert catalog.calls == [("azure", "", ("fr-CA", "fr-FR"))]


@pytest.mark.parametrize(
    "params",
    [
        {"provider": "openrouter", "language": "en"},
        {"provider": "openrouter", "language": "en", "model": "  "},
        {"provider": "google", "language": "en", "model": "m"},
        {"provider": "azure", "language": "de"},
        {"language": "en", "model": "m"},
    ],
)
def test_voices_bad_request_is_422(
    voices_client: TestClient, catalog: FakeVoiceCatalog, params: dict[str, str]
) -> None:
    response = voices_client.get("/api/config/voices", params=params)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_FAILED.value
    assert catalog.calls == []


@pytest.mark.parametrize("model", ["a\nb", "a/b\r\nforged", "a b"])
def test_voices_unsafe_model_is_422_and_never_reaches_the_catalog(
    voices_client: TestClient, catalog: FakeVoiceCatalog, model: str
) -> None:
    response = voices_client.get(
        "/api/config/voices", params={"provider": "openrouter", "language": "en", "model": model}
    )

    assert response.status_code == 422
    assert list(response.json()["error"]["details"]["fields"]) == ["model"]
    assert catalog.calls == []


def test_voices_catalog_failure_is_the_error_envelope(
    voices_client: TestClient, catalog: FakeVoiceCatalog
) -> None:
    catalog.error = ErrorCode.TTS_FAILED
    catalog.details = {"reason": "not_configured", "keys": ["OPENROUTER_API_KEY"]}

    response = voices_client.get(
        "/api/config/voices", params={"provider": "openrouter", "language": "fr", "model": "a/b"}
    )

    assert response.status_code == 502
    error = response.json()["error"]
    assert (error["code"], error["message"]) == (
        ErrorCode.TTS_FAILED.value,
        MESSAGES[ErrorCode.TTS_FAILED],
    )
    assert error["details"] == {"reason": "not_configured", "keys": ["OPENROUTER_API_KEY"]}


def test_voices_unknown_model_fails(voices_client: TestClient) -> None:
    response = voices_client.get(
        "/api/config/voices", params={"provider": "openrouter", "language": "en", "model": "x/y"}
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == ErrorCode.TTS_FAILED.value


# The real catalog, against the saved file: no provider is reached in these


@pytest.mark.p0
def test_saved_catalog_reads_the_saved_key_and_never_leaks_it(
    env_file: Path,
    settings_factory: SettingsFactory,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings_factory()  # the shell's app variables cleared
    seen: list[tuple[str, str]] = []

    class RecordingOpenRouter:
        def __init__(self, key: str, model: str) -> None:
            seen.append((key, model))

        async def voices(self, locales: tuple[str, ...]) -> list:
            raise AppError(ErrorCode.TTS_FAILED)

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(voices_module, "OpenRouterSpeech", RecordingOpenRouter)
    caplog.set_level(logging.DEBUG)
    client = _client(settings_factory(), env_file, voice_catalog=SavedConfigVoiceCatalog(env_file))

    response = client.get(
        "/api/config/voices", params={"provider": "openrouter", "language": "en", "model": "a/b"}
    )

    assert seen == [(OPENROUTER_SECRET, "a/b")]
    assert response.status_code == 502
    assert OPENROUTER_SECRET not in response.text
    assert OPENROUTER_SECRET not in caplog.text
    assert AZURE_SECRET not in response.text + caplog.text


@pytest.mark.parametrize(
    ("values", "provider", "keys"),
    [
        ({"OPENROUTER_API_KEY": ""}, "openrouter", ["OPENROUTER_API_KEY"]),
        (
            {"AZURE_SPEECH_KEY": AZURE_SECRET, "AZURE_SPEECH_REGION": ""},
            "azure",
            ["AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION"],
        ),
    ],
)
def test_saved_catalog_names_what_to_set_when_not_configured(
    tmp_path: Path,
    settings_factory: SettingsFactory,
    values: dict[str, str],
    provider: str,
    keys: list[str],
) -> None:
    path = tmp_path / "unset.env"
    path.write_text(render_config(False, values), encoding="utf-8")
    client = _client(settings_factory(), path, voice_catalog=SavedConfigVoiceCatalog(path))

    response = client.get(
        "/api/config/voices", params={"provider": provider, "language": "fr", "model": "a/b"}
    )

    assert response.status_code == 502
    assert response.json()["error"]["details"] == {"reason": "not_configured", "keys": keys}
    assert AZURE_SECRET not in response.text


def test_saved_catalog_lists_azure_with_the_saved_key(
    env_file: Path, settings_factory: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = env_file.read_text("utf-8").replace(
        "AZURE_SPEECH_REGION=", "AZURE_SPEECH_REGION=westeurope"
    )
    env_file.write_text(text, "utf-8")
    seen: list[tuple[str, str, tuple[str, ...]]] = []

    class RecordingAzure:
        def __init__(self, key: str, region: str) -> None:
            self.args = (key, region)

        async def voices(self, locales: tuple[str, ...]) -> list:
            seen.append((*self.args, locales))
            return [Voice("fr-CA-SylvieNeural", "fr-CA", "Sylvie")]

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(voices_module, "AzureSpeech", RecordingAzure)
    client = _client(settings_factory(), env_file, voice_catalog=SavedConfigVoiceCatalog(env_file))

    response = client.get("/api/config/voices", params={"provider": "azure", "language": "fr"})

    assert response.json() == {
        "voices": [{"name": "fr-CA-SylvieNeural", "locale": "fr-CA", "displayName": "Sylvie"}]
    }
    assert seen == [(AZURE_SECRET, "westeurope", ("fr-CA", "fr-FR"))]
    assert AZURE_SECRET not in response.text


def test_a_pending_restart_is_reported_by_every_later_save(client: TestClient) -> None:
    """The running app keeps its startup Prefix: a later provider-only save still says so."""
    first = client.put("/api/config", json={"values": {"ANKI_PREFIX": "Other"}})
    later = client.put(
        "/api/config", json={"values": {"OPENROUTER_MODELS": "anthropic/claude-haiku-5.5"}}
    )

    assert first.json() == {"restartRequired": True}
    assert later.json() == {"restartRequired": True}
