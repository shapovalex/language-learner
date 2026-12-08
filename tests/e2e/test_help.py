"""The Help screen (2026-12-05, topics 2026-12-06, Quick start 2026-12-08): static guidance
reached from the Main nav and the Menu sheet. `/help` is an index of topics grouped Quick start,
Learning, Using LanguageLab and Setting up; each topic is its own page at `/help/<topic>` with a
back link to Help; an unknown topic shows the index. Links to official sites open in a new tab;
links to other topics stay in the app.
"""

import pytest
from playwright.sync_api import ConsoleMessage, Page, ViewportSize, expect

from tests.support import viewports
from tests.support.navigation import (
    CAPTURES,
    HELP,
    MARK_DOCUMENT,
    READ_MARK,
    go_by_nav,
    main_nav,
    path_pattern,
    screen_heading,
)
from tests.support.network import stub_api_json

# (id, title) per topic, in index order, under each group's heading
GROUPS = ("Quick start", "Learning", "Using LanguageLab", "Setting up")
TOPICS = (
    ("quickstart", "Quick start"),
    ("method", "How the method works"),
    ("repetition", "Why recall and repetition"),
    ("memory", "How memory works, and why sleep matters"),
    ("rating", "Rating your answers"),
    ("using", "Using LanguageLab"),
    ("openrouter", "OpenRouter key"),
    ("azure", "Azure Speech key (optional)"),
    ("anki", "Anki and AnkiConnect"),
)

TOPIC_PATHS = {f"/help/{topic}" for topic, _ in TOPICS}

WIDTHS = pytest.mark.parametrize("viewport", viewports.ALL.values(), ids=viewports.ALL.keys())


def _section_headings(page: Page):
    return page.get_by_role("main").get_by_role("heading", level=2)


def _topic_links(page: Page):
    return page.get_by_role("main").locator("a.help-topic-link")


@pytest.mark.p1
@WIDTHS
def test_help_opens_from_nav_with_every_topic(page: Page, viewport: ViewportSize) -> None:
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
    expect(_section_headings(page)).to_have_text(list(GROUPS))
    expect(_topic_links(page)).to_have_text([title for _, title in TOPICS])
    for link, (topic, _) in zip(_topic_links(page).all(), TOPICS, strict=True):
        expect(link).to_have_attribute("href", f"/help/{topic}")
    assert errors == []


@pytest.mark.p1
@pytest.mark.parametrize(("topic", "title"), TOPICS, ids=[topic for topic, _ in TOPICS])
def test_each_topic_opens_with_its_heading_and_a_back_link(
    page: Page, topic: str, title: str
) -> None:
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(HELP.path)
    mark = page.evaluate(MARK_DOCUMENT)

    page.get_by_role("main").get_by_role("link", name=title, exact=True).click()

    expect(page).to_have_url(path_pattern(f"/help/{topic}"))
    expect(screen_heading(page)).to_have_text(title)
    expect(_section_headings(page).first).to_be_visible()
    assert page.evaluate(READ_MARK) == mark
    expect(main_nav(page).get_by_role("link", name=HELP.area, exact=True)).to_have_attribute(
        "aria-current", "page"
    )

    page.get_by_role("main").get_by_role("link", name="‹ Help").click()

    expect(page).to_have_url(path_pattern(HELP.path))
    expect(screen_heading(page)).to_have_text(HELP.heading)


@pytest.mark.p1
def test_a_topic_opens_from_a_deep_link(page: Page) -> None:
    page.goto("/help/memory")

    expect(screen_heading(page)).to_have_text("How memory works, and why sleep matters")
    expect(page.get_by_role("main")).to_contain_text("hippocampus")


@pytest.mark.p1
def test_rating_topic_explains_each_button(page: Page) -> None:
    page.goto("/help/rating")

    main = page.get_by_role("main")
    expect(main).to_contain_text("Again (red): you didn't remember")
    expect(main).to_contain_text("Hard: you got it, but only just")
    expect(main).to_contain_text("Good: you remembered it and could produce it")


@pytest.mark.p2
@pytest.mark.parametrize("path", ["/help/nope", "/help/", "/help/Memory", "/help/topic2"])
def test_an_unknown_topic_shows_the_index(page: Page, path: str) -> None:
    page.goto(path)

    expect(page).to_have_url(path_pattern(path))
    expect(screen_heading(page)).to_have_text(HELP.heading)
    expect(_topic_links(page)).to_have_count(len(TOPICS))


@pytest.mark.p1
def test_help_is_marked_current_in_main_nav(page: Page) -> None:
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(HELP.path)

    expect(main_nav(page).get_by_role("link", name=HELP.area, exact=True)).to_have_attribute(
        "aria-current", "page"
    )


@pytest.mark.p1
@pytest.mark.parametrize("topic", [topic for topic, _ in TOPICS])
def test_external_links_open_in_new_tab(page: Page, topic: str) -> None:
    page.goto(f"/help/{topic}")
    expect(screen_heading(page)).not_to_have_text(HELP.heading)

    for link in page.get_by_role("main").get_by_role("link").all():
        href = link.get_attribute("href") or ""
        if href.startswith("/"):
            # the back link, or a link to another topic: the only ones inside the app
            assert href == HELP.path or href in TOPIC_PATHS
            expect(link).not_to_have_attribute("target", "_blank")
            continue
        assert href.startswith("https://")
        expect(link).to_have_attribute("target", "_blank")
        expect(link).to_have_attribute("rel", "noopener")


@pytest.mark.p2
def test_no_setup_step_asks_for_a_restart_of_languagelab(page: Page) -> None:
    for topic in ("openrouter", "azure"):
        page.goto(f"/help/{topic}")
        expect(screen_heading(page)).not_to_have_text(HELP.heading)
        expect(page.get_by_role("main")).not_to_contain_text("restart LanguageLab")


@pytest.mark.p2
def test_help_shows_azure_topic_without_pronunciation(page: Page) -> None:
    stub_api_json(page, "/api/capabilities", {"pronunciation": False})
    page.goto("/en/pronunciation")
    # Only the stub causes this note: the stub is in effect
    expect(page.get_by_role("main").get_by_text("Pronunciation isn't available")).to_be_visible()

    page.goto("/help/azure")

    expect(screen_heading(page)).to_have_text("Azure Speech key (optional)")
    expect(page.get_by_role("main").get_by_text("Azure is optional.", exact=False)).to_be_visible()


@pytest.mark.p2
def test_azure_topic_walks_a_novice_through_every_step(page: Page) -> None:
    page.goto("/help/azure")

    expect(_section_headings(page)).to_have_text(
        [
            "What you get, and what it costs",
            "Words you will meet",
            "Step 1: Create an Azure account",
            "Step 2: Create a Speech resource",
            "Step 3: Copy the Key and the Region",
            "Step 4: Add them to LanguageLab",
            "If something goes wrong",
            "Keep the key safe, and clean up",
        ]
    )
    main = page.get_by_role("main")
    expect(main).to_contain_text("Resource group: choose Create new")
    expect(main).to_contain_text("Pricing tier: choose Free F0")
    expect(main).to_contain_text("open Keys and Endpoint")
    expect(main).to_contain_text("such as westeurope")


@pytest.mark.p1
def test_quick_start_walks_from_install_to_first_card(page: Page) -> None:
    page.goto("/help/quickstart")

    expect(screen_heading(page)).to_have_text("Quick start")
    expect(_section_headings(page)).to_have_text(
        [
            "What you need",
            "1. Install uv",
            "2. Install Anki and AnkiConnect",
            "3. Get an OpenRouter key",
            "4. Start LanguageLab",
            "5. Run Setup",
            "6. Make your first card",
            "Optional extras",
        ]
    )
    expect(page.get_by_role("main")).to_contain_text("uv --version")


@pytest.mark.p1
def test_quick_start_links_to_a_setup_topic_in_place(page: Page) -> None:
    page.goto("/help/quickstart")
    mark = page.evaluate(MARK_DOCUMENT)

    page.get_by_role("main").get_by_role("link", name="Anki and AnkiConnect", exact=True).click()

    expect(page).to_have_url(path_pattern("/help/anki"))
    expect(screen_heading(page)).to_have_text("Anki and AnkiConnect")
    assert page.evaluate(READ_MARK) == mark
