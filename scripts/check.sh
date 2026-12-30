#!/usr/bin/env bash
# The local gate: lint, the settings digest, and the hermetic tests (cfn-lint and cfn-guard on the
# template included). No AWS call, no network after uv sync.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --frozen --quiet
uv run ruff check .
python3 scripts/settings_digest.py --check
uv run pytest
