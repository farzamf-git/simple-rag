import pytest
from pydantic import ValidationError

from simple_rag.contracts import Outcome, Question, Source
from simple_rag.prompts import load_prompt
from simple_rag.service import RagService
from tests.support.fakes import FakeAnswerer, FakeRetriever

SOURCES = (
    Source(number=1, text="The office opens at 9.", uri="s3://bucket/published/hours.md",
           score=0.8),
    Source(number=2, text="Parking is free.", uri=None, score=None),
)


def service(root, sources, reply):
    retriever, answerer = FakeRetriever(sources), FakeAnswerer(reply)
    return RagService(retriever, answerer, load_prompt(root, "answer", "v1"), "model-x"), answerer


def test_answer_keeps_only_citations_that_name_a_source(root):
    rag, answerer = service(root, SOURCES, "It opens at 9 [1]. See also [7].")
    answer = rag.ask(Question(prompt="When does it open?"))
    assert answer.outcome == Outcome.ANSWERED
    assert [c.number for c in answer.citations] == [1]
    assert answer.citations[0].uri == "s3://bucket/published/hours.md"
    assert answer.dropped_citations == (7,)
    assert answer.prompt_version == "answer/v1" and answer.model_id == "model-x"
    system, turn = answerer.calls[0]
    assert "[1] The office opens at 9." in turn and "When does it open?" in turn
    assert "NOT_IN_SOURCES" in system


def test_no_sources_never_calls_the_model(root):
    rag, answerer = service(root, (), "unused")
    assert rag.ask(Question(prompt="Anything?")).outcome == Outcome.NO_SOURCES
    assert answerer.calls == []


def test_uncited_answer_is_withheld(root):
    rag, _ = service(root, SOURCES, "It opens at 9 [3].")
    answer = rag.ask(Question(prompt="When?"))
    assert answer.outcome == Outcome.UNCITED and answer.answer is None
    assert answer.dropped_citations == (3,)


def test_not_in_sources(root):
    rag, _ = service(root, SOURCES, "NOT_IN_SOURCES")
    answer = rag.ask(Question(prompt="Who is the CEO?"))
    assert answer.outcome == Outcome.NOT_IN_SOURCES and answer.answer is None


@pytest.mark.parametrize(
    "payload", [{"prompt": ""}, {"prompt": "x" * 1001}, {"prompt": "hi", "extra": 1}])
def test_bad_questions_are_refused(payload):
    with pytest.raises(ValidationError):
        Question.model_validate(payload)
