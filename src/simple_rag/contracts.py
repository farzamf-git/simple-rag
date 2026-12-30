"""Typed records of simple-rag: the request, the retrieved sources and the answer.

Contracts are data shapes (frozen pydantic models). Ports, the things that fetch or generate them,
live in ``protocols.py``.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class FrozenModel(BaseModel):
    """Base of every record: immutable, unknown fields refused, whitespace stripped."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Question(FrozenModel):
    """The invocation payload. 1000 characters is the Bedrock Retrieve query limit."""

    prompt: str = Field(min_length=1, max_length=1000)
    # The answer's output cap for this call (aigp's Cedar max_tokens cap checks it);
    # None: the model profile's.
    max_tokens: int | None = Field(default=None, ge=1, le=8192)


class Source(FrozenModel):
    """One retrieved chunk, numbered from 1 in the order Retrieve returned it."""

    number: int = Field(ge=1)
    text: str = Field(min_length=1)
    uri: str | None = None
    score: float | None = None  # None when Retrieve did not return one; never a made-up 0


class Outcome(StrEnum):
    """How a question ended. Only ANSWERED carries an answer."""

    ANSWERED = "answered"
    NO_SOURCES = "no_sources"  # Retrieve found nothing; the model was not called
    NOT_IN_SOURCES = "not_in_sources"  # the model said the sources do not answer it
    UNCITED = "uncited"  # the model answered without a valid citation; the answer is withheld


class Citation(FrozenModel):
    number: int = Field(ge=1)
    uri: str | None = None
    excerpt: str = Field(max_length=300)


class Answer(FrozenModel):
    """The agent's reply. ``prompt_version`` and ``model_id`` say what produced it."""

    outcome: Outcome
    answer: str | None = None
    citations: tuple[Citation, ...] = ()
    dropped_citations: tuple[int, ...] = ()  # numbers the model cited that no source has
    prompt_version: str
    model_id: str


class GatewayRecord(FrozenModel):
    """aigp's Gateway record (an SSM String parameter, JSON): the Gateway the agent calls now.

    The platform writes it when it swaps the Gateway; the agent reads only ``gateway_url``. Every
    field is checked so a half-written or foreign record fails closed.
    """

    version: int = Field(ge=1)
    gateway_id: str = Field(pattern=r"^[a-z0-9-]{1,100}$")
    gateway_arn: str = Field(
        pattern=r"^arn:aws[a-z-]*:bedrock-agentcore:[a-z0-9-]+:[0-9]{12}:gateway/[a-z0-9-]{1,100}$"
    )
    gateway_url: str = Field(pattern=r"^https://[a-z0-9.-]+$")
    policy_engine_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    policy_engine_arn: str = Field(
        pattern=r"^arn:aws[a-z-]*:bedrock-agentcore:[a-z0-9-]+:[0-9]{12}:\S+$"
    )
    previous_gateway_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,100}$")
    updated_at: datetime
    updated_by: str = Field(min_length=1, max_length=256)
