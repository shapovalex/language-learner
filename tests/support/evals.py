"""The model evaluator as the tests see it: an OpenRouter stand-in that answers by request kind,
seeded datasets, a fake judge, and the evaluator UI on a loopback port. Nothing here reaches
the real OpenRouter.
"""

import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI

from language_lab.domain.catalog import Language
from language_lab.domain.helpers import CefrLevel
from language_lab.evals.datasets import Case, Dataset, Operation, Tier, save_dataset
from language_lab.evals.judge import Verdict
from language_lab.evals.operations import spec
from tests.support.live_server import bind_free_port
from tests.support.openrouter import answer, completion

LUNA = "openai/gpt-6-luna"
MODEL_A = "acme/alpha"
MODEL_B = "acme/beta"

# A valid answer per response_format name: what the app's schemas accept
REPLIES: dict[str, dict[str, Any]] = {
    "vocabulary_draft": {
        "russian": "делать поспешные выводы",
        "russianAlternatives": [],
        "hint": None,
        "partOfSpeech": "phrase",
        "grammar": None,
        "example": "Let's not jump to conclusions.",
        "exampleRussian": "Давай не будем делать поспешных выводов.",
    },
    "sentence_draft": {
        "russian": "Не будем делать поспешных выводов.",
        "russianAlternatives": [],
        "hint": None,
        "note": None,
    },
    "grammar_check": {"correct": True, "corrected": None, "explanation": "Ошибок нет."},
    "example_sentences": {
        "levels": [
            {
                "level": level.value,
                "sentences": [
                    {"sentence": f"{level} sentence {i}.", "russian": f"Предложение {i}."}
                    for i in range(5)
                ],
            }
            for level in CefrLevel
        ]
    },
    "example_choices": {
        "sentences": [{"sentence": f"Choice {i}.", "russian": f"Вариант {i}."} for i in range(10)]
    },
    "translation": {"russian": "перевод"},
}

_COUNT = re.compile(r"Write exactly (\d+) new inputs")
_OPERATION = re.compile(r"^Operation: (\w+)$", re.M)
_LANGUAGE = re.compile(r"^Language: (\w+)$", re.M)


def input_for(operation: Operation, target: str) -> dict[str, Any]:
    """A valid input of `operation` with `target`."""
    fields = {"target": target, "context": "", "meaning": "", "category": "sentence"}
    names = spec(operation).input_model.model_fields
    return {name: fields[name] for name in names}


@dataclass
class OpenRouterStub:
    """An httpx transport answering like OpenRouter, by the request's `response_format` name.

    A model in `invalid_models` answers non-JSON content to all but `eval_verdict`. Otherwise
    `eval_inputs` gets the asked number of inputs with fresh Targets (plus `duplicate_inputs`
    extra copies of the first, after `extra_inputs` and the first `repeat_previous` inputs it
    gave before), an app schema gets its `REPLIES` answer, and `eval_verdict`
    gets `score`, or a 500 when `judge_fails`. `sent` keeps every parsed body.
    """

    score: int = 4
    invalid_models: set[str] = field(default_factory=set)
    judge_fails: bool = False
    duplicate_inputs: int = 0
    repeat_previous: int = 0  # how many earlier inputs each batch repeats, ignoring the prompt
    extra_inputs: list[dict[str, Any]] = field(default_factory=list)  # prepended to each batch
    golden_fails_every: int = 0  # every n-th golden answer is not JSON
    sent: list[dict[str, Any]] = field(default_factory=list)
    _targets: int = 0
    _given: list[dict[str, Any]] = field(default_factory=list)
    _goldens: int = 0

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def named(self, name: str) -> list[dict[str, Any]]:
        return [body for body in self.sent if body_name(body) == name]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.sent.append(body)
        name = body_name(body)
        model = body["models"][0]
        if model in self.invalid_models and name != "eval_verdict":
            return httpx.Response(200, json=completion("not json"))
        if name == "eval_inputs":
            user = body["messages"][1]["content"]
            count = int(_COUNT.search(user).group(1))
            operation = Operation(_OPERATION.search(user).group(1))
            language = _LANGUAGE.search(user).group(1)
            cases = []
            for _ in range(count):
                self._targets += 1
                cases.append(input_for(operation, f"{language} target {self._targets}"))
            cases += [cases[0]] * self.duplicate_inputs
            # a careless model: repeats inputs it gave before and the extra ones, every time
            cases = [*self.extra_inputs, *self._given[: self.repeat_previous], *cases]
            self._given += [case for case in cases if case not in self._given]
            return httpx.Response(200, json=answer({"cases": cases}))
        if name == "eval_verdict":
            if self.judge_fails:
                return httpx.Response(500, json={"error": {"message": "down"}})
            return httpx.Response(200, json=answer({"score": self.score, "rationale": "Fine."}))
        if model == LUNA and self.golden_fails_every:
            self._goldens += 1
            if self._goldens % self.golden_fails_every == 0:
                return httpx.Response(200, json=completion("not json"))
        return httpx.Response(200, json=answer(REPLIES[name]))


def body_name(body: dict[str, Any]) -> str:
    return body["response_format"]["json_schema"]["name"]


def models_body() -> dict[str, Any]:
    """A `GET /api/v1/models` body: two models with structured outputs, one without."""

    def model(id_: str, params: list[str]) -> dict[str, Any]:
        return {
            "id": id_,
            "name": id_.upper(),
            "context_length": 128000,
            "pricing": {"prompt": "0.000001", "completion": "0.000002"},
            "supported_parameters": params,
        }

    return {
        "data": [
            model(MODEL_B, ["structured_outputs", "response_format"]),
            model(MODEL_A, ["structured_outputs"]),
            model("acme/plain", ["temperature"]),
        ]
    }


def seed_datasets(
    root: Path,
    tier: Tier,
    *,
    languages: list[Language] | None = None,
    operations: list[Operation] | None = None,
    size: int = 2,
) -> list[Dataset]:
    """Save a `size`-case dataset per Language × Operation of `tier` under `root`."""
    saved = []
    for language in languages or list(Language):
        for operation in operations or list(Operation):
            name = {
                Operation.GENERATE_VOCABULARY: "vocabulary_draft",
                Operation.GENERATE_SENTENCE: "sentence_draft",
                Operation.CHECK_GRAMMAR: "grammar_check",
                Operation.EXAMPLES: "example_sentences",
                Operation.EXAMPLE_CHOICES: "example_choices",
                Operation.TRANSLATE: "translation",
            }[operation]
            dataset = Dataset(
                language=language,
                operation=operation,
                tier=tier,
                reference=LUNA,
                created="2026-12-04T00:00:00+00:00",
                cases=[
                    Case(
                        id=f"c{i + 1:03d}",
                        input=input_for(operation, f"{language.value} seed {i + 1}"),
                        golden=REPLIES[name],
                    )
                    for i in range(size)
                ],
            )
            save_dataset(root, dataset)
            saved.append(dataset)
    return saved


class FakeJudge:
    """Grades `score(model-free answer)` (4 by default), or raises when `fails`; records calls."""

    def __init__(
        self, score: int | Callable[[dict[str, Any]], int] = 4, *, fails: bool = False
    ) -> None:
        self.score = score
        self.fails = fails
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def grade(
        self,
        language: Language,
        operation: Operation,
        case_input: dict[str, Any],
        golden: dict[str, Any],
        answer: dict[str, Any],
    ) -> Verdict:
        self.calls.append({"input": case_input, "answer": answer})
        if self.fails:
            raise RuntimeError("judge down")
        score = self.score(answer) if callable(self.score) else self.score
        return Verdict(score=score, rationale="Graded.")

    async def aclose(self) -> None:
        self.closed = True


@contextmanager
def serve_app(app: FastAPI) -> Iterator[str]:
    """Serve `app` on a free loopback port in a thread; yields its base URL."""
    sock: socket.socket = bind_free_port()
    host, port = sock.getsockname()
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("evaluator server did not start")
        time.sleep(0.01)
    try:
        yield f"http://{host}:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
