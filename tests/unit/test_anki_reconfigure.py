"""Card fronts (plan produce-write-card-front): a Setup save that changes a card front swaps a
rebuilt manifest into the app's SetupGate and AnkiConnectStore. The gate forgets its state, so
the next write re-reads it against the new manifest; the store diffs and applies against it.
"""

import httpx
import pytest

from language_lab.adapters.anki.client import AnkiConnectClient
from language_lab.adapters.anki.guard import PrefixGuard
from language_lab.adapters.anki.lock import AnkiLock
from language_lab.adapters.anki.manifest import build_manifest
from language_lab.adapters.anki.setup_gate import SetupGate
from language_lab.adapters.anki.store import AnkiConnectStore
from language_lab.domain.catalog import CardFront, Language
from language_lab.domain.setup import SetupState
from tests.support.aio import run
from tests.support.anki_connect import AnkiConnectReplay
from tests.support.anki_state import collection_replies, managed_collection

PREFIX = "LanguageLab"
ANKI_URL = "http://127.0.0.1:8765"


@pytest.mark.p1
def test_gate_reconfigure_takes_the_manifest_and_forgets_the_state() -> None:
    before = build_manifest(PREFIX)
    after = build_manifest(PREFIX, card_fronts={Language.EN: CardFront.EXPLANATION})
    gate = SetupGate(before)
    gate.set(SetupState.READY)

    gate.reconfigure(after)

    assert gate.state is None
    assert gate._manifest is after


@pytest.mark.p1
def test_store_reconfigure_takes_the_manifest() -> None:
    before = build_manifest(PREFIX)
    after = build_manifest(PREFIX, card_fronts={Language.FR: CardFront.EXPLANATION})
    store = AnkiConnectStore(
        AnkiConnectClient("http://127.0.0.1:8765"), AnkiLock(), manifest=before
    )

    store.reconfigure(after)

    assert store._require_manifest() is after


class _ReconfiguringTransport(httpx.AsyncBaseTransport):
    """Delegates to `inner`; on the first request runs `on_first()`: a save landing mid-run."""

    def __init__(self, inner: httpx.AsyncBaseTransport, on_first) -> None:
        self._inner, self._on_first = inner, on_first

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._on_first is not None:
            on_first, self._on_first = self._on_first, None
            on_first()
        return await self._inner.handle_async_request(request)


@pytest.mark.p0
def test_a_preview_against_a_replaced_manifest_leaves_the_gate_unknown() -> None:
    """A preview that began before `reconfigure` read a READY Anki against the old manifest: it
    must not mark the gate READY, or feature writes would pass before the template repair.
    """
    before = build_manifest(PREFIX)
    after = build_manifest(PREFIX, card_fronts={Language.EN: CardFront.EXPLANATION})
    replay = AnkiConnectReplay(collection_replies(managed_collection(before)))
    gate = SetupGate(before)
    stores: list[AnkiConnectStore] = []

    def save() -> None:
        gate.reconfigure(after)
        stores[0].reconfigure(after)

    transport = _ReconfiguringTransport(replay.transport, save)
    client = AnkiConnectClient(ANKI_URL, transport=transport, guard=PrefixGuard(before), gate=gate)
    stores.append(AnkiConnectStore(client, AnkiLock(), manifest=before, gate=gate))

    preview = run(stores[0].setup_preview())

    assert preview.state is SetupState.READY  # what the old manifest's diff said
    assert gate.state is None  # not written: the next write re-reads against `after`


@pytest.mark.p1
def test_a_preview_against_the_current_manifest_sets_the_gate() -> None:
    manifest = build_manifest(PREFIX)
    replay = AnkiConnectReplay(collection_replies(managed_collection(manifest)))
    gate = SetupGate(manifest)
    client = AnkiConnectClient(
        ANKI_URL, transport=replay.transport, guard=PrefixGuard(manifest), gate=gate
    )
    store = AnkiConnectStore(client, AnkiLock(), manifest=manifest, gate=gate)

    run(store.setup_preview())

    assert gate.state is SetupState.READY
