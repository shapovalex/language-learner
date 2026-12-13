"""The six evaluated Operations, one table driving dataset generation, runs and judging.

Each Operation names its input model (what a Case's `input` holds, and the strict schema the
reference model writes inputs to), the app's answer model (what a golden or candidate answer
validates as), how one input goes through the `Llm` port, so a candidate meets exactly the
production prompt and schema, and the task text the judge reads.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model

from language_lab.domain.catalog import Category, Language
from language_lab.domain.helpers import ExampleChoices, ExampleSet, GrammarCheck, Translation
from language_lab.domain.items import (
    GeneratedSentence,
    GeneratedVocabulary,
    NonBlank,
    normalize_text,
    strict_schema,
)
from language_lab.evals.datasets import Operation
from language_lab.ports.llm import Llm

LANGUAGE_NAMES = {Language.EN: "English", Language.FR: "French"}


class _Input(BaseModel):
    # Every field required, nothing extra: an input the reference model writes to a strict schema
    model_config = ConfigDict(frozen=True, extra="forbid")

    target: NonBlank

    def key(self) -> str:
        """What makes two inputs the same, for de-duplication: the normalized Target."""
        return normalize_text(self.target)


class TargetInput(_Input):
    """A Target and where it was met (empty when there is no context)."""

    context: str


class GrammarInput(_Input):
    category: Category


class ChoicesInput(_Input):
    context: str
    meaning: str


class TranslateInput(_Input):
    pass


type Call = Callable[[Llm, Language, Any], Awaitable[BaseModel]]


@dataclass(frozen=True)
class OperationSpec:
    operation: Operation
    input_model: type[_Input]
    answer_model: type[BaseModel]
    call: Call
    task: str  # what the judge is told the answer must do
    brief: str  # what kind of inputs the reference model writes
    seeds: dict[Language, list[dict[str, Any]]]

    def parse_input(self, raw: dict[str, Any]) -> _Input:
        return self.input_model.model_validate(raw)

    def parse_answer(self, raw: dict[str, Any]) -> BaseModel:
        return self.answer_model.model_validate(raw)

    async def answer(self, llm: Llm, language: Language, raw: dict[str, Any]) -> dict[str, Any]:
        """The Llm's answer to one Case's input, on the wire. Raises what the port raises."""
        result = await self.call(llm, language, self.parse_input(raw))
        return result.model_dump(by_alias=True, mode="json")

    def batch_model(self) -> type[BaseModel]:
        """`{cases: [input, ...]}`: what the reference model writes a batch of inputs as."""
        return create_model(
            f"{self.input_model.__name__}Batch",
            __config__=ConfigDict(extra="forbid"),
            cases=(list[self.input_model], ...),
        )

    def batch_schema(self) -> dict[str, Any]:
        return strict_schema(self.batch_model())


# What every batch of inputs is told to vary over
VARIETY = """\
Vary them widely: everyday and rare, literal and figurative, polysemous words whose meaning
depends on the context, idioms and phrasal verbs, formal, neutral, colloquial and slang
register, false friends for a Russian speaker, and topics from work, travel, family, news,
science, food, sport and feelings."""


async def _generate_vocabulary(llm: Llm, language: Language, i: TargetInput) -> BaseModel:
    return await llm.generate(language, Category.VOCABULARY, i.target, i.context)


async def _generate_sentence(llm: Llm, language: Language, i: TargetInput) -> BaseModel:
    return await llm.generate(language, Category.SENTENCE, i.target, i.context)


async def _check_grammar(llm: Llm, language: Language, i: GrammarInput) -> BaseModel:
    return await llm.check_grammar(language, i.category, i.target)


async def _examples(llm: Llm, language: Language, i: TargetInput) -> BaseModel:
    return await llm.examples(language, i.target, i.context)


async def _example_choices(llm: Llm, language: Language, i: ChoicesInput) -> BaseModel:
    return await llm.example_choices(language, i.target, i.context, i.meaning)


async def _translate(llm: Llm, language: Language, i: TranslateInput) -> BaseModel:
    return await llm.translate(language, i.target)


SPECS: dict[Operation, OperationSpec] = {
    spec.operation: spec
    for spec in [
        OperationSpec(
            operation=Operation.GENERATE_VOCABULARY,
            input_model=TargetInput,
            answer_model=GeneratedVocabulary,
            call=_generate_vocabulary,
            task=(
                "Write a Vocabulary flashcard Draft for a Russian speaker: the one Russian "
                "translation that fits the Target in its context (not a dictionary list), as "
                "targeted as the Target itself: the closest Russian equivalent keeping its "
                "nuance, intensity, register and construction, not a generic word that many "
                "other words also translate to; a few Russian alternatives with no commas, "
                "closest first; an optional hint in the Target language "
                "that does not give the Target away, the part of speech and usage pattern, one "
                "natural example sentence using the Target and its Russian translation, which "
                "renders the Target with the main translation where that reads naturally."
            ),
            brief=(
                "Each input is a Vocabulary Target (a word, phrase, idiom or phrasal verb) and "
                "a Generation context: a short note or quoted sentence saying where it was met. "
                "About a third have an empty context."
            ),
            seeds={
                Language.EN: [
                    {
                        "target": "jump to conclusions",
                        "context": "Said about a hasty post-mortem of an outage.",
                    },
                    {
                        "target": "bank",
                        "context": "The river overflowed its banks after the storm.",
                    },
                ],
                Language.FR: [
                    {
                        "target": "avoir du mal à",
                        "context": 'Heard in Montréal: "J\'ai du mal à me réveiller."',
                    },
                ],
            },
        ),
        OperationSpec(
            operation=Operation.GENERATE_SENTENCE,
            input_model=TargetInput,
            answer_model=GeneratedSentence,
            call=_generate_sentence,
            task=(
                "Write a Sentence flashcard Draft for a Russian speaker: a natural Russian "
                "translation of the whole sentence keeping its register, a few Russian "
                "alternatives with no commas, closest first, an optional hint in the Target "
                "language that does not give the sentence away, and an optional short note on "
                "grammar or usage worth knowing."
            ),
            brief=(
                "Each input is a Sentence Target (one natural sentence a learner might meet) and "
                "a Generation context saying where it was met. About half have an empty context."
            ),
            seeds={
                Language.EN: [{"target": "I'd rather not jump to conclusions.", "context": ""}],
                Language.FR: [{"target": "Ne tirons pas de conclusions hâtives.", "context": ""}],
            },
        ),
        OperationSpec(
            operation=Operation.CHECK_GRAMMAR,
            input_model=GrammarInput,
            answer_model=GrammarCheck,
            call=_check_grammar,
            task=(
                "Check the grammar of the Target: say whether it is grammatical and natural in "
                "the Language (a Vocabulary Target is a word or phrase, judged as one), give the "
                "corrected Target changing as little as possible when it is wrong, and explain "
                "in one or two short Russian sentences what is wrong and why, or confirm it is "
                "correct."
            ),
            brief=(
                "Each input is a Target and its Category (vocabulary for a word or phrase, "
                "sentence for a full sentence), mostly sentences. About half are grammatically "
                "correct and natural; the other half contain one or two realistic learner "
                "mistakes (agreement, tense, articles, prepositions, word order, gender, "
                "auxiliary choice, spelling that changes grammar)."
            ),
            seeds={
                Language.EN: [{"target": "He go to school.", "category": "sentence"}],
                Language.FR: [{"target": "Elle a allé au cinéma hier.", "category": "sentence"}],
            },
        ),
        OperationSpec(
            operation=Operation.EXAMPLES,
            input_model=TargetInput,
            answer_model=ExampleSet,
            call=_examples,
            task=(
                "Write example sentences for the Target: for each CEFR level A1, A2, B1, B2, C1, "
                "C2 in order, five natural sentences in the Language that use the Target, with "
                "vocabulary and grammar fitting that level, each with its Russian translation. "
                "The context, when given, picks the meaning."
            ),
            brief=(
                "Each input is a Target word or phrase and an optional context (empty for about "
                "half) that picks one meaning of a polysemous Target."
            ),
            seeds={
                Language.EN: [{"target": "jump to conclusions", "context": ""}],
                Language.FR: [{"target": "avoir du mal à", "context": ""}],
            },
        ),
        OperationSpec(
            operation=Operation.EXAMPLE_CHOICES,
            input_model=ChoicesInput,
            answer_model=ExampleChoices,
            call=_example_choices,
            task=(
                "Write exactly ten natural example sentences in the Language that use the "
                "Target, differing from each other in situation and structure, each with its "
                "Russian translation. Every sentence uses the given Russian meaning's sense of "
                "the Target, and follows the context when one is given."
            ),
            brief=(
                "Each input is a Target word or phrase, the Russian meaning to keep (empty for "
                "about a quarter), and an optional context saying what the sentences should be "
                "about (empty for about half)."
            ),
            seeds={
                Language.EN: [
                    {"target": "bank", "context": "", "meaning": "берег"},
                ],
                Language.FR: [
                    {"target": "avoir du mal à", "context": "", "meaning": "с трудом удаётся"},
                ],
            },
        ),
        OperationSpec(
            operation=Operation.TRANSLATE,
            input_model=TranslateInput,
            answer_model=Translation,
            call=_translate,
            task=(
                "Translate the Target from its Language into one natural Russian translation, "
                "keeping its register; not a dictionary list. A word or phrase gets its closest "
                "Russian equivalent keeping its nuance, intensity and construction, not a generic "
                "word that many other words also translate to."
            ),
            brief=(
                "Each input is a Target text a learner captured: a word, an idiom, a phrase or "
                "one to three sentences, from signs, messages, articles, dialogue and books."
            ),
            seeds={
                Language.EN: [{"target": "I'd rather not jump to conclusions."}],
                Language.FR: [{"target": "Il fait un temps de chien."}],
            },
        ),
    ]
}


def spec(operation: Operation) -> OperationSpec:
    return SPECS[operation]
