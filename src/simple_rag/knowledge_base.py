"""Bedrock knowledge base adapter: one Retrieve call per question (bedrock-agent-runtime).

boto3 is imported inside the factory so importing this module makes no AWS client.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from simple_rag.contracts import Source
from simple_rag.settings import ModelProfile, RetrievalSettings


def default_client(region: str, profile: ModelProfile) -> Any:
    import boto3  # lazy: no client at import time
    from botocore.config import Config

    config = Config(
        retries={"max_attempts": profile.max_attempts, "mode": "adaptive"},
        connect_timeout=profile.connect_timeout_seconds,
        read_timeout=profile.read_timeout_seconds,
    )
    return boto3.client("bedrock-agent-runtime", region_name=region, config=config)


class KnowledgeBaseRetriever:
    def __init__(self, settings: RetrievalSettings, client_factory: Callable[[], Any]) -> None:
        self._settings = settings
        self._client_factory = client_factory
        self._client: Any = None

    def retrieve(self, question: str) -> tuple[Source, ...]:
        if self._client is None:
            self._client = self._client_factory()
        response = self._client.retrieve(
            knowledgeBaseId=self._settings.knowledge_base_id,
            retrievalQuery={"text": question},
            retrievalConfiguration={
                "managedSearchConfiguration": {  # managed KBs reject vectorSearchConfiguration
                    "numberOfResults": self._settings.number_of_results
                }
            },
        )
        sources: list[Source] = []
        for result in response.get("retrievalResults", []):
            text = (result.get("content") or {}).get("text", "").strip()
            if not text:
                continue
            location = result.get("location") or {}
            uri = next(
                (value["uri"] for value in location.values()
                 if isinstance(value, dict) and value.get("uri")),
                None,
            )
            sources.append(Source(
                number=len(sources) + 1,
                text=text[: self._settings.chunk_chars],
                uri=uri,
                score=result.get("score"),
            ))
        return tuple(sources)
