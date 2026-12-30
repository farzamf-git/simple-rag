#!/usr/bin/env python3
"""Fill or check the digest of settings/settings-change.example.json.

The digest is SHA-256 of the artifact's canonical JSON without the digest field, in the platform's
canonical JSON encoding (aigp.shared.config.canonical: sorted keys, compact separators, UTF-8).
The Console renderer recomputes it after it replaces the ${...} placeholders, so the approved digest
differs from this example's.

Also rebuilds the inline OpenAPI payload of settings/gateway-target.json from
settings/agent-openapi.yaml.

    python3 scripts/settings_digest.py          # write
    python3 scripts/settings_digest.py --check  # fail if a file is stale
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "settings" / "settings-change.example.json"
TARGET = ROOT / "settings" / "gateway-target.json"
SCHEMA = ROOT / "settings" / "agent-openapi.yaml"


def digest(artifact: dict) -> str:
    body = {key: value for key, value in artifact.items() if key != "digest"}
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def expected() -> dict[Path, str]:
    target = json.loads(TARGET.read_text())
    runtime = target["targetConfiguration"]["http"]["agentcoreRuntime"]
    runtime["schema"]["source"]["inlinePayload"] = SCHEMA.read_text()
    artifact = json.loads(ARTIFACT.read_text())
    artifact["digest"] = digest(artifact)
    return {path: json.dumps(value, indent=2) + "\n"
            for path, value in ((TARGET, target), (ARTIFACT, artifact))}


def main() -> int:
    stale = [path for path, text in expected().items() if path.read_text() != text]
    if "--check" in sys.argv:
        for path in stale:
            print(f"stale: {path.relative_to(ROOT)} (run scripts/settings_digest.py)")
        return 1 if stale else 0
    for path, text in expected().items():
        path.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
