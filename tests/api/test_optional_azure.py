"""Optional Azure (2026-12-05): speech per language through OpenRouter or Azure, and
Pronunciation only with Azure.

- `GET /api/capabilities` → `{"pronunciation": bool, "nativeLanguage": {code, name}}`:
  pronunciation true with Azure's key and region (or an injected assessor), false otherwise.
  `/api/health` still carries the version only.
- Without Azure every `/api/pronunciation/*` route is 409 `pronunciation_unavailable`.
- `GET /api/audio/voices` carries `default`, the language's configured voice.
- A language whose provider has no key fails its voices and preview with `tts_failed`, before
  any request leaves the app (the adapters refuse unconfigured).

`ProviderReplay` swaps in the real Azure and OpenRouter adapters built by `create_app`, each over
an httpx MockTransport, so the default wiring is exercised without leaving the machine.
"""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from language_lab import app as app_module
from language_lab.adapters.azure import AzureSpeech
from language_lab.adapters.openrouter.speech import OpenRouterSpeech
from language_lab.app import create_app
from language_lab.domain.errors import MESSAGES, ErrorCode
from tests.fakes.anki_store import FakeAnkiStore
from tests.fakes.llm import FakeLlm
from tests.fakes.speech import FakeAssessor, FakeTts
from tests.support.audio import EN_VOICE, FR_VOICE, MP3
from tests.support.azure import catalog
from tests.support.fixtures.settings import SettingsFactory
from tests.support.hosts import app_client

AZURE = {"azure_speech_key": "az-test-key", "azure_speech_region": "eastus"}
# The recorded speech models list has MAI-Voice-2.1 (locale-tagged voices), not eleven-v4
MAI = "microsoft/mai-voice-2.1"
PRONUNCIATION_ROUTES = [
    ("GET", "/api/pronunciation/en/queue"),
    ("POST", "/api/pronunciation/fr/session/start"),
    ("POST", "/api/pronunciation/en/session/end"),
    ("POST", "/api/pronunciation/en/rating"),
    ("POST", "/api/pronunciation/fr/attempt"),
]


OPENROUTER_MODELS = (
    Path(__file__).resolve().parents[1] / "fixtures" / "openrouter-speech" / "models.json"
).read_bytes()
OPENROUTER_HOST = "openrouter.ai"


class ProviderReplay:
    """Answers both providers' voice lists and synthesis from fixtures; records each host."""

    def __init__(self) -> None:
        self.hosts: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        path = request.url.path
        if request.url.host == OPENROUTER_HOST:
            if path.endswith("/audio/speech/models"):
                return httpx.Response(200, content=OPENROUTER_MODELS)
            return httpx.Response(200, content=MP3)
        if path.endswith("/voices/list"):
            return httpx.Response(200, content=json.dumps(catalog()).encode())
        return httpx.Response(200, content=MP3)


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> ProviderReplay:
    replay = ProviderReplay()
    transport = httpx.MockTransport(replay.handle)
    monkeypatch.setattr(
        app_module,
        "AzureSpeech",
        lambda key, region: AzureSpeech(key, region, transport=transport),
    )
    monkeypatch.setattr(
        app_module,
        "OpenRouterSpeech",
        lambda key, model: OpenRouterSpeech(key, model, transport=transport),
    )
    return replay


def _client(settings_factory: SettingsFactory, **kwargs: Any) -> Any:
    overrides = {k: v for k, v in kwargs.items() if k not in ("tts", "assessor")}
    settings = settings_factory(**({"openrouter_api_key": "sk-or-test"} | overrides))
    app = create_app(
        settings,
        anki_store=FakeAnkiStore(),
        llm=FakeLlm(),
        tts=kwargs.get("tts"),
        assessor=kwargs.get("assessor"),
    )
    return app_client(app, settings, raise_server_exceptions=False)


@pytest.mark.p0
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, False),
        ({"azure_speech_key": "az-test-key"}, False),
        ({"azure_speech_region": "eastus"}, False),
        (AZURE, True),
        ({"azure_speech_key": "az-test-key", "azure_speech_region": "WestEurope"}, False),
    ],
    ids=["no-azure", "key-only", "region-only", "azure", "malformed-region"],
)
def test_capabilities_say_whether_pronunciation_is_available(
    settings_factory: SettingsFactory, overrides: dict, expected: bool
) -> None:
    client = _client(settings_factory, tts=FakeTts(), **overrides)

    response = client.get("/api/capabilities")

    assert response.status_code == 200
    assert response.json() == {
        "pronunciation": expected,
        "nativeLanguage": {"code": "ru", "name": "Russian"},
    }
    assert set(client.get("/api/health").json()) == {"version"}


@pytest.mark.p1
def test_an_injected_assessor_makes_pronunciation_available(
    settings_factory: SettingsFactory,
) -> None:
    client = _client(settings_factory, tts=FakeTts(), assessor=FakeAssessor())

    assert client.get("/api/capabilities").json()["pronunciation"] is True


@pytest.mark.p0
@pytest.mark.parametrize(("method", "path"), PRONUNCIATION_ROUTES)
def test_without_azure_every_pronunciation_route_is_409_unavailable(
    settings_factory: SettingsFactory, method: str, path: str
) -> None:
    client = _client(settings_factory, tts=FakeTts())

    response = client.request(method, path, json={"cardId": 1, "reps": 0, "rating": "good"})

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "pronunciation_unavailable"
    assert error["message"] == MESSAGES[ErrorCode.PRONUNCIATION_UNAVAILABLE]


@pytest.mark.p1
def test_with_azure_the_queue_answers_as_before(settings_factory: SettingsFactory) -> None:
    client = _client(settings_factory, tts=FakeTts(), **AZURE)

    response = client.get("/api/pronunciation/en/queue")

    assert response.status_code == 200
    assert set(response.json()) == {"due", "new", "cards"}


@pytest.mark.p0
def test_voices_carry_the_configured_default_voice(settings_factory: SettingsFactory) -> None:
    client = _client(settings_factory, tts=FakeTts(), tts_en_voice=EN_VOICE, tts_fr_voice=FR_VOICE)

    english = client.get("/api/audio/voices", params={"language": "en"}).json()
    french = client.get("/api/audio/voices", params={"language": "fr"}).json()

    assert (english["default"], french["default"]) == (EN_VOICE, FR_VOICE)


@pytest.mark.p0
def test_azure_speech_for_french_without_azure_keys_fails_french_only(
    settings_factory: SettingsFactory, replay: ProviderReplay
) -> None:
    """French set to `azure` with no Azure key: French voices and preview are `tts_failed`
    even though the OpenRouter key is set, since French never goes to OpenRouter. The
    unconfigured Azure adapter refuses before sending anything; English still answers.
    """
    client = _client(settings_factory, tts_fr_provider="azure", openrouter_tts_model=MAI)

    voices = client.get("/api/audio/voices", params={"language": "fr"})
    preview = client.post(
        "/api/audio/preview", json={"language": "fr", "voice": FR_VOICE, "target": "bonjour"}
    )
    english = client.get("/api/audio/voices", params={"language": "en"})

    assert (voices.status_code, voices.json()["error"]["code"]) == (502, "tts_failed")
    assert (preview.status_code, preview.json()["error"]["code"]) == (502, "tts_failed")
    assert english.status_code == 200
    assert "en-US-Harper:MAI-Voice-2.1" in [v["name"] for v in english.json()["voices"]]
    assert replay.hosts == [OPENROUTER_HOST]  # Azure sent nothing


@pytest.mark.p0
def test_azure_for_french_and_openrouter_for_english_through_the_default_wiring(
    settings_factory: SettingsFactory, replay: ProviderReplay
) -> None:
    """Plan I/O row "Azure provider for one language": French voices (fr-CA included) and audio
    come from Azure, English ones from OpenRouter's MAI voices.
    """
    client = _client(settings_factory, tts_fr_provider="azure", openrouter_tts_model=MAI, **AZURE)

    french = client.get("/api/audio/voices", params={"language": "fr"}).json()["voices"]
    french_hosts, replay.hosts[:] = list(replay.hosts), []
    english = client.get("/api/audio/voices", params={"language": "en"}).json()["voices"]
    english_hosts, replay.hosts[:] = list(replay.hosts), []
    preview = client.post(
        "/api/audio/preview", json={"language": "fr", "voice": FR_VOICE, "target": "bonjour"}
    )

    assert [(v["name"], v["locale"]) for v in french] == [
        (FR_VOICE, "fr-CA"),
        ("fr-FR-DeniseNeural", "fr-FR"),
    ]
    assert french_hosts == ["eastus.tts.speech.microsoft.com"]
    assert {v["locale"] for v in english} == {"en-US"}
    assert "en-US-Harper:MAI-Voice-2.1" in [v["name"] for v in english]
    assert english_hosts == [OPENROUTER_HOST]
    assert (preview.status_code, preview.content) == (200, MP3)
    assert set(replay.hosts) == {"eastus.tts.speech.microsoft.com"}


@pytest.mark.p0
def test_no_openrouter_key_fails_voices_and_preview(settings_factory: SettingsFactory) -> None:
    client = _client(settings_factory, openrouter_api_key="")

    voices = client.get("/api/audio/voices", params={"language": "en"})
    preview = client.post(
        "/api/audio/preview", json={"language": "en", "voice": EN_VOICE, "target": "hello"}
    )

    assert (voices.status_code, voices.json()["error"]["code"]) == (502, "tts_failed")
    assert (preview.status_code, preview.json()["error"]["code"]) == (502, "tts_failed")
