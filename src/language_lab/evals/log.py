"""The evaluator's console log: what each command is doing and exactly why something failed.

Every line goes to stderr as `time LEVEL [context] message`. The context tag names what the line
is about (`run 20261204-… openai/gpt-x en/translate c003`, `gen fr/examples/quick`, `api`), so
lines of concurrent cases can be told apart; `context(tag)` sets it for the code inside, and
tasks started there inherit it. INFO by default, DEBUG (request and response content) with
`--verbose`.

The logger is `language_lab_eval`, outside `language_lab.*`: the app's own log configuration
never applies to it, and it is passed to `OpenRouterLlm` as its diagnostics logger only here.
"""

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TextIO

LOGGER_NAME = "language_lab_eval"
EXCERPT_CHARS = 2000
DEFAULT_CONTEXT = "eval"
FORMAT = "%(asctime)s %(levelname)s [%(context)s] %(message)s"

_context: ContextVar[str] = ContextVar("language_lab_eval_context", default=DEFAULT_CONTEXT)


class ContextFilter(logging.Filter):
    """Stamps each record with the current context tag as `record.context`."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "context"):
            record.context = _context.get()
        return True


class _StderrHandler(logging.StreamHandler):
    """Writes to whatever `sys.stderr` is at emit time, so a swapped stderr is followed."""

    @property  # type: ignore[override]
    def stream(self) -> TextIO:
        return sys.stderr

    @stream.setter
    def stream(self, value: TextIO) -> None:
        pass


logger = logging.getLogger(LOGGER_NAME)
# On the logger itself, so every record carries its tag, whichever handler sees it
if not any(isinstance(f, ContextFilter) for f in logger.filters):
    logger.addFilter(ContextFilter())


def configure(verbose: bool = False) -> logging.Logger:
    """One stderr handler on the evaluator's logger, at DEBUG when `verbose`, else INFO.
    Idempotent: a second call only changes the level.
    """
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    if not any(isinstance(h, _StderrHandler) for h in logger.handlers):
        handler = _StderrHandler()
        handler.setFormatter(logging.Formatter(FORMAT))
        logger.addHandler(handler)
    return logger


@contextmanager
def context(tag: str) -> Iterator[None]:
    """Lines logged inside, and by tasks started inside, carry `tag`."""
    token = _context.set(tag)
    try:
        yield
    finally:
        _context.reset(token)


def current_context() -> str:
    return _context.get()


def excerpt(text: object, limit: int = EXCERPT_CHARS) -> str:
    """`text` as a string cut at `limit` characters, saying how much was cut."""
    value = text if isinstance(text, str) else repr(text)
    if len(value) <= limit:
        return value
    return f"{value[:limit]}… [{len(value) - limit} more chars]"
