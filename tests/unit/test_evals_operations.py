"""Plan translation-model-evaluator: one table drives every Operation through the Llm port."""

import pytest

from language_lab.domain.catalog import Category, Language
from language_lab.evals.datasets import Operation
from language_lab.evals.operations import SPECS, spec
from tests.fakes.llm import FakeLlm
from tests.support.aio import run as run_async
from tests.support.evals import input_for

pytestmark = pytest.mark.p1


def test_every_operation_has_a_spec_with_seeds_for_both_languages() -> None:
    assert set(SPECS) == set(Operation)
    for operation, op in SPECS.items():
        assert op.task and op.brief, operation
        for language in Language:
            for seed in op.seeds[language]:
                op.parse_input(seed)  # seeds are valid inputs


@pytest.mark.parametrize("operation", list(Operation))
def test_inputs_batch_schema_is_strict(operation: Operation) -> None:
    schema = spec(operation).batch_schema()
    item = schema["$defs"][spec(operation).input_model.__name__]

    assert schema["required"] == ["cases"] and schema["additionalProperties"] is False
    assert item["additionalProperties"] is False
    assert item["required"] == list(item["properties"])


def test_each_operation_calls_its_port_method_and_answers_on_the_wire() -> None:
    llm = FakeLlm()

    async def answer(operation: Operation) -> dict:
        op = spec(operation)
        raw = op.parse_input(input_for(operation, "jump to conclusions")).model_dump()
        wire = await op.answer(llm, Language.EN, raw)
        op.parse_answer(wire)  # the golden form validates back
        return wire

    async def all_answers() -> dict[Operation, dict]:
        return {operation: await answer(operation) for operation in Operation}

    answers = run_async(all_answers())

    assert [request[1] for request in llm.requests] == [Category.VOCABULARY, Category.SENTENCE]
    assert llm.grammar_requests == [(Language.EN, Category.SENTENCE, "jump to conclusions")]
    assert llm.example_requests == [(Language.EN, "jump to conclusions", "")]
    assert llm.choice_requests == [(Language.EN, "jump to conclusions", "", "")]
    assert llm.translate_requests == [(Language.EN, "jump to conclusions")]
    assert answers[Operation.TRANSLATE] == {"russian": "делать поспешные выводы"}
    assert "exampleRussian" in answers[Operation.GENERATE_VOCABULARY]  # by alias
