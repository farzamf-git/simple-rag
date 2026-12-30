"""Hermetic test setup: no AWS credentials, config or metadata endpoint is reachable."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # main.py and tests.support


@pytest.fixture(autouse=True)
def hermetic_aws(monkeypatch):
    for name in list(os.environ):
        if name.startswith("AWS_") or name.startswith(("SIMPLE_RAG_", "AIGP_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


@pytest.fixture
def root() -> Path:
    return ROOT


@pytest.fixture
def env() -> dict[str, str]:
    return {"SIMPLE_RAG_KNOWLEDGE_BASE_ID": "KB12345678", "AWS_REGION": "us-east-1"}
