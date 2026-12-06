"""Run the real app on a loopback port in a background thread."""

import socket
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from language_lab.app import create_app
from language_lab.settings import Settings, render_config
from tests.fakes.anki_store import FakeAnkiStore
from tests.fakes.llm import FakeLlm
from tests.fakes.speech import FakeSpeech, FakeVoiceCatalog

STARTUP_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class LiveServer:
    settings: Settings
    config_path: Path  # the `.env` the Setup screen's Configuration section edits

    @property
    def url(self) -> str:
        return f"http://{self.settings.host}:{self.settings.port}"


def bind_free_port(host: str = "127.0.0.1") -> socket.socket:
    """Bind port 0 and keep the socket, so the port can't be taken before the server uses it."""
    sock = socket.socket()
    sock.bind((host, 0))
    return sock


def closed_port(host: str = "127.0.0.1") -> int:
    """A port nothing listens on, so a connection is refused at once.

    The socket is closed before returning: on macOS a bound but non-listening port drops the
    connection attempt, which then waits out its timeout instead of being refused.
    """
    with bind_free_port(host) as sock:
        return sock.getsockname()[1]


@contextmanager
def run_live_server(
    settings: Settings,
    sock: socket.socket,
    *,
    anki_store: FakeAnkiStore | None = None,
    speech: FakeSpeech | None = None,
    pronunciation: bool = True,
    config_path: Path | None = None,
    voice_catalog: FakeVoiceCatalog | None = None,
) -> Iterator[LiveServer]:
    """Serve `create_app(settings)` on `sock` until the block exits.

    The AnkiStore is the in-memory fake (all checks reachable), and the Llm a `FakeLlm`, so no
    E2E test reaches the developer's real AnkiConnect or OpenRouter. A test that needs another
    state stubs the API in the browser, or passes its own seeded `anki_store` and `speech`
    (a fresh `FakeAnkiStore()` and `FakeSpeech()` by default). `speech` is the app's Tts and,
    unless `pronunciation` is False, its Assessor; without one, Pronunciation is available only
    when `settings` configures Azure.

    The Setup screen edits `config_path`, by default a fresh copy of the template in a temp
    directory, so no test reads or writes the developer's real `.env`. Its voice dropdowns list
    from `voice_catalog` (a fresh `FakeVoiceCatalog()` by default), never a real provider.

    `settings.port` must equal the socket's port: the host allow-list (AD-16) is built
    from settings, so a mismatch rejects every request (R-14).
    """
    if sock.getsockname()[1] != settings.port:
        raise ValueError("settings.port must match the bound socket")
    speech = speech if speech is not None else FakeSpeech()
    voice_catalog = voice_catalog if voice_catalog is not None else FakeVoiceCatalog()
    with tempfile.TemporaryDirectory() as tmp:
        if config_path is None:
            config_path = Path(tmp) / ".env"
            config_path.write_text(render_config(False, {}), encoding="utf-8")
            config_path.chmod(0o600)
        with _serve(
            settings, sock, anki_store, speech, pronunciation, config_path, voice_catalog
        ) as server:
            yield server


@contextmanager
def _serve(
    settings: Settings,
    sock: socket.socket,
    anki_store: FakeAnkiStore | None,
    speech: FakeSpeech,
    pronunciation: bool,
    config_path: Path,
    voice_catalog: FakeVoiceCatalog,
) -> Iterator[LiveServer]:
    config = uvicorn.Config(
        create_app(
            settings,
            anki_store=anki_store if anki_store is not None else FakeAnkiStore(),
            llm=FakeLlm(),
            tts=speech,
            assessor=speech if pronunciation else None,
            config_path=config_path,
            voice_catalog=voice_catalog,
        ),
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("live server did not start")
        time.sleep(0.01)
    try:
        yield LiveServer(settings, config_path)
    finally:
        server.should_exit = True
        thread.join(timeout=STARTUP_TIMEOUT_S)
        sock.close()
