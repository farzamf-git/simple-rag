#!/usr/bin/env bash
# Build the AgentCore Runtime direct-code zip: arm64 Linux wheels for Python 3.12, plus main.py,
# src/simple_rag, config/ and assets/ at the zip root. Prints the zip's SHA-256 (base64, the form
# S3 returns as ChecksumSHA256). Makes no AWS call unless --upload is given.
# --upload s3://<bucket>/<prefix>: also uploads the kit folder <prefix>/simple-rag/<commit>/ (template,
# parameters/demo.json, the zip, docs/*.md and manifest.json with each file's sha256) for Build > From S3.
set -euo pipefail
cd "$(dirname "$0")/.."
upload=""
if [[ "${1:-}" == "--upload" ]]; then
  upload="${2:?--upload needs s3://<bucket>/<prefix>}"
  [[ "$upload" == s3://*/* ]] || { echo "--upload needs s3://<bucket>/<prefix>" >&2; exit 2; }
  git diff --quiet HEAD || { echo "--upload needs a clean checkout: the folder is named by the commit" >&2; exit 2; }
elif [[ $# -gt 0 ]]; then
  echo "usage: $0 [--upload s3://<bucket>/<prefix>]" >&2; exit 2
fi
rm -rf build/package build/simple-rag.zip
mkdir -p build/package
uv export --frozen --no-dev --no-hashes --no-emit-project -o build/requirements.txt >/dev/null
uv pip install --quiet --python-platform aarch64-manylinux2014 --python-version 3.12 \
  --target build/package --only-binary=:all: -r build/requirements.txt
cp main.py build/package/
cp -R src/simple_rag config assets build/package/
find build/package -name __pycache__ -type d -prune -exec rm -rf {} +
find build/package -type d -exec chmod 755 {} +
find build/package -type f -exec chmod 644 {} +
chmod 755 build/package/bin/*
(cd build/package && zip -qr -X ../simple-rag.zip .)
echo "build/simple-rag.zip $(du -h build/simple-rag.zip | cut -f1)"
echo "sha256 (base64): $(openssl dgst -sha256 -binary build/simple-rag.zip | base64)"

[[ -z "$upload" ]] && exit 0
commit="$(git rev-parse HEAD)"
dest="${upload%/}/simple-rag/${commit}"
rm -rf build/kit && mkdir -p build/kit/parameters build/kit/docs
cp infra/simple-rag.yaml build/kit/
cp infra/parameters/demo.json build/kit/parameters/
cp build/simple-rag.zip build/kit/
find samples/docs -name '*.md' ! -name README.md -exec cp {} build/kit/docs/ \;
(cd build/kit && python3 - "$commit" <<'PY'
import hashlib, json, pathlib, sys
files = sorted(str(p) for p in pathlib.Path(".").rglob("*") if p.is_file())
json.dump({"schema_version": "aigp.kit-manifest.v1", "kit": "simple-rag", "commit": sys.argv[1],
           "files": [{"path": f, "sha256": hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest()} for f in files]},
          open("manifest.json", "w"), indent=2)
PY
)
# The manifest goes last: a folder without one is incomplete and the Console refuses it.
aws s3 cp --recursive --exclude manifest.json build/kit "${dest}/"
aws s3 cp build/kit/manifest.json "${dest}/manifest.json"
echo "kit folder: ${dest}/"
