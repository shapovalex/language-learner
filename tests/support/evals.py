"""The model evaluator as the tests see it: an OpenRouter and Ollama stand-in that answers by
request kind, seeded datasets, a fake judge, and the evaluator UI on a loopback port. Nothing
here reaches the real OpenRouter or a real Ollama.
"""

import asyncio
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
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.domain.helpers import CefrLevel
from language_lab.evals.datasets import TIER_SIZES, Case, Dataset, Operation, Tier, save_dataset
from language_lab.evals.judge import Verdict
from language_lab.evals.operations import spec
from tests.support.live_server import bind_free_port
from tests.support.openrouter import Failure, answer, completion

LUNA = "openai/gpt-6-luna"
# OpenRouter's own error when no provider of a model honours `response_format`
NO_ENDPOINTS = "No endpoints found that support the provided 'response_format' parameter"
REFUSAL = "I can't help with that."
MODEL_A = "acme/alpha"
MODEL_B = "acme/beta"
LOCAL = "ollama/qwen3:8b"
LOCAL_JUDGE = "ollama/gemma4:12b"
OLLAMA_URL = "http://ollama.test:11434"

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


def busy(
    status: int = 429,
    *,
    reason: str | None = None,
    retry_after: str | None = None,
    retry_after_in_body: str | None = None,
) -> Failure:
    """OpenRouter refusing for account reasons: `status` with `error.metadata.reason`, a
    `Retry-After` header, and/or a Retry-After in `error.metadata.headers`, when given.
    """

    def reply(request: httpx.Request) -> httpx.Response:
        metadata: dict[str, Any] = {}
        if reason is not None:
            metadata["reason"] = reason
        if retry_after_in_body is not None:
            metadata["headers"] = {"Retry-After": retry_after_in_body}
        error: dict[str, Any] = {"code": status, "message": "try later"}
        if metadata:
            error["metadata"] = metadata
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return httpx.Response(status, json={"error": error}, headers=headers)

    return reply


def in_flight(retry_after: str | None = None) -> Failure:
    """OpenRouter's 402 `in_flight_budget_exhausted`: too many requests in flight."""
    return busy(402, reason="in_flight_budget_exhausted", retry_after=retry_after)


def input_for(operation: Operation, target: str) -> dict[str, Any]:
    """A valid input of `operation` with `target`."""
    fields = {"target": target, "context": "", "meaning": "", "category": "sentence"}
    names = spec(operation).input_model.model_fields
    return {name: fields[name] for name in names}


@dataclass
class OpenRouterStub:
    """An httpx transport answering like OpenRouter, by the request's `response_format` name.

    A model in `invalid_models` answers non-JSON content to all but `eval_verdict`, one in
    `unservable_models` a 404 with OpenRouter's `NO_ENDPOINTS` error body, and one in
    `refusing_models` a refusal (null content, `REFUSAL`). Otherwise
    `eval_inputs` gets the asked number of inputs with fresh Targets (plus `duplicate_inputs`
    extra copies of the first, after `extra_inputs` and the first `repeat_previous` inputs it
    gave before), an app schema gets its `REPLIES` answer, and `eval_verdict`
    gets `score`, or a 500 when `judge_fails`. `sent` keeps every parsed body.
    Before all that, a model in `scripted` answers its requests with its listed failures in
    order (then as above), and one in `refused` always answers with its failure.

    A request to any other host than openrouter.ai is Ollama's: `GET /api/tags` lists
    `ollama_models`, and a chat completion for `model` is answered as above for
    `ollama/<model>`. `ollama_down` refuses every connection to it. `ollama_requests` keeps
    each Ollama chat request (to read its URL, headers and body).
    """

    score: int = 4
    invalid_models: set[str] = field(default_factory=set)
    unservable_models: set[str] = field(default_factory=set)
    refusing_models: set[str] = field(default_factory=set)
    judge_fails: bool = False
    duplicate_inputs: int = 0
    repeat_previous: int = 0  # how many earlier inputs each batch repeats, ignoring the prompt
    extra_inputs: list[dict[str, Any]] = field(default_factory=list)  # prepended to each batch
    golden_fails_every: int = 0  # every n-th golden answer is not JSON
    scripted: dict[str, list[Failure]] = field(default_factory=dict)  # consumed per request
    refused: dict[str, Failure] = field(default_factory=dict)
    sent: list[dict[str, Any]] = field(default_factory=list)
    ollama_models: list[str] = field(default_factory=list)
    ollama_down: bool = False
    ollama_requests: list[httpx.Request] = field(default_factory=list)
    _targets: int = 0
    _given: list[dict[str, Any]] = field(default_factory=list)
    _goldens: int = 0

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def named(self, name: str) -> list[dict[str, Any]]:
        return [body for body in self.sent if body_name(body) == name]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        local = request.url.host != "openrouter.ai"
        if local and self.ollama_down:
            raise httpx.ConnectError("connection refused", request=request)
        if local and request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": n, "model": n} for n in self.ollama_models]}
            )
        body = json.loads(request.content)
        self.sent.append(body)
        name = body_name(body)
        if local:
            self.ollama_requests.append(request)
            model = f"ollama/{body['model']}"
        else:
            model = body["models"][0]
        if self.scripted.get(model):
            return self.scripted[model].pop(0)(request)
        if model in self.refused:
            return self.refused[model](request)
        if model in self.invalid_models and name != "eval_verdict":
            return httpx.Response(200, json=completion("not json"))
        if model in self.unservable_models:
            return httpx.Response(404, json={"error": {"code": 404, "message": NO_ENDPOINTS}})
        if model in self.refusing_models:
            return httpx.Response(200, json=completion(None))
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


REPLY_NAMES: dict[Operation, str] = {
    Operation.GENERATE_VOCABULARY: "vocabulary_draft",
    Operation.GENERATE_SENTENCE: "sentence_draft",
    Operation.CHECK_GRAMMAR: "grammar_check",
    Operation.EXAMPLES: "example_sentences",
    Operation.EXAMPLE_CHOICES: "example_choices",
    Operation.TRANSLATE: "translation",
}


def golden_for(operation: Operation) -> dict[str, Any]:
    """A valid golden answer of `operation`."""
    return REPLIES[REPLY_NAMES[operation]]


def make_dataset(
    language: Language,
    operation: Operation,
    tier: Tier,
    size: int,
    *,
    label: str = "seed",
    reference: str = LUNA,
) -> Dataset:
    return Dataset(
        language=language,
        operation=operation,
        tier=tier,
        reference=reference,
        created="2026-12-04T00:00:00+00:00",
        cases=[
            Case(
                id=f"c{i + 1:03d}",
                input=input_for(operation, f"{language.value} {label} {i + 1}"),
                golden=golden_for(operation),
            )
            for i in range(size)
        ],
    )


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
            dataset = make_dataset(language, operation, tier, size)
            save_dataset(root, dataset)
            saved.append(dataset)
    return saved


class FakeGenerator:
    """Stands in for `generate_datasets` on one slot: writes a dataset of the tier's size
    labelled "generated", or reports `failed …` and writes nothing when `fails`, or raises
    when `raises` (a bug). It sets `started`, then waits for `release` (set unless `hold`).
    Records its calls, and in `references` the reference model of each, which it records in
    the dataset.
    """

    def __init__(self, root: Path, *, fails: bool = False, hold: bool = False) -> None:
        self.root = root
        self.fails = fails
        self.raises = False
        self.started = threading.Event()
        self.release = threading.Event()
        if not hold:
            self.release.set()
        self.calls: list[tuple[Language, Operation, Tier, bool]] = []
        self.references: list[str] = []

    async def __call__(
        self,
        language: Language,
        operation: Operation,
        tier: Tier,
        force: bool,
        reference: str,
        report: Callable[[str], None],
    ) -> bool:
        self.calls.append((language, operation, tier, force))
        self.references.append(reference)
        self.started.set()
        await asyncio.to_thread(self.release.wait, 10)
        if self.raises:
            raise RuntimeError("generator bug")
        if self.fails:
            report(f"failed {language.value}/{operation.value}/{tier.value}: only 3 of 10 cases")
            return False
        dataset = make_dataset(
            language, operation, tier, TIER_SIZES[tier], label="generated", reference=reference
        )
        report(f"wrote {save_dataset(self.root, dataset)}")
        return True


class FakeAnswerer:
    """Stands in for the reference model: a translation naming the input's Target for
    `translate`, else `golden_for(operation)`; `AppError(LLM_FAILED)` when `fails`. Records
    each input, and in `references` the reference model asked.
    """

    def __init__(self, *, fails: bool = False) -> None:
        self.fails = fails
        self.inputs: list[dict[str, Any]] = []
        self.references: list[str] = []

    async def __call__(
        self, language: Language, operation: Operation, reference: str, raw: dict[str, Any]
    ) -> dict[str, Any]:
        self.inputs.append(raw)
        self.references.append(reference)
        if self.fails:
            raise AppError(ErrorCode.LLM_FAILED)
        if operation == Operation.TRANSLATE:
            return {"russian": f"ответ на {raw['target']}"}
        return golden_for(operation)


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
