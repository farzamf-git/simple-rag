"""Ports of simple-rag. The service depends on these; ``bootstrap`` wires the AWS adapters and the
tests wire fakes (tests/support/fakes.py). Records they exchange are in ``contracts.py``."""

from __future__ import annotations

from typing import Protocol

from simple_rag.contracts import Source


class Retriever(Protocol):
    def retrieve(self, question: str) -> tuple[Source, ...]:
        """Return the chunks for a question, best first. Empty when nothing matched."""


class Answerer(Protocol):
    def answer(self, system_prompt: str, turn: str, max_tokens: int | None = None) -> str:
        """Return the model's text for one turn.

        ``max_tokens``: this call's cap, else the profile's.
        """


class GatewayUrlSource(Protocol):
    def url(self, refresh: bool = False) -> str:
        """Return the Gateway URL to call. ``refresh``: read it again now, skipping any cache."""
