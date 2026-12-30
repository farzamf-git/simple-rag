"""The question flow: Retrieve, then answer with citations. Deterministic code decides the outcome;
the model only writes the text.

- No sources: NO_SOURCES, and the model is not called.
- The model says NOT_IN_SOURCES: that outcome, no answer.
- No citation that names a retrieved source: UNCITED, and the answer is withheld.
"""
from __future__ import annotations

import logging
import re

from simple_rag.contracts import Answer, Citation, Outcome, Question, Source
from simple_rag.prompts import Prompt
from simple_rag.protocols import Answerer, Retriever

LOGGER = logging.getLogger(__name__)
NOT_IN_SOURCES = "NOT_IN_SOURCES"
_CITATION = re.compile(r"\[(\d+)\]")


def format_sources(sources: tuple[Source, ...]) -> str:
    return "\n\n".join(f"[{source.number}] {source.text}" for source in sources)


class RagService:
    def __init__(self, retriever: Retriever, answerer: Answerer, prompt: Prompt,
                 model_id: str) -> None:
        self._retriever = retriever
        self._answerer = answerer
        self._prompt = prompt
        self._model_id = model_id

    def _reply(self, outcome: Outcome, **fields) -> Answer:
        return Answer(outcome=outcome, prompt_version=f"{self._prompt.name}/{self._prompt.version}",
                      model_id=self._model_id, **fields)

    def ask(self, question: Question) -> Answer:
        sources = self._retriever.retrieve(question.prompt)
        if not sources:
            LOGGER.info("outcome=%s sources=0", Outcome.NO_SOURCES)
            return self._reply(Outcome.NO_SOURCES)
        turn = self._prompt.compose_turn(sources=format_sources(sources), question=question.prompt)
        text = self._answerer.answer(self._prompt.system, turn, question.max_tokens)
        if text == NOT_IN_SOURCES:
            LOGGER.info("outcome=%s sources=%d", Outcome.NOT_IN_SOURCES, len(sources))
            return self._reply(Outcome.NOT_IN_SOURCES)
        by_number = {source.number: source for source in sources}
        cited = sorted({int(number) for number in _CITATION.findall(text)})
        valid = [number for number in cited if number in by_number]
        dropped = tuple(number for number in cited if number not in by_number)
        if not valid:
            LOGGER.warning("outcome=%s sources=%d dropped=%s",
                           Outcome.UNCITED, len(sources), dropped)
            return self._reply(Outcome.UNCITED, dropped_citations=dropped)
        citations = tuple(
            Citation(number=n, uri=by_number[n].uri, excerpt=by_number[n].text[:300]) for n in valid
        )
        LOGGER.info("outcome=%s sources=%d cited=%d dropped=%d",
                    Outcome.ANSWERED, len(sources), len(valid), len(dropped))
        return self._reply(Outcome.ANSWERED, answer=text, citations=citations,
                           dropped_citations=dropped)
