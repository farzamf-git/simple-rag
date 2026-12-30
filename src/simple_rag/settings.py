"""Strict settings: config/default.toml, then the environment overrides declared in ENV_OVERRIDES,
then one validation. The model profile (config/model_profiles/<name>.toml) holds every model
argument.

A typo or a missing value fails at start-up, never at the first question.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

_STRICT = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)

# The only environment variables simple-rag reads: variable -> dotted settings field.
ENV_OVERRIDES: Mapping[str, str] = {
    "SIMPLE_RAG_KNOWLEDGE_BASE_ID": "retrieval.knowledge_base_id",
    "SIMPLE_RAG_MODEL_PROFILE": "model_profile",
    "AWS_REGION": "aws_region",
    "SIMPLE_RAG_GATEWAY_URL": "gateway.url",
    "SIMPLE_RAG_GATEWAY_PROVIDER": "gateway.provider",
    "SIMPLE_RAG_GATEWAY_MODEL_TARGET": "gateway.model_target",
    "SIMPLE_RAG_GATEWAY_MODEL": "gateway.model",
    "AIGP_GATEWAY_RECORD": "gateway.record",
}


class RetrievalSettings(BaseModel):
    model_config = _STRICT
    knowledge_base_id: str = Field(pattern=r"^[0-9A-Za-z]{10}$")
    number_of_results: int = Field(ge=1, le=20)
    chunk_chars: int = Field(ge=100, le=20000)


class ModelProfile(BaseModel):
    model_config = _STRICT
    model_id: str = Field(min_length=1)
    max_tokens: int = Field(ge=1)
    max_attempts: int = Field(ge=1, le=5)
    connect_timeout_seconds: int = Field(ge=1, le=60)
    read_timeout_seconds: int = Field(ge=1, le=300)


class GatewaySettings(BaseModel):
    """The model call through the shared Gateway's inference target (aigp: the use case's caps,
    RPM and TPM apply).
    All empty: the model is called directly (standalone). All set, or the start fails.
    ``record`` (aigp's Gateway record, an SSM parameter name) replaces ``url`` when set: the agent
    reads the Gateway URL from the record, so the platform can swap the Gateway with no redeploy.
    """

    model_config = _STRICT
    url: str = Field(default="", pattern=r"^(https://[a-z0-9.-]+)?$")
    record: str = Field(default="", pattern=r"^(/[A-Za-z0-9_.-]+)*$", max_length=2048)
    provider: str = Field(
        default="", pattern=r"^[A-Za-z0-9_-]{0,128}$"
    )  # Token Vault: the caller client's provider
    # the hub model route's Gateway inference target (aigp-route-...)
    model_target: str = Field(default="", pattern=r"^[A-Za-z0-9-]{0,100}$")
    # the route's application profile ARN (aigp fills it from its routes stack)
    model: str = Field(
        default="",
        pattern=r"^(arn:aws[a-z-]*:bedrock:[a-z0-9-]+:[0-9]{12}:application-inference-profile/[a-z0-9]{1,64})?$",
    )

    @property
    def enabled(self) -> bool:
        return bool(self.url or self.record)


class Settings(BaseModel):
    model_config = _STRICT
    aws_region: str = Field(pattern=r"^[a-z]{2}(-[a-z]+)+-[0-9]$")
    model_profile: str = Field(pattern=r"^[a-z0-9-]+$")
    prompt: str = Field(pattern=r"^[a-z0-9_]+$")
    prompt_version: str = Field(pattern=r"^v[0-9]+$")
    retrieval: RetrievalSettings
    gateway: GatewaySettings = GatewaySettings()

    @model_validator(mode="after")
    def _gateway_complete(self) -> Settings:
        values = (
            self.gateway.url or self.gateway.record,
            self.gateway.provider,
            self.gateway.model_target,
            self.gateway.model,
        )
        if any(values) and not all(values):
            raise ValueError(
                "gateway.url (or record), provider, model_target and model are set together "
                "or not at all"
            )
        return self


def _set(data: dict[str, Any], dotted: str, value: str) -> None:
    *parents, leaf = dotted.split(".")
    for part in parents:
        data = data.setdefault(part, {})
    data[leaf] = value


def load_settings(root: Path, environ: Mapping[str, str] | None = None) -> Settings:
    """Read default.toml under ``root``, apply the declared overrides, validate once."""
    environ = os.environ if environ is None else environ
    data = tomllib.loads((root / "config" / "default.toml").read_text())
    for variable, field in ENV_OVERRIDES.items():
        if environ.get(variable):
            _set(data, field, environ[variable])
    return Settings.model_validate(data)


def load_model_profile(root: Path, name: str) -> ModelProfile:
    path = root / "config" / "model_profiles" / f"{name}.toml"
    return ModelProfile.model_validate(tomllib.loads(path.read_text()))
