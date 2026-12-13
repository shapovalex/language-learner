"""The native language in the OpenRouter prompts (plan native-language-setting).

`OpenRouterLlm(..., native_language=<English name>)` asks every system prompt (Draft, grammar
check, CEFR examples, example choices, translation) for that language; without it, Russian,
word for word as before. The schema keys keep their `russian` names: a non-Russian prompt says
those keys hold text in the chosen language. The example choices' meaning line names it too.
"""

from collections.abc import Callable
from typing import Any

import pytest

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Category, Language
from tests.support.aio import settle
from tests.support.drafts import CONTEXT, GENERATED_VOCABULARY, VOCABULARY_TARGET
from tests.support.helpers import (
    CHOICES_CONTEXT,
    CHOICES_MEANING,
    EXAMPLE_CHOICES,
    EXAMPLES,
    EXAMPLES_CONTEXT,
    EXAMPLES_TARGET,
    GRAMMAR_INCORRECT,
    INCORRECT_TARGET,
    TRANSLATE_TARGET,
    TRANSLATION,
)
from tests.support.openrouter import API_KEY, OpenRouterReplay, answer

MODELS = ["openai/gpt-5.6-luna"]

# Each operation: the reply it is given, and the call that sends one request
CALLS: dict[str, tuple[dict[str, Any], Callable[[OpenRouterLlm], Any]]] = {
    "draft": (
        GENERATED_VOCABULARY,
        lambda llm: llm.generate(Language.EN, Category.VOCABULARY, VOCABULARY_TARGET, CONTEXT),
    ),
    "grammar": (
        GRAMMAR_INCORRECT,
        lambda llm: llm.check_grammar(Language.EN, Category.SENTENCE, INCORRECT_TARGET),
    ),
    "examples": (
        EXAMPLES,
        lambda llm: llm.examples(Language.FR, EXAMPLES_TARGET, EXAMPLES_CONTEXT),
    ),
    "example-choices": (
        EXAMPLE_CHOICES,
        lambda llm: llm.example_choices(
            Language.FR, EXAMPLES_TARGET, CHOICES_CONTEXT, CHOICES_MEANING
        ),
    ),
    "translate": (TRANSLATION, lambda llm: llm.translate(Language.FR, TRANSLATE_TARGET)),
}


def _sent(operation: str, **kwargs: Any) -> dict[str, Any]:
    """The body of the one request `operation` sends on an adapter built with `kwargs`."""
    reply, call = CALLS[operation]
    replay = OpenRouterReplay([answer(reply)])
    llm = OpenRouterLlm(API_KEY, MODELS, transport=replay.transport, **kwargs)
    outcome = settle(call(llm))
    assert not isinstance(outcome, BaseException), outcome
    assert len(replay.sent) == 1
    return replay.sent[0].body


def _system(body: dict[str, Any]) -> str:
    return next(m["content"] for m in body["messages"] if m["role"] == "system")


def _user(body: dict[str, Any]) -> str:
    return next(m["content"] for m in body["messages"] if m["role"] == "user")


@pytest.mark.p0
@pytest.mark.parametrize("operation", CALLS)
def test_each_prompt_asks_for_the_chosen_native_language(operation: str) -> None:
    system = _system(_sent(operation, native_language="Ukrainian"))

    assert "a Ukrainian speaker" in system
    assert "Russian speaker" not in system
    # The keys keep their names: the prompt says what they hold
    assert "hold Ukrainian text, not Russian" in system


@pytest.mark.p0
@pytest.mark.parametrize("operation", CALLS)
def test_without_a_native_language_each_prompt_is_russian_as_before(operation: str) -> None:
    system = _system(_sent(operation))

    assert "a Russian speaker" in system
    assert "not Russian" not in system  # no note on the key names: they already say Russian


@pytest.mark.p1
def test_example_choices_name_the_meaning_in_the_native_language() -> None:
    user = _user(_sent("example-choices", native_language="Japanese"))

    assert f"Japanese meaning: {CHOICES_MEANING}" in user
    assert "Russian meaning" not in user


@pytest.mark.p1
def test_the_strict_schema_keys_keep_their_russian_names() -> None:
    body = _sent("translate", native_language="Spanish")

    schema = body["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"russian"}


@pytest.mark.p1
@pytest.mark.parametrize("operation", ["draft", "translate"])
@pytest.mark.parametrize("native", [None, "Ukrainian"])
def test_the_primary_translation_is_asked_to_be_targeted_not_generic(
    operation: str, native: str | None
) -> None:
    # "to be fond of" is not "любить": the one translation pins the Target's exact meaning
    kwargs = {"native_language": native} if native else {}
    system = " ".join(_system(_sent(operation, **kwargs)).split())  # the prompt's wrapping aside

    expected = native or "Russian"
    assert f"the closest {expected} equivalent of this exact word or phrase" in system
    assert "translate back to the Target and not to its broader synonyms" in system
    assert "generic one that many other words also translate to" in system


@pytest.mark.p1
def test_the_draft_puts_generic_equivalents_among_the_alternatives() -> None:
    system = " ".join(_system(_sent("draft")).split())

    assert "from the closest to the broadest" in system
    assert "a generic equivalent belongs here, not in russian" in system
