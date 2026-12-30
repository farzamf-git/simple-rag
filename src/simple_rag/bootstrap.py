"""Composition root: settings, profile and prompt from disk, then the AWS adapters.

Building the service creates no AWS client; the first question does.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from simple_rag.knowledge_base import KnowledgeBaseRetriever, default_client
from simple_rag.llm import (
    GatewayAnswerer,
    RecordUrlSource,
    StaticUrlSource,
    StrandsAnswerer,
    ssm_client,
)
from simple_rag.prompts import load_prompt
from simple_rag.service import RagService
from simple_rag.settings import load_model_profile, load_settings

_log = logging.getLogger(__name__)


def build_service(root: Path, environ: Mapping[str, str] | None = None) -> RagService:
    settings = load_settings(root, environ)
    profile = load_model_profile(root, settings.model_profile)
    prompt = load_prompt(root, settings.prompt, settings.prompt_version)
    retriever = KnowledgeBaseRetriever(
        settings.retrieval, lambda: default_client(settings.aws_region, profile)
    )
    # aigp: the model call goes through the shared Gateway as the use case's caller client;
    # standalone: direct.
    gateway = settings.gateway
    if gateway.record:
        # aigp: the record names the Gateway; read at the first answer, so a swap needs no deploy.
        _log.info("Gateway URL source: SSM record %s", gateway.record)
        source = RecordUrlSource(
            gateway.record, lambda: ssm_client(settings.aws_region, profile)
        )
        answerer = GatewayAnswerer(profile, gateway, url_source=source)
    elif gateway.url:
        _log.info("Gateway URL source: SIMPLE_RAG_GATEWAY_URL")
        answerer = GatewayAnswerer(profile, gateway, url_source=StaticUrlSource(gateway.url))
    else:
        _log.info("Gateway URL source: none (direct model call)")
        answerer = StrandsAnswerer(profile, settings.aws_region)
    return RagService(retriever, answerer, prompt, profile.model_id)
