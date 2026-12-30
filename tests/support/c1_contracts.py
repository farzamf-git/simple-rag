"""The settings-change contract as the platform defines it (aigp-platform
apps/console/api/src/aigp_console_api/native_contracts.py, C1 commit 2a87e09d), reduced to
the shapes simple-rag's example uses. Update this copy when C1 changes."""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Reference = Annotated[str, Field(min_length=1, max_length=512, pattern=r"\S")]
Name = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PolicyEnforcementMode(StrEnum):
    ACTIVE = "ACTIVE"
    LOG_ONLY = "LOG_ONLY"


class RateLimitMetric(StrEnum):
    REQUESTS = "requests"
    TOKENS = "tokens"
    CONNECTIONS = "connections"


class RateLimitEntry(_Frozen):
    values: tuple[Annotated[str, Field(min_length=1, max_length=512)], ...] = Field(min_length=1)
    metric: RateLimitMetric
    limit: Annotated[StrictInt, Field(ge=0)]
    period_seconds: Annotated[StrictInt, Field(ge=1)]


class CedarPolicySpec(_Frozen):
    name: Name
    definition: str = Field(min_length=1, max_length=10240)
    enforcement_mode: PolicyEnforcementMode = PolicyEnforcementMode.ACTIVE


class RateLimitSpec(_Frozen):
    name: Name
    dimension_keys: tuple[Annotated[str, Field(min_length=1, max_length=256)], ...] = Field(
        min_length=1)
    entries: tuple[RateLimitEntry, ...] = Field(min_length=1)


class GatewayTargetSpec(_Frozen):
    name: Name
    target_ref: Reference


class SettingsChangeArtifact(_Frozen):
    schema_version: Literal["aigp.console.settings-change.v1"] = "aigp.console.settings-change.v1"
    use_case_ref: Reference
    digest: Digest
    gateway_target: GatewayTargetSpec
    rate_limits: tuple[RateLimitSpec, ...] = ()
    cedar_policies: tuple[CedarPolicySpec, ...] = ()
    guardrail_rules: tuple[CedarPolicySpec, ...] = ()
