"""The Progress screen at /progress, through the running app: per Language a card with its Item
total, stage tiles, the Vocabulary/Sentences split and a per-Exercise table, read from
GET /api/progress; an inline alert with Try again when Anki can't be read.

The seeded runs use a live server over a FakeAnkiStore whose `progress_report` is set; the
error runs stub the API in the browser.
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from language_lab.domain.catalog import Category, Exercise, Language
from language_lab.domain.progress import CardRecord, LanguageProgress, summarize
from language_lab.settings import Settings
from tests.fakes.anki_store import FakeAnkiStore
from tests.support import viewports
from tests.support.live_server import LiveServer, bind_free_port, run_live_server
from tests.support.navigation import (
    CAPTURES,
    PROGRESS,
    go_by_nav,
    main_nav,
    path_pattern,
    screen_heading,
)
from tests.support.network import HeldRoute, stub_api_error

U, P, W, PR = Exercise.UNDERSTAND, Exercise.PRODUCE, Exercise.WRITE, Exercise.PRONOUNCE


def _report() -> tuple[LanguageProgress, ...]:
    vocabulary = summarize(
        Category.VOCABULARY,
        [
            # a mature word
            CardRecord(1, U, 2, 2, 30),
            CardRecord(1, P, 2, 2, 25),
            CardRecord(1, W, 2, 2, 22),
            CardRecord(1, PR, 0, -1, 0),
            # a not-started word
            CardRecord(2, U, 0, 0, 0),
            CardRecord(2, P, 0, -1, 0),
            CardRecord(2, W, 0, -1, 0),
            CardRecord(2, PR, 0, 0, 0),
        ],
    )
    sentences = summarize(
        Category.SENTENCE,
        [CardRecord(3, U, 2, 2, 4), CardRecord(3, P, 1, 1, 0), CardRecord(3, W, 2, 2, 4)],
    )
    empty = tuple(summarize(c, []) for c in Category)
    return (
        LanguageProgress(Language.EN, (vocabulary, sentences)),
        LanguageProgress(Language.FR, empty),
    )


@pytest.fixture
def seeded() -> Iterator[LiveServer]:
    store = FakeAnkiStore()
    store.progress_report = _report()
    sock = bind_free_port()
    host, port = sock.getsockname()
    settings = Settings(host=host, port=port, openrouter_api_key="e2e-openrouter-key")
    with run_live_server(settings, sock, anki_store=store) as server:
        yield server


def language_card(page: Page, name: str):
    return page.get_by_role("main").get_by_role("region", name=name)


@pytest.mark.p0
@pytest.mark.parametrize("viewport", [viewports.PHONE, viewports.DESKTOP], ids=["phone", "desktop"])
def test_progress_is_reached_by_nav(page: Page, viewport: ViewportSize) -> None:
    page.set_viewport_size(viewport)
    page.goto(CAPTURES.path)

    go_by_nav(page, PROGRESS)

    expect(page).to_have_url(path_pattern(PROGRESS.path))
    expect(screen_heading(page)).to_have_text(PROGRESS.heading)


@pytest.mark.p1
def test_progress_is_marked_current_in_main_nav(page: Page) -> None:
    page.set_viewport_size(viewports.DESKTOP)
    page.goto(PROGRESS.path)

    expect(main_nav(page).locator("[aria-current='page']")).to_have_text(["Progress"])


@pytest.mark.p0
@pytest.mark.parametrize("width", ["phone", "desktop"])
def test_counts_render_from_anki(page: Page, seeded: LiveServer, width: str) -> None:
    page.set_viewport_size(viewports.ALL[width])
    page.goto(f"{seeded.url}{PROGRESS.path}")

    english = language_card(page, "English")
    expect(english.get_by_text("3 Items", exact=True)).to_be_visible()
    tiles = english.get_by_role("list", name="Items by stage").get_by_role("listitem")
    expect(tiles).to_have_text(["1Not started", "1Learning", "0Young", "1Mature", "0Paused"])

    categories = english.get_by_role("table", name="Items by category")
    expect(categories.get_by_role("row")).to_have_count(3)
    vocabulary = categories.get_by_role("row", name="Vocabulary")
    expect(vocabulary.get_by_role("cell")).to_have_text(["2", "1", "0", "0", "1", "0"])
    sentences = categories.get_by_role("row", name="Sentences")
    expect(sentences.get_by_role("cell")).to_have_text(["1", "0", "1", "0", "0", "0"])

    exercises = english.get_by_role("table", name="Cards by exercise")
    understand = exercises.get_by_role("row", name="Understand")
    expect(understand.get_by_role("cell")).to_have_text(["1", "0", "1", "1", "0"])
    produce = exercises.get_by_role("row", name="Produce")
    expect(produce.get_by_role("cell")).to_have_text(["0", "1", "0", "1", "1"])
    pronounce = exercises.get_by_role("row", name="Pronounce")
    expect(pronounce.get_by_role("cell")).to_have_text(["1", "0", "0", "0", "1"])

    french = language_card(page, "French")
    expect(french.get_by_text("No Items yet", exact=True)).to_be_visible()
    expect(french.get_by_role("table")).to_have_count(0)


@pytest.mark.p0
def test_anki_down_shows_an_alert_and_try_again_reloads(page: Page) -> None:
    page.set_viewport_size(viewports.DESKTOP)
    stub_api_error(
        page,
        "/api/progress",
        status=503,
        code="anki_unavailable",
        message="Anki isn't reachable. Check that Anki is running.",
    )
    page.goto(PROGRESS.path)

    alert = page.get_by_role("main").get_by_role("alert")
    expect(alert).to_contain_text("Anki isn't reachable")

    page.unroute("**/api/progress")
    held = HeldRoute(page, "/api/progress")
    alert.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("main").get_by_role("status")).to_be_visible()
    held.fulfill_json({"languages": [p.wire() for p in _report()]})

    expect(alert).to_have_count(0)
    expect(language_card(page, "English").get_by_text("3 Items", exact=True)).to_be_visible()
