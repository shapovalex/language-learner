"""Default model lists (2026-12-05): the Setup screen's Configuration section.

Each test runs its own live server over a fresh `.env` (the template with an OpenRouter key),
the shell's app variables cleared, so no field is locked by the environment and the developer's
real config is never touched. The browser saves; the test reads the file.
"""

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, expect

from language_lab.settings import render_config
from tests.support.captures_screen import main
from tests.support.fixtures.settings import SettingsFactory
from tests.support.live_server import LiveServer, bind_free_port, run_live_server

SECRET = "sk-or-v1-e2e-config-secret"
RESTART = "Saved. Restart LanguageLab to apply."


@pytest.fixture
def server(settings_factory: SettingsFactory, tmp_path: Path) -> Iterator[LiveServer]:
    sock: socket.socket = bind_free_port()
    host, port = sock.getsockname()
    settings = settings_factory(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir()
    path.write_text(render_config(False, {"OPENROUTER_API_KEY": SECRET}), encoding="utf-8")
    with run_live_server(settings, sock, config_path=path) as live:
        yield live


def config_card(page: Page) -> Locator:
    return main(page).get_by_role("region", name="Configuration")


def file_text(server: LiveServer) -> str:
    return server.config_path.read_text(encoding="utf-8")


@pytest.mark.p0
def test_pick_a_suggested_text_model_and_save(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    model = card.get_by_label("Text model", exact=True)

    expect(model).to_have_value("anthropic/claude-opus-5.5")
    model.select_option(label="claude-haiku-5.5 (speed)")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text(RESTART)
    assert "OPENROUTER_MODELS=anthropic/claude-haiku-5.5\n" in file_text(server)
    assert f"OPENROUTER_API_KEY={SECRET}\n" in file_text(server)  # blank secret kept


@pytest.mark.p1
def test_secret_is_never_shown(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    key = config_card(page).get_by_label("API key", exact=True)

    expect(key).to_have_value("")
    expect(config_card(page)).to_contain_text("Set. Leave blank to keep it.")
    assert SECRET not in page.content()


@pytest.mark.p1
def test_custom_model_and_its_error(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    custom = card.get_by_label("Text model, custom ID")

    expect(custom).to_be_hidden()
    card.get_by_label("Text model", exact=True).select_option(label="Custom…")
    custom.fill("x-ai/grok-5 #oops")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("alert")).to_contain_text("no whitespace")
    assert "OPENROUTER_MODELS=anthropic/claude-opus-5.5\n" in file_text(server)

    custom.fill("x-ai/grok-5")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text(RESTART)
    expect(card.get_by_role("alert")).to_have_count(0)
    assert "OPENROUTER_MODELS=x-ai/grok-5\n" in file_text(server)


@pytest.mark.p1
def test_speech_model_change_prefills_the_voices(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)

    card.get_by_label("Speech model", exact=True).select_option("mistralai/voxtral-mini-tts-3-0")

    expect(card.get_by_label("English voice", exact=True)).to_have_value("en_paul_neutral")
    expect(card.get_by_label("French voice", exact=True)).to_have_value("fr_marie_neutral")
    card.get_by_role("button", name="Save configuration").click()
    expect(card.get_by_role("status")).to_have_text(RESTART)
    text = file_text(server)
    assert "OPENROUTER_TTS_MODEL=mistralai/voxtral-mini-tts-3-0\n" in text
    assert "TTS_EN_VOICE=en_paul_neutral\n" in text
    assert "TTS_FR_VOICE=fr_marie_neutral\n" in text


@pytest.mark.p1
def test_speech_model_change_keeps_an_azure_languages_voice(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    french = card.get_by_label("French voice", exact=True)

    card.get_by_label("French speech from", exact=True).select_option("azure")
    french.fill("fr-CA-SylvieNeural")
    card.get_by_label("Speech model", exact=True).select_option("mistralai/voxtral-mini-tts-3-0")

    expect(card.get_by_label("English voice", exact=True)).to_have_value("en_paul_neutral")
    expect(french).to_have_value("fr-CA-SylvieNeural")


@pytest.mark.p1
def test_invalid_port_shows_its_message_and_writes_nothing(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    before = file_text(server)

    card.get_by_label("Port", exact=True).fill("abc")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("alert")).to_contain_text("valid integer")
    expect(card.get_by_role("status")).to_have_count(0)
    assert file_text(server) == before
