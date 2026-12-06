"""The Help screen (2026-12-05): static guidance at /help, reached from the Main nav and the
Menu sheet. Four sections: how LanguageLab teaches, the OpenRouter key, the optional Azure
Speech key, and Anki with AnkiConnect. Links to official sites open in a new tab.
"""

import pytest
from playwright.sync_api import ConsoleMessage, Page, ViewportSize, expect

from tests.support import viewports
from tests.support.navigation import (
    CAPTURES,
    HELP,
    go_by_nav,
    main_nav,
    path_pattern,
    screen_heading,
)
from tests.support.network import stub_api_json

SECTIONS = (
    "How LanguageLab teaches",
    "OpenRouter key",
    "Azure Speech key (optional)",
    "Anki and AnkiConnect",
)

WIDTHS = pytest.mark.parametrize("viewport", viewports.ALL.values(), ids=viewports.ALL.keys())


def _section_headings(page: Page):
    return page.get_by_role("main").get_by_role("heading", level=2)


@pytest.mark.p1
@WIDTHS
def test_help_opens_from_nav_with_four_sections(page: Page, viewport: ViewportSize) -> None:
    errors: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            errors.append(message.text)

    page.on("console", on_console)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_viewport_size(viewport)
    page.goto(CAPTURES.path)

    go_by_nav(page, HELP)

    expect(page).to_have_url(path_pattern(HELP.path))
    expect(screen_heading(page)).to_have_text(HELP.heading)
    expect(_section_headings(page)).to_have_text(list(SECTIONS))
    assert errors == []


@pytest.mark.p1
def test_help_is_marked_current_in_main_nav(page: Page) -> None:
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(HELP.path)

    expect(main_nav(page).get_by_role("link", name=HELP.area, exact=True)).to_have_attribute(
        "aria-current", "page"
    )


@pytest.mark.p1
def test_external_links_open_in_new_tab(page: Page) -> None:
    page.goto(HELP.path)
    expect(screen_heading(page)).to_have_text(HELP.heading)

    links = page.get_by_role("main").get_by_role("link")
    expect(links.first).to_be_visible()
    for link in links.all():
        assert (link.get_attribute("href") or "").startswith("https://")
        expect(link).to_have_attribute("target", "_blank")
        expect(link).to_have_attribute("rel", "noopener")


@pytest.mark.p2
def test_help_shows_azure_section_without_pronunciation(page: Page) -> None:
    stub_api_json(page, "/api/capabilities", {"pronunciation": False})
    page.goto("/en/pronunciation")
    # Only the stub causes this note: the stub is in effect
    expect(page.get_by_role("main").get_by_text("Pronunciation isn't available")).to_be_visible()

    page.goto(HELP.path)

    expect(_section_headings(page)).to_have_text(list(SECTIONS))
    expect(page.get_by_role("main").get_by_text("Azure is optional.", exact=False)).to_be_visible()
