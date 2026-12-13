"""OpenRouter Chat Completions behind the Llm port (AD-1, AD-11; addendum A4; FR-16, FR-17, NFR-8).

One POST per attempt, with `models` = OPENROUTER_MODELS in order (OpenRouter's model fallbacks),
the Category's strict JSON Schema as the response format, and `provider.require_parameters` so
only providers honouring the schema are reached. No other routing or privacy keys: OpenRouter's
defaults apply (NFR-8).

Every system prompt names the learner's native language (`native_language`, Russian unless
given); the schema keys keep their `russian` names whatever it is.

The Target helpers (grammar check, CEFR example sentences, an Item's example choices,
translation) go down the same
request path with their own system prompt and strict schema, so they use the same key, models
and provider rule.

An answer that fails validation (not JSON, outside the schema, a refusal, no choices) is asked
for once more with the same body, then `llm_invalid_output`. A failed request (no connection, a
timeout, an error status, a body that isn't JSON) is `llm_failed` at once: only invalid output
retries (architecture, Deferred). Nothing here is logged by default: the prompt, the Target, the
Generation context, the examples context and the answer are content (AD-15). Only the model
evaluator passes a `diagnostics` logger, which then gets each failure's exact reason (status and
OpenRouter's error message, timeout, refusal, validation errors with an excerpt of the answer)
and, at DEBUG, each request's prompts and each answer. The key and headers are never logged.

Only the model evaluator also passes `busy_retries`: then a "try later" refusal (HTTP 429, or
HTTP 402 `in_flight_budget_exhausted`) is waited out and re-sent up to that many times. One that
still fails, or any other 402, is `LlmUnavailable`, still `llm_failed` on the wire, so a run can
tell OpenRouter's account limits from the model's own failures. The app passes none and sends
each request once.
"""

import asyncio
import json
import logging
import math
import random
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from language_lab.domain.catalog import Category, Language
from language_lab.domain.errors import AppError, ErrorCode
from language_lab.domain.helpers import (
    ExampleChoices,
    ExampleSet,
    GrammarCheck,
    Translation,
    example_choices_json_schema,
    examples_json_schema,
    grammar_json_schema,
    translation_json_schema,
)
from language_lab.domain.items import GeneratedFields, generated_model, strict_json_schema

CHAT_COMPLETIONS = "https://openrouter.ai/api/v1/chat/completions"
# Generation is the slowest call the app makes; fallbacks across models add to it
TIMEOUT_S = 60.0
# How much of an upstream body or an answer a diagnostics line quotes
EXCERPT_CHARS = 2000
# Waiting out a "try later" refusal (evaluator only): backoff without Retry-After, and caps
BUSY_BACKOFF_S = 5.0
BUSY_BACKOFF_CAP_S = 120.0
BUSY_WAIT_CAP_S = 300.0
BUSY_JITTER = 0.1  # up to 10 % on top of each wait
IN_FLIGHT_BUDGET_EXHAUSTED = "in_flight_budget_exhausted"

_LANGUAGES = {Language.EN: "English", Language.FR: "French"}
_CATEGORIES = {Category.VOCABULARY: "Vocabulary", Category.SENTENCE: "Sentence"}

# The default native language, by its English name: what the model evaluator and any caller
# that names none get
DEFAULT_NATIVE_LANGUAGE_NAME = "Russian"

# Each system prompt is a template: `{native}` is the learner's native language by its English
# name. The schema keys keep their `russian` names (the wire and Anki fields do too); with a
# language other than Russian, a note says those keys hold text in that language.
_SYSTEM_PROMPT = """\
You write flashcard Drafts for a {native} speaker learning English and French.
Given a Target text, its Language and its Category, answer with the fields of the JSON Schema.
- russian: the one {native} translation of the Target as used in this context, not a dictionary
  list. For a word or phrase (every Vocabulary Target), make it as targeted as the Target
  itself: the closest {native} equivalent of this exact word or phrase, keeping its nuance,
  intensity, register and construction, so that it would translate back to the Target and not
  to its broader synonyms. Prefer a specific word or a short idiomatic phrase over a generic
  one that many other words also translate to (in Russian, for "to be fond of":
  "питать слабость к" or "быть неравнодушным к", not "любить").
- russianAlternatives: other {native} translations a learner might give, one per entry, no
  commas, from the closest to the broadest (a generic equivalent belongs here, not in russian);
  an empty list when there are none.
- hint: a short clue in the Target language that points to the Target without giving it away,
  or null.
- Vocabulary only: partOfSpeech and grammar (usage pattern), or null; example: one natural
  sentence in the Target language that uses the Target; exampleRussian: its {native} translation,
  rendering the Target with russian where that reads naturally.
- Sentence only: note: a short remark on grammar or usage worth knowing, or null.
The Generation context, when given, says where the Target was met: use it to pick the meaning.
"""

_GRAMMAR_PROMPT = """\
You check the grammar of a Target text for a {native} speaker learning English and French.
Given a Target, its Language and its Category, answer with the fields of the JSON Schema.
- correct: true when the Target is grammatical and natural in the Language, else false.
  A Vocabulary Target is a word or phrase, not a full sentence: judge it as one.
- corrected: the corrected Target when it is wrong, changing as little as possible;
  null when it is correct.
- explanation: one or two short sentences in {native} saying what is wrong and why,
  or confirming that it is correct.
"""

_EXAMPLES_PROMPT = """\
You write example sentences for a {native} speaker learning English and French.
Given a Target word or phrase and its Language, answer with the fields of the JSON Schema:
levels, exactly six entries in this order: A1, A2, B1, B2, C1, C2. Each has exactly five
sentences in the Language that use the Target naturally, with vocabulary and grammar fitting
that CEFR level, and each sentence's {native} translation in russian.
The context, when given, says where the Target was met: use it to pick the meaning.
"""

_EXAMPLE_CHOICES_PROMPT = """\
You write example sentences for a {native} speaker learning English and French.
Given a Target word or phrase and its Language, answer with the fields of the JSON Schema:
sentences, exactly ten entries. Each sentence is natural, in the Language, uses the Target, and
differs from the others in situation and structure; russian is its {native} translation.
The {native} meaning, when given, is the sense of the Target to use in every sentence.
The context, when given, says what the sentences should be about: follow it.
"""

_TRANSLATE_PROMPT = """\
You translate for a {native} speaker learning English and French.
Given a Target text and its Language, answer with the fields of the JSON Schema:
- russian: the Target translated from its Language into natural {native}, keeping its register.
  One translation, not a dictionary list. When the Target is a word or a phrase, make it as
  targeted as the Target itself: the closest {native} equivalent of this exact word or phrase,
  keeping its nuance, intensity and construction, so that it would translate back to the Target
  and not to its broader synonyms. Prefer a specific word or a short idiomatic phrase over a
  generic one that many other words also translate to (in Russian, for "to be fond of":
  "питать слабость к" or "быть неравнодушным к", not "любить").
"""

# Added under a prompt whose native language isn't Russian: the keys keep their names
_KEYS_NOTE = """\
The keys named russian (russian, russianAlternatives, exampleRussian) hold {native} text, \
not Russian: write their values in {native}.
"""


def _system_prompt(template: str, native: str) -> str:
    prompt = template.format(native=native)
    if native != DEFAULT_NATIVE_LANGUAGE_NAME:
        prompt += _KEYS_NOTE.format(native=native)
    return prompt


def _user_prompt(language: Language, category: Category, target: str, context: str) -> str:
    lines = [
        f"Language: {_LANGUAGES[language]}",
        f"Category: {_CATEGORIES[category]}",
        f"Target: {target}",
    ]
    if context.strip():
        lines.append(f"Generation context: {context}")
    return "\n".join(lines)


def _grammar_prompt(language: Language, category: Category, target: str) -> str:
    return "\n".join(
        [
            f"Language: {_LANGUAGES[language]}",
            f"Category: {_CATEGORIES[category]}",
            f"Target: {target}",
        ]
    )


def _examples_prompt(language: Language, target: str, context: str) -> str:
    lines = [f"Language: {_LANGUAGES[language]}", f"Target: {target}"]
    if context.strip():
        lines.append(f"Context: {context}")
    return "\n".join(lines)


def _example_choices_prompt(
    language: Language,
    target: str,
    context: str,
    meaning: str,
    native: str = DEFAULT_NATIVE_LANGUAGE_NAME,
) -> str:
    lines = [f"Language: {_LANGUAGES[language]}", f"Target: {target}"]
    if meaning.strip():
        lines.append(f"{native} meaning: {meaning}")
    if context.strip():
        lines.append(f"Context: {context}")
    return "\n".join(lines)


def _translate_prompt(language: Language, text: str) -> str:
    return "\n".join([f"Language: {_LANGUAGES[language]}", f"Target: {text}"])


def _excerpt(text: object) -> str:
    value = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    if len(value) <= EXCERPT_CHARS:
        return value
    return f"{value[:EXCERPT_CHARS]}… [{len(value) - EXCERPT_CHARS} more chars]"


def _error_message(body: object) -> str | None:
    """OpenRouter's `error.message` (with its `metadata`, when given) from a JSON body."""
    if not isinstance(body, dict) or not isinstance(body.get("error"), dict):
        return None
    error = body["error"]
    message = _excerpt(str(error.get("message") or "").strip()) or None
    if error.get("metadata"):
        meta = _excerpt(error["metadata"])
        return f"{message} (metadata: {meta})" if message else f"metadata: {meta}"
    return message


def _validation_errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or '(root)'}: {error['msg']}"
        for error in exc.errors()
    )


def _error_metadata(body: object) -> dict[str, Any]:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        meta = body["error"].get("metadata")
        if isinstance(meta, dict):
            return meta
    return {}


def _seconds(value: object) -> float | None:
    """A `Retry-After` value in seconds, or None when it isn't a non-negative number."""
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _retry_after(response: httpx.Response, body: object) -> float | None:
    """The `Retry-After` header, or else OpenRouter's `error.metadata.headers["Retry-After"]`."""
    header = response.headers.get("retry-after")
    if header is not None and (seconds := _seconds(header)) is not None:
        return seconds
    headers = _error_metadata(body).get("headers")
    if isinstance(headers, dict):
        for name, value in headers.items():
            if str(name).lower() == "retry-after":
                return _seconds(value)
    return None


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class LlmUnavailable(AppError):
    """OpenRouter would not take the request for account reasons (rate limit, in-flight budget,
    credits), so the model never saw it. Still `llm_failed` on the wire, so the app treats it
    like any failed request; the evaluator counts it apart from the model's failures.
    """

    def __init__(self) -> None:
        super().__init__(ErrorCode.LLM_FAILED)


class _InvalidOutput(Exception):
    """The model answered, but not with the generated fields. `reason` says how."""

    def __init__(self, reason: str = "", content: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.content = content


class OpenRouterLlm:
    def __init__(
        self,
        api_key: str,
        models: Sequence[str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        diagnostics: logging.Logger | None = None,
        busy_retries: int = 0,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        timeout: float = TIMEOUT_S,
        native_language: str = DEFAULT_NATIVE_LANGUAGE_NAME,
    ) -> None:
        """`native_language` is the learner's language by its English name ("Ukrainian"): what
        meanings, translations and explanations are asked in; the evaluator passes none, so its
        prompts stay Russian. `diagnostics`, when given, gets why each call failed and, at DEBUG,
        its content; the app passes none, so nothing is logged (AD-15). `busy_retries` > 0 (the
        evaluator only) waits out and re-sends a "try later" refusal that many times, sleeping with
        `sleep` (asyncio's by default; tests pass their own). `timeout` is per phase of a
        request; only the evaluator's local models need a longer one.
        """
        self._models = list(models)
        self._native = native_language
        self._prompts = {
            template: _system_prompt(template, native_language)
            for template in (
                _SYSTEM_PROMPT,
                _GRAMMAR_PROMPT,
                _EXAMPLES_PROMPT,
                _EXAMPLE_CHOICES_PROMPT,
                _TRANSLATE_PROMPT,
            )
        }
        self._log = diagnostics
        self._busy_retries = max(0, busy_retries)
        self._sleep = sleep
        self._timeout = timeout
        self._http = httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    async def generate(
        self, language: Language, category: Category, target: str, generation_context: str
    ) -> GeneratedFields:
        return await self.complete(
            self._prompts[_SYSTEM_PROMPT],
            _user_prompt(language, category, target, generation_context),
            f"{category.value}_draft",
            strict_json_schema(category),
            generated_model(category),
        )

    async def check_grammar(
        self, language: Language, category: Category, target: str
    ) -> GrammarCheck:
        return await self.complete(
            self._prompts[_GRAMMAR_PROMPT],
            _grammar_prompt(language, category, target),
            "grammar_check",
            grammar_json_schema(),
            GrammarCheck,
        )

    async def examples(self, language: Language, target: str, context: str) -> ExampleSet:
        return await self.complete(
            self._prompts[_EXAMPLES_PROMPT],
            _examples_prompt(language, target, context),
            "example_sentences",
            examples_json_schema(),
            ExampleSet,
        )

    async def example_choices(
        self, language: Language, target: str, context: str, meaning: str
    ) -> ExampleChoices:
        return await self.complete(
            self._prompts[_EXAMPLE_CHOICES_PROMPT],
            _example_choices_prompt(language, target, context, meaning, self._native),
            "example_choices",
            example_choices_json_schema(),
            ExampleChoices,
        )

    async def translate(self, language: Language, text: str) -> Translation:
        return await self.complete(
            self._prompts[_TRANSLATE_PROMPT],
            _translate_prompt(language, text),
            "translation",
            translation_json_schema(),
            Translation,
        )

    async def complete[M: BaseModel](
        self, system: str, user: str, name: str, schema: dict[str, Any], model: type[M]
    ) -> M:
        """`model` validated from the answer to one strict-schema request, retried once on
        invalid output only (AD-11). Public so the model evaluator (`language_lab.evals`) can
        send its own prompts and schemas down the same request path.
        """
        if not self._models:
            self._warn("no model to ask")
            raise AppError(ErrorCode.LLM_FAILED)  # nothing to ask
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        body = self._body(messages, name, schema)
        attempts = 2  # one retry, on invalid output only (AD-11)
        for attempt in range(1, attempts + 1):
            self._debug_request(name, system, user)
            reply = await self._post(body)
            self._debug_reply(reply)
            try:
                return self._validate(model, reply)
            except _InvalidOutput as exc:
                if exc.content is None:
                    self._warn(f"invalid output (attempt {attempt} of {attempts}): {exc.reason}")
                else:
                    self._warn(
                        f"invalid output (attempt {attempt} of {attempts}): {exc.reason}; "
                        f"content: {_excerpt(exc.content)}"
                    )
                continue
        raise AppError(ErrorCode.LLM_INVALID_OUTPUT)

    @property
    def _url(self) -> str:
        """Where each request is POSTed. A subclass (the evaluator's Ollama) points elsewhere."""
        return CHAT_COMPLETIONS

    def _body(
        self, messages: list[dict[str, str]], name: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """One request's body: the models in order, the strict schema, `require_parameters`."""
        return {
            "models": self._models,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
            "provider": {"require_parameters": True},
        }

    @property
    def _named(self) -> str:
        return ",".join(self._models) or "(no model)"

    def _warn(self, reason: str) -> None:
        if self._log is not None:
            self._log.warning("%s: %s", self._named, reason)

    def _debug_request(self, name: str, system: str, user: str) -> None:
        # The body without headers: the key is only ever in the Authorization header
        if self._log is not None and self._log.isEnabledFor(logging.DEBUG):
            self._log.debug(
                "%s: request schema=%s\n--- system ---\n%s\n--- user ---\n%s",
                self._named,
                name,
                system.rstrip(),
                user,
            )

    def _debug_reply(self, reply: dict[str, Any]) -> None:
        if self._log is None or not self._log.isEnabledFor(logging.DEBUG):
            return
        try:
            content = reply["choices"][0]["message"]["content"]
        except KeyError, IndexError, TypeError:
            content = None
        self._log.debug(
            "%s: response from provider=%s model=%s usage=%s\n--- content ---\n%s",
            self._named,
            reply.get("provider"),
            reply.get("model"),
            json.dumps(reply.get("usage")),
            content if isinstance(content, str) else json.dumps(reply, ensure_ascii=False),
        )

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        """The reply body. Raises `AppError(LLM_FAILED)`, carrying no upstream text (AD-15);
        the reason goes only to the diagnostics logger, when there is one. A "try later" refusal
        is re-sent up to `busy_retries` times; one still refused, or any 402, raises
        `LlmUnavailable`.
        """
        retry = 0
        while True:
            response, parsed = await self._send(body)
            busy = None if response.is_success else self._busy(response, parsed)
            if busy is None or retry >= self._busy_retries:
                break
            retry += 1
            wait = self._busy_wait(response, parsed, retry)
            self._warn(
                f"busy: HTTP {response.status_code} {busy}: "
                f"retry {retry}/{self._busy_retries} in {wait:.0f}s"
            )
            await (self._sleep or _pause)(wait)
        if not response.is_success:
            if self._log is not None:
                detail = _error_message(parsed) or _excerpt(response.text) or "(empty body)"
                gave_up = f" (still refused after {retry} retries)" if retry else ""
                self._warn(f"failed: HTTP {response.status_code}: {detail}{gave_up}")
            if busy is not None or response.status_code == 402:
                raise LlmUnavailable  # OpenRouter's account limits, not the model
            raise AppError(ErrorCode.LLM_FAILED)
        if parsed is None and self._log is not None:
            self._warn(
                f"failed: HTTP {response.status_code} body is not JSON: "
                f"{_excerpt(response.text) or '(empty body)'}"
            )
        if not isinstance(parsed, dict):
            if parsed is not None:
                self._warn(f"failed: reply is not a JSON object: {_excerpt(parsed)}")
            raise AppError(ErrorCode.LLM_FAILED)
        return parsed

    @staticmethod
    def _busy(response: httpx.Response, parsed: object) -> str | None:
        """Why `response` is a "try later" refusal worth waiting out, or None when it isn't."""
        if response.status_code == 429:
            reason = _error_metadata(parsed).get("reason")
            return str(reason) if reason else "rate limited"
        if (
            response.status_code == 402
            and _error_metadata(parsed).get("reason") == IN_FLIGHT_BUDGET_EXHAUSTED
        ):
            return IN_FLIGHT_BUDGET_EXHAUSTED
        return None

    @staticmethod
    def _busy_wait(response: httpx.Response, parsed: object, retry: int) -> float:
        """Seconds before retry number `retry` (from 1): Retry-After, else 5 s doubling up to
        120 s; at most 300 s, plus up to 10 % jitter.
        """
        given = _retry_after(response, parsed)
        if given is None:
            given = min(BUSY_BACKOFF_S * 2 ** (retry - 1), BUSY_BACKOFF_CAP_S)
        wait = min(given, BUSY_WAIT_CAP_S)
        return wait * (1 + random.uniform(0, BUSY_JITTER))  # noqa: S311 -- jitter, not security

    async def _send(self, body: dict[str, Any]) -> tuple[httpx.Response, object]:
        """One POST: the response and its parsed JSON body (None when it isn't JSON)."""
        try:
            response = await self._http.post(self._url, json=body)
        except httpx.TimeoutException as exc:
            self._warn(
                f"failed: {type(exc).__name__}: timed out (limit {self._timeout:g}s per phase)"
            )
            raise AppError(ErrorCode.LLM_FAILED) from None
        except httpx.HTTPError as exc:
            self._warn(f"failed: {type(exc).__name__}: {exc}")
            raise AppError(ErrorCode.LLM_FAILED) from None
        try:
            parsed: object = response.json()
        except ValueError:
            parsed = None
        return response, parsed

    @staticmethod
    def _validate[M: BaseModel](model: type[M], reply: dict[str, Any]) -> M:
        try:
            message = reply["choices"][0]["message"]
            content = message["content"]
        except KeyError, IndexError, TypeError:
            upstream = _error_message(reply)
            reason = f"error in the reply: {upstream}" if upstream else "no choices in the reply"
            raise _InvalidOutput(reason, _excerpt(reply)) from None
        if not isinstance(content, str):  # null: the model refused
            refusal = message.get("refusal") if isinstance(message, dict) else None
            raise _InvalidOutput(f"refused: {refusal}" if refusal else "refused (no content)")
        try:
            data = json.loads(content)
        except ValueError as exc:
            raise _InvalidOutput(f"not JSON: {exc}", content) from None
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise _InvalidOutput(f"schema mismatch: {_validation_errors(exc)}", content) from None
        except ValueError as exc:
            raise _InvalidOutput(f"schema mismatch: {exc}", content) from None

    async def aclose(self) -> None:
        await self._http.aclose()
