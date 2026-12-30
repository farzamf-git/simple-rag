# simple-rag

A small retrieval-augmented generation (RAG) agent kit for AWS. One Strands agent on Amazon Bedrock AgentCore
Runtime answers questions from one Amazon Bedrock managed knowledge base, with `[n]` citations. One
CloudFormation stack creates everything it needs.

To run it as a governed use case on the aigp platform, see [docs/AIGP.md](docs/AIGP.md).

Licensed under [Apache 2.0](LICENSE); see [NOTICE](NOTICE).

<img src="docs/assets/how-simple-rag-works.png" width="100%" alt="How simple-rag works: caller, AgentCore Runtime, knowledge base and Bedrock model, and the four outcomes">

The agent has no tools and no memory. Every question is answered on its own.

## Start here

| You want to | Go to |
|---|---|
| Run the checks on your machine (no AWS account) | [Install and run the local checks](#install-and-run-the-local-checks) |
| Deploy it to your own AWS account | [Deploy it standalone](#deploy-it-standalone) |
| Change it later | [Change something](#change-something) |
| Remove it | [Tear down](#tear-down) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) |

## Prerequisites

- macOS or Linux, with git, Python 3.12, [uv](https://docs.astral.sh/uv/), `zip` and `openssl`.
- Optional: [cfn-guard](https://github.com/aws-cloudformation/cloudformation-guard) 3.x for the guard tests.
- To deploy: an AWS account and the AWS CLI v2, in a Region where AgentCore Runtime, Bedrock managed knowledge
  bases and the model `us.anthropic.claude-haiku-5-5` are available. All Python dependencies come from PyPI.

## Install and run the local checks

```sh
git clone https://github.com/farzamf-git/simple-rag.git
cd simple-rag
./scripts/check.sh
```

`check.sh` runs `uv sync --frozen`, ruff, the settings digest check and the pytest suite: the agent flow against
fakes, settings and prompt validation, cfn-lint on the template, and the guard rules. It makes no AWS call.

Seven guard tests need cfn-guard and a platform rules file at `infra/guard/platform/common.guard`. The file is
not committed (it is gitignored). Without it the tests skip and the summary says so.
[docs/AIGP.md](docs/AIGP.md#guard-rules) says where the file comes from.

Build the Runtime code zip (arm64 Linux wheels for Python 3.12, about 41 MB):

```sh
./scripts/build_package.sh
```

It writes `build/simple-rag.zip` and prints its SHA-256. It makes no AWS call.

A green local run is not proof that the deployed agent works. The tests use fakes for Bedrock and the knowledge
base. The proof is a live call to the deployed agent.

## How a question flows

1. The caller sends `{"prompt": "..."}` (1 to 1000 characters) to the Runtime's `POST /invocations`.
2. The agent calls Retrieve on the knowledge base (5 chunks).
3. No chunks: outcome `no_sources`, and the model is not called.
4. Otherwise a Strands agent (no tools, `max_tokens` 1024) answers from the chunks.
5. Deterministic code reads the `[n]` citations. A citation that names no chunk is dropped and listed in
   `dropped_citations`. An answer with no valid citation is withheld (`uncited`).
6. The model's `NOT_IN_SOURCES` reply becomes `not_in_sources`. A good answer is `answered`.

In standalone mode the agent calls Bedrock directly through one cross-Region inference profile (`ModelId`).
The Runtime role may invoke only that profile. The reply also names the `prompt_version` and `model_id` that
produced it.

## Deploy it standalone

Standalone mode uses `infra/parameters/standalone.json`: `AuthMode` `IAM`, so the Runtime accepts only
SigV4-signed calls from IAM principals in your account. There is no gateway, no identity pool and no
permissions boundary.

**Standalone mode is not yet tested in a live deploy.** The template passes cfn-lint and the guard rules, and
the agent code is tested against fakes. Expect to debug the first deploy.

1. Create an S3 bucket in your account and Region, with versioning on. The stack reads the code zip and the
   documents from it.
2. Build and upload the code zip, and note the `VersionId` the upload prints:

   ```sh
   ./scripts/build_package.sh
   aws s3api put-object --bucket <bucket> --key code/simple-rag.zip --body build/simple-rag.zip
   ```

3. Upload the documents (the three synthetic samples, or your own):

   ```sh
   aws s3 cp samples/docs/ s3://<bucket>/documents/ --recursive --exclude README.md
   ```

4. In `infra/parameters/standalone.json`, replace `REPLACE_WITH_bundle_bucket` with the bucket name and
   `REPLACE_WITH_code_version` with the `VersionId`.
5. Create the stack:

   ```sh
   aws cloudformation create-stack --stack-name simple-rag-standalone \
     --template-body file://infra/simple-rag.yaml \
     --parameters file://infra/parameters/standalone.json \
     --capabilities CAPABILITY_IAM
   aws cloudformation wait stack-create-complete --stack-name simple-rag-standalone
   ```

   The stack starts the knowledge base ingestion itself and waits for it. The managed knowledge base takes
   about 17 minutes.
6. Read the `RuntimeArn` output and ask a question:

   ```sh
   aws bedrock-agentcore invoke-agent-runtime --agent-runtime-arn <RuntimeArn> \
     --payload '{"prompt": "When does the Harbour Lane office open?"}' \
     --cli-binary-format raw-in-base64-out answer.json
   cat answer.json
   ```

   With the sample documents, expect `"outcome": "answered"`, 08:00 with `[1]`, and a citation whose `uri` ends
   in `office-hours.md`.

## What is in the repo

| Path | What it is |
|---|---|
| `main.py` | AgentCore Runtime entrypoint (HTTP protocol). Payload `{"prompt": "..."}` (1 to 1000 characters) |
| `src/simple_rag/` | `service.py` (Retrieve, then answer), `knowledge_base.py` (Bedrock Retrieve), `llm.py` (Strands agent and the model paths), `settings.py`, `prompts.py`, `contracts.py`, `protocols.py`, `bootstrap.py` |
| `config/default.toml` | App settings. The knowledge base ID comes from the Runtime environment |
| `config/model_profiles/haiku-5-5.toml` | Every model argument: model ID, `max_tokens` 1024, retries, timeouts |
| `assets/prompts/answer/v1.toml` | The versioned prompt |
| `infra/simple-rag.yaml` | The CloudFormation template |
| `infra/parameters/` | `standalone.json` for your own account, `demo.json` for the platform path |
| `infra/guard/` | Guard rules the template passes |
| `settings/` | Gateway settings for the platform path ([docs/AIGP.md](docs/AIGP.md)); standalone does not use them |
| `scripts/` | `check.sh` (local checks), `build_package.sh` (code zip), `settings_digest.py` |
| `samples/docs/` | Three synthetic documents for the knowledge base |

## What the stack creates and costs

One stack creates: one KMS key (retained on stack delete), the managed knowledge base and its S3 data source,
one Lambda function that starts and waits for ingestion during deploy, the Runtime and its execution role, and
log and trace delivery to CloudWatch and X-Ray. The KMS key encrypts the knowledge base and the Runtime log
group. Every resource is tagged with the use case (`UseCaseRef`).

Nothing costs anything until it is deployed. After deploy:

| Item | What you pay for |
|---|---|
| AgentCore Runtime | Active CPU and memory per second while a request runs; nothing while idle |
| Bedrock model (`us.anthropic.claude-haiku-5-5`) | Input and output tokens per answer; output is capped at 1024 tokens |
| Managed knowledge base | Ingestion and retrieval as priced for Bedrock managed knowledge bases |
| KMS | One customer managed key (monthly key fee plus requests). The stack retains it; schedule its deletion when you tear down |
| S3 | A few MB of documents and one code zip of about 41 MB, with versioning on |
| Lambda, CloudWatch Logs, X-Ray | The ingestion function at deploy, logs (30 days by default) and traces |

This README lists no prices. Check [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) and
[AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) for the current rates.

## Change something

- Model arguments: edit the model profile. If you change `model_id`, change `ModelId` in both files under
  `infra/parameters/` too (a test checks they match).
- Prompt: add `assets/prompts/answer/v2.toml` and set `prompt_version = "v2"` in `config/default.toml`.
- Run `./scripts/check.sh`, rebuild the zip, upload it, and update the stack with the new `CodeVersionId`.

## Tear down

```sh
aws cloudformation describe-stacks --stack-name simple-rag-standalone \
  --query "Stacks[0].Outputs[?OutputKey=='UseCaseKeyArn'].OutputValue" --output text
aws cloudformation delete-stack --stack-name simple-rag-standalone
aws cloudformation wait stack-delete-complete --stack-name simple-rag-standalone
aws kms schedule-key-deletion --key-id <UseCaseKeyArn> --pending-window-in-days 7
```

Then empty and delete the bucket you created in step 1 if you no longer need it.

## Contribute and report security issues

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
