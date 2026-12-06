"""Optional Azure (2026-12-05) in the browser: what the UI hides without Pronunciation, the
Azure readiness tile, and the voice picker's configured default.

`/api/capabilities` is read once per page load. With `{"pronunciation": false}` the Language
nav has no Pronunciation segment, `/<lang>/pronunciation` shows a "not available" note instead
of the review screen, and Item detail has no "Practise pronunciation" card. The voice picker
shows the device's stored voice, else `/api/audio/voices`'s `default`, else the first voice.

Most tests stub the API in the browser; the last runs a live server with no Azure at all.
"""

import socket
from typing import Any

import pytest
from playwright.sync_api import Page, Route, expect

from tests.support import viewports
from tests.support.captures_screen import main
from tests.support.fixtures.settings import SettingsFactory
from tests.support.item_audio_screen import item_voice
from tests.support.items_screen import item_api, item_detail_path
from tests.support.live_server import bind_free_port, run_live_server
from tests.support.maintain_items_screen import detail_wire, stored_item
from tests.support.navigation import language_nav
from tests.support.network import stub_api_json

CAPABILITIES = "/api/capabilities"
READINESS = "/api/setup/readiness"
VOICES = "/api/audio/voices"
PRACTISE = "Practise pronunciation"
UNAVAILABLE = "Pronunciation isn't available"
AZURE_OFF = "Pronunciation assessment off — add Azure Speech key to enable"

HARPER = "en-US-Harper:MAI-Voice-2.1"
SAGE = "en-US-Sage:MAI-Voice-2.1"
MAI_VOICES = [
    {"name": SAGE, "locale": "en-US", "displayName": "Sage"},
    {"name": HARPER, "locale": "en-US", "displayName": "Harper"},
]


def _stub_item(page: Page) -> dict[str, Any]:
    row = stored_item()
    wire = {**detail_wire(row), "audio": None, "pronunciationExcluded": False}

    def read(route: Route) -> None:
        if route.request.method != "GET":
            route.fallback()
            return
        route.fulfill(json=wire)

    page.route(f"**{item_api('en', row['itemId'])}", read)
    return row


def _readiness(page: Page, azure: dict[str, Any]) -> None:
    stub_api_json(
        page,
        READINESS,
        {
            "prefix": "LanguageLabDev",
            "checks": [
                {"id": "ankiConnect", "ok": True},
                {"id": "azure", **azure},
                {"id": "openrouter", "ok": True},
                {"id": "fullSync", "ok": True},
            ],
        },
    )


class TestWithoutPronunciation:
    @pytest.mark.p0
    @pytest.mark.parametrize("width", ["phone", "desktop"])
    def test_the_language_nav_has_no_pronunciation_segment(self, page: Page, width: str) -> None:
        page.set_viewport_size(viewports.ALL[width])
        stub_api_json(page, CAPABILITIES, {"pronunciation": False})
        page.goto("/en/items")

        nav = language_nav(page, "English")
        expect(nav.get_by_role("link", name="Items", exact=True)).to_be_visible()
        expect(nav.get_by_role("link", name="Pronunciation", exact=True)).to_have_count(0)

    @pytest.mark.p0
    def test_the_pronunciation_route_shows_a_not_available_note(self, page: Page) -> None:
        stub_api_json(page, CAPABILITIES, {"pronunciation": False})
        queue_reads: list[str] = []
        page.on(
            "request",
            lambda request: queue_reads.append(request.url) if "/queue" in request.url else None,
        )
        page.goto("/fr/pronunciation")

        expect(main(page).get_by_role("heading", name=UNAVAILABLE)).to_be_visible()
        expect(main(page).get_by_text("Azure Speech key and region")).to_be_visible()
        assert queue_reads == []

    @pytest.mark.p0
    def test_item_detail_has_no_practise_pronunciation_card(self, page: Page) -> None:
        stub_api_json(page, CAPABILITIES, {"pronunciation": False})
        row = _stub_item(page)
        page.goto(item_detail_path("en", row["itemId"]))

        expect(main(page).get_by_role("heading", name=row["target"])).to_be_visible()
        expect(main(page).get_by_role("checkbox", name=PRACTISE)).to_have_count(0)

    @pytest.mark.p1
    def test_with_pronunciation_both_stay(self, page: Page) -> None:
        stub_api_json(page, CAPABILITIES, {"pronunciation": True})
        row = _stub_item(page)
        page.goto(item_detail_path("en", row["itemId"]))
        expect(main(page).get_by_role("checkbox", name=PRACTISE)).to_be_visible()

        page.goto("/en/items")
        expect(
            language_nav(page, "English").get_by_role("link", name="Pronunciation", exact=True)
        ).to_be_visible()


class TestAzureReadinessTile:
    @pytest.mark.p0
    def test_azure_off_is_an_informational_tile_and_apply_is_not_blocked(self, page: Page) -> None:
        _readiness(page, {"ok": True, "configured": False, "neededBy": []})
        page.goto("/setup")

        tiles = main(page).get_by_role("list", name="Ready to go?").get_by_role("listitem")
        expect(tiles).to_have_text(["AnkiConnect reachable", AZURE_OFF, "OpenRouter configured"])
        expect(main(page).get_by_role("alert")).to_have_count(0)
        expect(main(page).get_by_text("Fix the failing check to continue.")).to_have_count(0)

    @pytest.mark.p0
    def test_azure_needed_by_french_speech_fails_naming_french(self, page: Page) -> None:
        _readiness(page, {"ok": False, "configured": False, "neededBy": ["fr"]})
        page.goto("/setup")

        tiles = main(page).get_by_role("list", name="Ready to go?").get_by_role("listitem")
        expect(tiles.nth(1)).to_contain_text("Azure not configured — needed for French speech")
        expect(main(page).get_by_role("alert")).to_contain_text("TTS_FR_PROVIDER")


class TestDefaultVoice:
    @pytest.mark.p0
    @pytest.mark.parametrize(
        ("stored", "default", "shown"),
        [
            (None, HARPER, HARPER),
            (SAGE, HARPER, SAGE),
            ("en-US-AndrewNeural", HARPER, HARPER),  # an old Azure name falls through
            (None, "en-US-Nobody:MAI-Voice-2.1", SAGE),  # an unlisted default: the first
        ],
        ids=["default", "stored-wins", "stale-stored", "unlisted-default"],
    )
    def test_the_picker_shows_stored_then_default_then_first(
        self, page: Page, stored: str | None, default: str, shown: str
    ) -> None:
        if stored is not None:
            page.add_init_script(f"localStorage.setItem('languagelab.voice.en-US', {stored!r})")
        stub_api_json(page, f"{VOICES}?language=en", {"voices": MAI_VOICES, "default": default})
        row = _stub_item(page)
        page.goto(item_detail_path("en", row["itemId"]))

        expect(item_voice(page)).to_have_value(shown)


@pytest.mark.p1
def test_a_live_server_without_azure_hides_pronunciation(
    page: Page, settings_factory: SettingsFactory
) -> None:
    """Unstubbed: only the OpenRouter key set, and no assessor, so capabilities say no. The
    factory clears the shell's app variables, so an exported AZURE_SPEECH_* can't leak in.
    """
    sock: socket.socket = bind_free_port()
    host, port = sock.getsockname()
    settings = settings_factory(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    with run_live_server(settings, sock, pronunciation=False) as server:
        page.goto(f"{server.url}/en/items")
        nav = language_nav(page, "English")
        expect(nav.get_by_role("link", name="Items", exact=True)).to_be_visible()
        expect(nav.get_by_role("link", name="Pronunciation", exact=True)).to_have_count(0)

        page.goto(f"{server.url}/setup")
        tiles = main(page).get_by_role("list", name="Ready to go?").get_by_role("listitem")
        expect(tiles).to_have_text(["AnkiConnect reachable", AZURE_OFF, "OpenRouter configured"])
