"""Test doubles for the simple-rag ports and the bedrock-agent-runtime client."""
from __future__ import annotations

from simple_rag.contracts import Source


class FakeRetriever:
    def __init__(self, sources: tuple[Source, ...]) -> None:
        self.sources = sources
        self.questions: list[str] = []

    def retrieve(self, question: str) -> tuple[Source, ...]:
        self.questions.append(question)
        return self.sources


class FakeAnswerer:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def answer(self, system_prompt: str, turn: str, max_tokens: int | None = None) -> str:
        self.calls.append((system_prompt, turn))
        return self.reply


class FakeAgentRuntimeClient:
    """Answers Retrieve with a fixed response and records each request."""

    def __init__(self, response: dict) -> None:
        self.response = response
        self.requests: list[dict] = []

    def retrieve(self, **request) -> dict:
        self.requests.append(request)
        return self.response


class FakeSsmClient:
    """Answers GetParameter with the next queued value (a JSON string or an exception)."""

    def __init__(self, *values) -> None:
        self.values = list(values)
        self.names: list[str] = []

    def get_parameter(self, Name: str) -> dict:  # noqa: N803 - the boto3 keyword
        self.names.append(Name)
        value = self.values.pop(0) if len(self.values) > 1 else self.values[0]
        if isinstance(value, Exception):
            raise value
        return {"Parameter": {"Name": Name, "Value": value}}
