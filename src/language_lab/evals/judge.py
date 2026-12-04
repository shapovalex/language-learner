"""The judge: a reference-guided 1–5 grade of a candidate's answer against the golden one.

5 means as good as or better than the golden answer, 3 usable with flaws, 1 wrong. The judge
sees the Operation's task text, the input, the golden answer and the candidate's answer, and
answers a strict schema: a score and a short rationale. A score outside 1–5 is invalid output,
retried once like any other (AD-11).
"""

import json
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, model_validator

from language_lab.adapters.openrouter import OpenRouterLlm
from language_lab.domain.catalog import Language
from language_lab.domain.items import NonBlank, strict_schema
from language_lab.evals.datasets import Operation
from language_lab.evals.operations import LANGUAGE_NAMES, spec

MIN_SCORE = 1
MAX_SCORE = 5

_JUDGE_PROMPT = """\
You grade answers from language models working for LanguageLab, a flashcard app for a Russian
speaker learning English and French. You get the task, its input, a golden answer written by a
strong reference model, and a candidate answer. Grade the candidate against the task, using the
golden answer as the reference, not as the only correct answer: a different wording that is
just as correct and natural is as good.
Score, an integer from 1 to 5:
5: as good as or better than the golden answer.
4: correct and natural, with a minor weakness.
3: usable, with clear flaws (an awkward or partly wrong meaning, register, level or sentence).
2: mostly wrong or misleading, with something usable.
1: wrong: wrong meaning, wrong language, a wrong verdict, or ignores the task.
Answer with the fields of the JSON Schema: score, and rationale: one or two short sentences in
English saying why.
"""


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    score: int
    rationale: NonBlank

    @model_validator(mode="after")
    def _in_range(self) -> Verdict:
        if not MIN_SCORE <= self.score <= MAX_SCORE:
            raise ValueError(f"score must be {MIN_SCORE} to {MAX_SCORE}")
        return self


class Judge(Protocol):
    async def grade(
        self,
        language: Language,
        operation: Operation,
        case_input: dict[str, Any],
        golden: dict[str, Any],
        answer: dict[str, Any],
    ) -> Verdict:
        """The grade of `answer`. Raises on any failure; the runner records `judge_failed`."""
        ...

    async def aclose(self) -> None: ...


def judge_prompt(
    language: Language,
    operation: Operation,
    case_input: dict[str, Any],
    golden: dict[str, Any],
    answer: dict[str, Any],
) -> str:
    def dump(value: dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False)

    return "\n".join(
        [
            f"Language: {LANGUAGE_NAMES[language]}",
            f"Task: {spec(operation).task}",
            f"Input: {dump(case_input)}",
            f"Golden answer: {dump(golden)}",
            f"Candidate answer: {dump(answer)}",
        ]
    )


class OpenRouterJudge:
    """The judge model alone, through `OpenRouterLlm.complete`."""

    def __init__(self, llm: OpenRouterLlm) -> None:
        self._llm = llm

    async def grade(
        self,
        language: Language,
        operation: Operation,
        case_input: dict[str, Any],
        golden: dict[str, Any],
        answer: dict[str, Any],
    ) -> Verdict:
        return await self._llm.complete(
            _JUDGE_PROMPT,
            judge_prompt(language, operation, case_input, golden, answer),
            "eval_verdict",
            strict_schema(Verdict),
            Verdict,
        )

    async def aclose(self) -> None:
        await self._llm.aclose()
