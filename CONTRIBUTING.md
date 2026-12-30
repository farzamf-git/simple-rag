# Contributing

You do not need an AWS account to contribute: the local checks use fakes and make no AWS call.

## 1. Set up

1. Fork the repository on GitHub and clone your fork.
2. Install Python 3.12 and [uv](https://docs.astral.sh/uv/).
3. Create a branch: `git switch -c my-change`.

## 2. Find the code

| You want to change | Look in |
|---|---|
| How a question is answered (Retrieve, then answer, citations) | `src/simple_rag/service.py` |
| The knowledge base or model adapters | `src/simple_rag/knowledge_base.py`, `src/simple_rag/llm.py` |
| Settings | `config/default.toml`, `src/simple_rag/settings.py` |
| Model arguments | `config/model_profiles/haiku-5-5.toml` |
| The prompt | `assets/prompts/answer/` (add a new version; keep the old one unchanged) |
| AWS resources | `infra/simple-rag.yaml` and `infra/parameters/` |
| Gateway settings (platform path, see [docs/AIGP.md](docs/AIGP.md)) | `settings/`, then run `python3 scripts/settings_digest.py` |

Test doubles live in `tests/support/`.

## 3. Check and open a pull request

1. Run `./scripts/check.sh`. Every test must pass.
2. Use synthetic data only. Never commit account IDs, ARNs, credentials or real documents.
3. Open a pull request against `main` and say what you changed and why.
