"""The Strands agent that writes the answer: no tools, one turn, every model argument from
the profile.

Strands and boto3 are imported when the first answer is asked for, so importing this module or
building the app makes no AWS call.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from simple_rag.contracts import GatewayRecord
from simple_rag.protocols import GatewayUrlSource
from simple_rag.settings import ModelProfile


class StrandsAnswerer:
    def __init__(self, profile: ModelProfile, region: str) -> None:
        self._profile = profile
        self._region = region
        self._model: Any = None

    def _bedrock_model(self) -> Any:
        from botocore.config import Config  # lazy: SDK only when used
        from strands.models import BedrockModel

        profile = self._profile
        return BedrockModel(
            model_id=profile.model_id,
            max_tokens=profile.max_tokens,
            region_name=self._region,
            boto_client_config=Config(
                retries={"max_attempts": profile.max_attempts, "mode": "adaptive"},
                connect_timeout=profile.connect_timeout_seconds,
                read_timeout=profile.read_timeout_seconds,
            ),
        )

    def answer(self, system_prompt: str, turn: str, max_tokens: int | None = None) -> str:
        from strands import Agent

        if max_tokens is not None and max_tokens != self._profile.max_tokens:
            raise ValueError(
                "A per-call max_tokens needs the Gateway model path (gateway.* settings)"
            )
        if self._model is None:
            self._model = self._bedrock_model()
        # A new Agent per question: no history carries over between callers.
        # retry_strategy=None: botocore's bounded adaptive retries are the only retries.
        agent = Agent(
            model=self._model,
            system_prompt=system_prompt,
            tools=[],
            callback_handler=None,
            retry_strategy=None,
        )
        return str(agent(turn)).strip()


class ModelCallRefused(Exception):
    """The Gateway refused or failed the model call: its HTTP status and body, verbatim.

    A Cedar deny is 403.
    """

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class DenyOutcome(StrEnum):
    """Why the Gateway refused a model call with 403."""

    BLOCKED = "blocked"  # a named Cedar policy denied it
    GUARD_ERROR = "guard_error"  # a guardrail policy could not be evaluated
    DEFAULT_DENY = "default_deny"  # no policy permits the call
    REFUSED = "refused"  # any other 403


class ModelCallDenied(ModelCallRefused):
    """A 403 from the Gateway, classified. ``payload()`` is the agent's reply for it."""

    def __init__(self, detail: str, outcome: DenyOutcome, policy_id: str | None) -> None:
        super().__init__(403, detail)
        self.outcome, self.policy_id = outcome, policy_id

    def payload(self) -> dict:
        policy = _short_policy(self.policy_id) if self.policy_id else None
        return {"outcome": self.outcome.value, "policy": policy, "answer": None, "citations": []}


# The Gateway's documented deny form; the rest of the message is not parsed.
_POLICY_DENIED = re.compile(r"\[Policy evaluation denied due to ([A-Za-z0-9_-]+)\]")
# aigp's Cedar policy name: aigp_usecase_<use case>_<policy>_<10 hex>-<engine id>
_POLICY_NAME = re.compile(r"^aigp_usecase_[a-z0-9_]+?_(guard_[a-z0-9_]+?)_[0-9a-f]{10}-[a-z0-9]+$")
_LOG = logging.getLogger(__name__)


def _short_policy(policy_id: str) -> str:
    match = _POLICY_NAME.match(policy_id)
    return match.group(1) if match else policy_id


def _trace_id() -> str | None:
    """The current X-Ray trace id (from the OTel context), else None."""
    try:
        from opentelemetry import trace  # lazy: present on the Runtime (ADOT)
    except ImportError:
        return None
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    hex_id = f"{context.trace_id:032x}"
    return f"1-{hex_id[:8]}-{hex_id[8:]}"


def classify_deny(body: str) -> ModelCallDenied:
    """Classify a Gateway 403 body and write one JSON log line for it."""
    try:
        message = str(json.loads(body).get("message", ""))
    except (ValueError, AttributeError):
        message = body
    policy_id = None
    if match := _POLICY_DENIED.search(message):
        outcome, policy_id = DenyOutcome.BLOCKED, match.group(1)
    elif "guardrail policy could not be evaluated" in message:
        outcome = DenyOutcome.GUARD_ERROR
    elif "No policy applies" in message:
        outcome = DenyOutcome.DEFAULT_DENY
    else:
        outcome = DenyOutcome.REFUSED
    line = {"event": "model_call_denied", "outcome": outcome.value, "policy_id": policy_id,
            "trace_id": _trace_id(), "http_status": 403}
    if outcome is DenyOutcome.REFUSED:
        line["body"] = body[:512]  # log only; never in the reply
    _LOG.warning(json.dumps(line))
    return ModelCallDenied(body[:2048], outcome, policy_id)


class GatewayTransportFailed(Exception):
    """The Gateway call got no HTTP answer (connection refused, DNS, timeout)."""


class GatewayRecordInvalid(Exception):
    """aigp's Gateway record is missing, unreadable (AccessDenied) or not a valid GatewayRecord.

    Fail closed: with a record configured there is no fallback URL.
    """


class StaticUrlSource:
    """The Gateway URL from settings (``SIMPLE_RAG_GATEWAY_URL``); a refresh returns the same."""

    def __init__(self, url: str) -> None:
        self._url = url

    def url(self, refresh: bool = False) -> str:
        return self._url


def ssm_client(region: str, profile: ModelProfile) -> Any:
    import boto3  # lazy: no client at import time
    from botocore.config import Config

    config = Config(
        retries={"max_attempts": profile.max_attempts, "mode": "adaptive"},
        connect_timeout=profile.connect_timeout_seconds,
        read_timeout=profile.read_timeout_seconds,
    )
    return boto3.client("ssm", region_name=region, config=config)


class RecordUrlSource:
    """The Gateway URL from aigp's Gateway record (``AIGP_GATEWAY_RECORD``, an SSM parameter).

    Read at the first answer, then cached for ``ttl_seconds``; ``refresh`` reads it again.
    """

    def __init__(
        self,
        name: str,
        client_factory: Callable[[], Any],
        ttl_seconds: float = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._name, self._client_factory = name, client_factory
        self._ttl, self._clock = ttl_seconds, clock
        self._client: Any = None
        self._cached: tuple[str, float] | None = None

    def url(self, refresh: bool = False) -> str:
        now = self._clock()
        if not refresh and self._cached and now - self._cached[1] < self._ttl:
            return self._cached[0]
        url = self._read().gateway_url
        self._cached = (url, now)
        return url

    def _read(self) -> GatewayRecord:
        from botocore.exceptions import BotoCoreError, ClientError  # lazy: SDK only when used

        if self._client is None:
            self._client = self._client_factory()
        try:
            value = self._client.get_parameter(Name=self._name)["Parameter"]["Value"]
        except (BotoCoreError, ClientError) as error:  # ParameterNotFound, AccessDenied, ...
            raise GatewayRecordInvalid(f"{self._name}: {error}") from error
        try:
            return GatewayRecord.model_validate_json(value)
        except ValidationError as error:
            raise GatewayRecordInvalid(
                f"{self._name}: {error.errors(include_input=False, include_url=False)}"
            ) from error


# The Gateway may have moved: the old one is gone (404), its pool rejects us (401) or it is
# unreachable. 403 (a Cedar deny), 429 and 5xx are the current Gateway's answer: never re-read.
_REREAD_STATUSES = frozenset({401, 404})


class GatewayAnswerer:
    """One InvokeModel call through the hub model route (a Gateway inference target), as the
    use case's own caller client: its token comes from AgentCore Identity's Token Vault (the
    OAuth2 provider named in the settings), so the agent never holds the secret, and the Gateway
    applies the use case's Cedar caps, RPM and TPM to the call.

    shortcut: a plain HTTP call, not a Strands model (one turn, no tools); move to a Strands
    model provider for the Gateway when the agent needs tools or several turns.
    """

    def __init__(
        self,
        profile: ModelProfile,
        gateway,
        token=None,
        post=None,
        url_source: GatewayUrlSource | None = None,
    ) -> None:
        self._profile, self._gateway = profile, gateway
        self._url_source = url_source or StaticUrlSource(gateway.url)
        self._token = token or self._vault_token
        self._post = post or _post

    def _vault_token(self) -> str:
        from bedrock_agentcore.identity.auth import (
            requires_access_token,  # lazy: SDK only when used
        )

        @requires_access_token(provider_name=self._gateway.provider, scopes=[], auth_flow="M2M")
        def token(*, access_token: str) -> str:
            return access_token

        return token()

    def answer(self, system_prompt: str, turn: str, max_tokens: int | None = None) -> str:
        token = self._token()
        model = quote(f"{self._gateway.model_target}/{self._gateway.model}", safe="")
        body = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": max_tokens or self._profile.max_tokens,
            "system": system_prompt,
            "messages": [{"role": "user", "content": [{"type": "text", "text": turn}]}],
        }

        def call(url: str) -> tuple[int, str]:
            return self._post(
                f"{url}/inference/model/{model}/invoke",
                body,
                token,
                self._profile.read_timeout_seconds,
            )

        url = self._url_source.url()
        try:
            status, reply = call(url)
            failure = None
        except GatewayTransportFailed as error:
            status, reply, failure = 0, "", error
        if failure is not None or status in _REREAD_STATUSES:
            # One re-read; one retry only if the record now names another Gateway.
            fresh = self._url_source.url(refresh=True)
            if fresh != url:
                status, reply = call(fresh)
            elif failure is not None:
                raise failure
        if status == 403:
            raise classify_deny(reply)
        if status != 200:
            raise ModelCallRefused(status, reply[:2048])
        return "".join(
            item.get("text", "") for item in json.loads(reply).get("content", ())
        ).strip()


def _post(url: str, body: dict, token: str, timeout: int) -> tuple[int, str]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - the Gateway's https URL
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise GatewayTransportFailed(str(error)) from error
