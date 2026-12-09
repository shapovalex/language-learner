"""Default model lists (2026-12-05): the Setup screen's Configuration section.

Each test runs its own live server over a fresh `.env` (the template with an OpenRouter key),
the shell's app variables cleared, so no field is locked by the environment and the developer's
real config is never touched. The browser saves; the test reads the file. Voice lists come from
a `FakeVoiceCatalog`, never a provider.
"""

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, Route, expect

from language_lab.domain.errors import ErrorCode
from language_lab.domain.setup import PlanAction, PlanItem, ResourceKind, SetupPreview
from language_lab.settings import render_config
from tests.fakes.anki_store import FakeAnkiStore
from tests.fakes.speech import FakeVoiceCatalog
from tests.support import viewports
from tests.support.captures_screen import compose_box, main
from tests.support.fixtures.settings import SettingsFactory
from tests.support.items_screen import choose, editor, write_it_myself
from tests.support.live_server import LiveServer, bind_free_port, run_live_server
from tests.support.navigation import main_nav

SECRET = "sk-or-v1-e2e-config-secret"
APPLIED = "Saved and applied."
RESTART = "Saved. Restart LanguageLab to apply the server and Anki settings."


@pytest.fixture
def voice_catalog() -> FakeVoiceCatalog:
    return FakeVoiceCatalog()


@pytest.fixture
def server(
    settings_factory: SettingsFactory, tmp_path: Path, voice_catalog: FakeVoiceCatalog
) -> Iterator[LiveServer]:
    sock: socket.socket = bind_free_port()
    host, port = sock.getsockname()
    settings = settings_factory(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir()
    path.write_text(render_config(False, {"OPENROUTER_API_KEY": SECRET}), encoding="utf-8")
    with run_live_server(settings, sock, config_path=path, voice_catalog=voice_catalog) as live:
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

    expect(card.get_by_role("status")).to_have_text(APPLIED)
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

    expect(card.get_by_role("status")).to_have_text(APPLIED)
    expect(card.get_by_role("alert")).to_have_count(0)
    assert "OPENROUTER_MODELS=x-ai/grok-5\n" in file_text(server)


@pytest.mark.p1
def test_voice_dropdowns_list_the_saved_models_voices(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    english = card.get_by_label("English voice", exact=True)
    french = card.get_by_label("French voice", exact=True)

    expect(card.get_by_label("Speech model", exact=True)).to_have_value("elevenlabs/eleven-v4")
    expect(english).to_have_value("jessica")  # the saved voice, listed
    expect(french).to_have_value("alice")
    # eleven-v4's voices are untagged: every one is offered for every locale
    expect(english.locator("option")).to_have_text(
        ["sarah (en-US)", "alice (en-US)", "george (en-US)", "jessica (en-US)", "Custom…"]
    )
    expect(french.locator("optgroup")).to_have_attribute("label", "fr-CA, fr-FR")
    expect(card.get_by_label("English voice, custom ID")).to_be_hidden()


@pytest.mark.p1
def test_speech_model_change_lists_its_voices_and_picks_its_default(
    page: Page, server: LiveServer, voice_catalog: FakeVoiceCatalog
) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    english = card.get_by_label("English voice", exact=True)
    expect(english).to_have_value("jessica")

    card.get_by_label("Speech model", exact=True).select_option("mistralai/voxtral-mini-tts-3-0")

    expect(english).to_have_value("en_paul_neutral")
    # Voxtral's voices are untagged: every one is offered for every locale
    expect(english.locator("option")).to_have_text(
        ["en_jane_calm (en-US)", "en_paul_neutral (en-US)", "fr_marie_neutral (en-US)", "Custom…"]
    )
    french = card.get_by_label("French voice", exact=True)
    expect(french).to_have_value("fr_marie_neutral")
    # Offered for both French locales: listed once, in one group naming both
    expect(french.locator("optgroup")).to_have_count(1)
    expect(french.locator("optgroup")).to_have_attribute("label", "fr-CA, fr-FR")
    expect(french.locator("option")).to_have_text(
        [
            "en_jane_calm (fr-CA, fr-FR)",
            "en_paul_neutral (fr-CA, fr-FR)",
            "fr_marie_neutral (fr-CA, fr-FR)",
            "Custom…",
        ]
    )
    assert ("openrouter", "mistralai/voxtral-mini-tts-3-0", ("en-US",)) in voice_catalog.calls
    card.get_by_role("button", name="Save configuration").click()
    expect(card.get_by_role("status")).to_have_text(APPLIED)
    text = file_text(server)
    assert "OPENROUTER_TTS_MODEL=mistralai/voxtral-mini-tts-3-0\n" in text
    assert "TTS_EN_VOICE=en_paul_neutral\n" in text
    assert "TTS_FR_VOICE=fr_marie_neutral\n" in text


@pytest.mark.p1
def test_custom_speech_model_lists_voices_once_typed(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    english = card.get_by_label("English voice", exact=True)
    expect(english).to_have_value("jessica")

    card.get_by_label("Speech model", exact=True).select_option(label="Custom…")
    card.get_by_label("Speech model, custom ID").fill("elevenlabs/eleven-v3")

    expect(english).to_have_value("sarah")  # its first voice: no suggested default for a custom ID
    card.get_by_label("Speech model, custom ID").fill("nobody/no-such-model")
    expect(english).to_have_value("__custom__")
    expect(card.get_by_label("English voice, custom ID")).to_have_value("sarah")
    expect(card).to_contain_text("Couldn't list voices for this choice.")


@pytest.mark.p1
def test_french_from_azure_lists_azure_voices_and_keeps_them_on_a_model_change(
    page: Page, server: LiveServer
) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    french = card.get_by_label("French voice", exact=True)
    expect(french).to_have_value("alice")

    card.get_by_label("French speech from", exact=True).select_option("azure")

    expect(french.locator("optgroup")).to_have_count(2)
    expect(french.locator("optgroup").first).to_have_attribute("label", "fr-CA")
    expect(french).to_have_value("fr-CA-SylvieNeural")  # the first listed
    french.select_option("fr-FR-DeniseNeural")
    card.get_by_label("Speech model", exact=True).select_option("mistralai/voxtral-mini-tts-3-0")

    expect(card.get_by_label("English voice", exact=True)).to_have_value("en_paul_neutral")
    expect(french).to_have_value("fr-FR-DeniseNeural")
    card.get_by_role("button", name="Save configuration").click()
    expect(card.get_by_role("status")).to_have_text(APPLIED)
    text = file_text(server)
    assert "TTS_FR_PROVIDER=azure\n" in text
    assert "TTS_FR_VOICE=fr-FR-DeniseNeural\n" in text


@pytest.mark.p1
def test_voices_that_cannot_be_listed_keep_the_value_as_custom(
    page: Page, server: LiveServer, voice_catalog: FakeVoiceCatalog
) -> None:
    voice_catalog.error = ErrorCode.TTS_FAILED
    voice_catalog.details = {"reason": "not_configured", "keys": ["OPENROUTER_API_KEY"]}
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    english = card.get_by_label("English voice", exact=True)
    custom = card.get_by_label("English voice, custom ID")

    expect(card).to_contain_text("Set and save OPENROUTER_API_KEY to list voices.")
    expect(english).to_have_value("__custom__")
    expect(custom).to_have_value("jessica")
    before = file_text(server)
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text("Nothing changed.")
    assert file_text(server) == before


@pytest.mark.p1
def test_a_voice_typed_while_the_list_loads_is_kept(page: Page, server: LiveServer) -> None:
    held: list[Route] = []

    def hold_english(route: Route) -> None:
        if "language=en" in route.request.url and not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/config/voices?*", hold_english)
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    english = card.get_by_label("English voice", exact=True)
    custom = card.get_by_label("English voice, custom ID")
    expect(card).to_contain_text("Loading voices…")

    custom.fill("typed-voice")
    with page.expect_response(lambda response: "language=en" in response.url):
        held[0].continue_()

    expect(english.locator("option", has_text="jessica (en-US)")).to_have_count(1)
    expect(english).to_have_value("__custom__")
    expect(custom).to_have_value("typed-voice")


@pytest.mark.p1
def test_only_the_latest_voice_list_is_applied(page: Page, server: LiveServer) -> None:
    """The first answer is held back until the second is in: the stale one must not win."""
    held: list[Route] = []

    def hold_azure(route: Route) -> None:
        if "provider=azure" in route.request.url and not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/config/voices?*", hold_azure)
    page.goto(f"{server.url}/setup")
    card = config_card(page)
    french = card.get_by_label("French voice", exact=True)
    provider = card.get_by_label("French speech from", exact=True)
    expect(french).to_have_value("alice")

    provider.select_option("azure")
    provider.select_option("openrouter")
    expect(french).to_have_value("alice")
    with page.expect_response(lambda response: "provider=azure" in response.url):
        held[0].continue_()

    expect(french).to_have_value("alice")
    expect(french.locator("option", has_text="Sylvie")).to_have_count(0)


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


@pytest.mark.p1
def test_a_changed_anki_setting_asks_for_a_restart(page: Page, server: LiveServer) -> None:
    page.goto(f"{server.url}/setup")
    card = config_card(page)

    card.get_by_label("Prefix", exact=True).fill("Other")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text(RESTART)
    assert "ANKI_PREFIX=Other\n" in file_text(server)


@pytest.mark.p1
def test_saving_azure_turns_on_pronunciation_without_a_reload(
    page: Page, settings_factory: SettingsFactory, tmp_path: Path
) -> None:
    """No assessor is injected: the Azure adapter is built from the saved key and region, and
    the Language nav gains Pronunciation in the same document.
    """
    sock = bind_free_port()
    host, port = sock.getsockname()
    settings = settings_factory(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir()
    path.write_text(render_config(False, {"OPENROUTER_API_KEY": SECRET}), encoding="utf-8")
    with run_live_server(
        settings, sock, config_path=path, pronunciation=False, voice_catalog=FakeVoiceCatalog()
    ) as live:
        page.set_viewport_size(viewports.DESKTOP)
        page.goto(f"{live.url}/setup")
        mark = page.evaluate("() => (window.__liveProbe = crypto.randomUUID())")
        card = config_card(page)
        card.get_by_label("Speech key", exact=True).fill("azure-e2e-key")
        card.get_by_label("Region", exact=True).fill("westeurope")
        card.get_by_role("button", name="Save configuration").click()
        expect(card.get_by_role("status")).to_have_text(APPLIED)

        main_nav(page).get_by_role("link", name="English", exact=True).click()

        language_nav = page.get_by_role("navigation", name="English", exact=True)
        expect(language_nav.get_by_role("link", name="Pronunciation")).to_be_visible()
        assert page.evaluate("() => window.__liveProbe") == mark


@pytest.mark.p0
def test_your_language_saves_and_the_draft_editor_names_it_without_a_reload(
    page: Page, server: LiveServer
) -> None:
    """NATIVE_LANGUAGE: the dropdown lists the native languages by name, Russian first; a save
    applies at once, and the next Draft editor labels its meaning fields in the new language.
    """
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(f"{server.url}/setup")
    mark = page.evaluate("() => (window.__liveProbe = crypto.randomUUID())")
    card = config_card(page)
    language = card.get_by_label("Your language", exact=True)

    expect(language).to_have_value("ru")
    expect(language.locator("option")).to_have_count(20)
    expect(language.locator("option").first).to_have_text("Russian")
    expect(language.locator("option", has_text="English")).to_have_count(0)
    language.select_option(label="Ukrainian")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text(APPLIED)
    assert "NATIVE_LANGUAGE=uk\n" in file_text(server)

    main_nav(page).get_by_role("link", name="Captures", exact=True).click()
    compose_box(page).fill("jump to conclusions")
    main(page).get_by_role("button", name="Make an Item", exact=True).click()
    choose(page, "English", "Vocabulary")
    write_it_myself(page).click()

    form = editor(page)
    expect(form.get_by_role("textbox", name="Ukrainian meaning", exact=True)).to_be_visible()
    expect(form.get_by_role("textbox", name="Example in Ukrainian · optional")).to_be_visible()
    expect(form.get_by_role("textbox", name="Ukrainian meaning", exact=True)).to_have_attribute(
        "lang", "uk"
    )
    expect(form.get_by_text("Russian")).to_have_count(0)
    assert page.evaluate("() => window.__liveProbe") == mark  # the same document: no reload


# Card fronts (plan produce-write-card-front)


@pytest.fixture
def card_front_store() -> FakeAnkiStore:
    return FakeAnkiStore()


@pytest.fixture
def card_front_server(
    settings_factory: SettingsFactory,
    tmp_path: Path,
    voice_catalog: FakeVoiceCatalog,
    card_front_store: FakeAnkiStore,
) -> Iterator[LiveServer]:
    sock: socket.socket = bind_free_port()
    host, port = sock.getsockname()
    settings = settings_factory(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    path = tmp_path / "cfg" / ".env"
    path.parent.mkdir()
    path.write_text(render_config(False, {"OPENROUTER_API_KEY": SECRET}), encoding="utf-8")
    with run_live_server(
        settings,
        sock,
        anki_store=card_front_store,
        config_path=path,
        voice_catalog=voice_catalog,
    ) as live:
        yield live


@pytest.mark.p0
def test_a_card_front_saves_and_setup_lists_the_template_repair_at_once(
    page: Page, card_front_server: LiveServer, card_front_store: FakeAnkiStore
) -> None:
    """CARD_FRONT_EN/FR: dropdowns of the two fronts, translation by default; a save applies at
    once and Setup re-reads its plan, so the template repair shows without a reload.
    """
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(f"{card_front_server.url}/setup")
    mark = page.evaluate("() => (window.__liveProbe = crypto.randomUUID())")
    card = config_card(page)
    english = card.get_by_label("English Produce & Write cards show", exact=True)
    french = card.get_by_label("French Produce & Write cards show", exact=True)
    changes = main(page).get_by_role("list", name="What will change in Anki")

    expect(english).to_have_value("translation")
    expect(french).to_have_value("translation")
    expect(english.locator("option")).to_have_text(
        ["Translation in your language", "Explanation in the card's language"]
    )
    expect(main(page).get_by_text("Nothing to change.")).to_be_visible()
    # What the server's plan holds once the save has rebuilt the manifest
    card_front_store.preview = SetupPreview(
        items=(
            PlanItem(PlanAction.REPAIR, ResourceKind.TEMPLATES, "LanguageLab English Vocabulary"),
        )
    )
    english.select_option(label="Explanation in the card's language")
    card.get_by_role("button", name="Save configuration").click()

    expect(card.get_by_role("status")).to_have_text(APPLIED)
    assert "CARD_FRONT_EN=explanation\n" in file_text(card_front_server)
    assert "CARD_FRONT_FR=translation\n" in file_text(card_front_server)
    expect(changes.get_by_role("listitem")).to_contain_text(["Card templates and CSS"])
    expect(changes.get_by_role("listitem")).to_contain_text(["Repair 1"])
    assert page.evaluate("() => window.__liveProbe") == mark  # the same document: no reload


@pytest.mark.p1
def test_a_blank_card_front_shows_the_default(page: Page, card_front_server: LiveServer) -> None:
    """A blank value shows the default's label, so nothing changes unseen."""
    text = file_text(card_front_server).replace("CARD_FRONT_FR=translation", "CARD_FRONT_FR=")
    card_front_server.config_path.write_text(text, encoding="utf-8")
    page.goto(f"{card_front_server.url}/setup")
    french = config_card(page).get_by_label("French Produce & Write cards show", exact=True)

    expect(french).to_have_value("")
    expect(french.locator("option:checked")).to_have_text("Translation in your language (default)")
