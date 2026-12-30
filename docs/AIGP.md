# simple-rag on the aigp platform

This page explains how simple-rag runs as a governed use case on the
[aigp platform](https://github.com/farzamf-git/aigp-platform). The [README](../README.md) covers the agent on
its own. [ONBOARDING.md](ONBOARDING.md) has every Console step, field and value.

New kits for aigp start from [aigp-kit-template](https://github.com/farzamf-git/aigp-kit-template). simple-rag
is a worked example of such a kit.

<img src="assets/how-simple-rag-works-in-aigp.png" width="100%" alt="How simple-rag works in aigp: caller, shared Gateway, AgentCore Runtime, knowledge base and model, outcomes, and Console onboarding">

## What aigp adds

On its own, simple-rag accepts SigV4 calls and calls Bedrock directly. In aigp, the shared aigp Gateway sits in
front of the agent and in front of the model:

- **Who may call the agent.** A caller needs a Cognito machine token from the shared pool. The Runtime accepts only
  the Gateway runtime client's token, and only traffic from the allowed Gateways, so no caller skips the
  Gateway's policies and rate limits.
- **What the agent may do.** Cedar policies on the Gateway decide each call. The default is deny.
- **Which model it may use, and how much.** The agent calls the model through a Gateway model route, under the
  use case's `max_tokens` cap, guardrail policies and rate limits.
- **Who approves a change.** Every change goes through Build, Control and Execute, with its own approval and audit.
- **What it costs and what was blocked.** The Execute dashboards show the use case's usage, cost and blocked
  requests.

The kit needs no aigp SDK package. aigp drives it through the template, its parameters and the files under
`settings/`.

## How a question flows in aigp

1. The caller sends `POST /simple-rag-agent/invocations` to the shared Gateway with a Cognito machine token.
2. The Gateway checks the token, the rate limit and the Cedar permit. Then it calls the Runtime with the Gateway
   runtime client's token.
3. The agent calls Retrieve on the knowledge base, as in the README.
4. The model call goes through the hub model route (a Gateway inference target, stack parameter
   `ModelRouteTarget`) as the use case's caller client. The agent calls InvokeModel on `<Gateway URL>/inference`
   with a Token Vault M2M token (`GatewayCallerProvider`). The model is `<ModelRouteTarget>/<ModelRouteModelArn>`,
   both filled by aigp's deploy. The kit holds no ARN.
5. The Runtime role has no `bedrock:InvokeModel` in this mode. The agent cannot call Bedrock around the Gateway.

### When the Gateway refuses the model call

A 403 comes back as `{"outcome": "...", "policy": ..., "answer": null, "citations": []}` plus one JSON log line
(outcome, policy_id, trace_id, http_status):

| Outcome | Meaning |
|---|---|
| `blocked` | A named Cedar policy denied the call (for example a `max_tokens` or guardrail policy). `policy` names it |
| `guard_error` | A guardrail policy could not be evaluated |
| `default_deny` | No policy permits the call (for example before the settings run) |
| `refused` | Any other 403 |

Any other refusal (a throttle, for example) comes back as `{"error": "model_call_refused", "status", "detail"}`,
verbatim.

## Policies on the Gateway

- **Cedar permit and default deny.** The Gateway target `simple-rag-agent` is created by the stack. It is closed
  until Execute runs the settings artifact, which adds the use case's Cedar permit. Before that, the Gateway lets
  no traffic through (default deny).
- **max_tokens.** The use case asks for `max_tokens` 1024. The route's cap is 4096. The Cedar forbid applies
  cap = min(use case, route) to every model call.
- **Guardrails.** Guardrail policies on the Gateway check model calls. A block shows as `blocked` with the
  policy's name, an evaluation failure as `guard_error`.
- **Rate limits.** 60 requests per minute per caller client. The rate limit dimension is
  `$.context.jwt.client_id`.

## The Gateway model route

The hub owns model routes: the routes stack holds each route's application inference profile and its Gateway
inference target. simple-rag uses `route:r-aaf2504534` (`us.anthropic.claude-haiku-5-5`, max 4096 tokens per
call, target `aigp-route-r-aaf2504534`).

aigp's deploy fills `ModelRouteTarget`, `ModelRouteModelArn` and `GatewayCallerProvider`, so
`infra/parameters/demo.json` carries none of them. With `GatewayCallerProvider` set and either route value
empty, the stack refuses to deploy. The agent never falls back to a direct call.

## The swappable Gateway

aigp also fills `GatewayRecordParameter` (the SSM name of aigp's Gateway record) and `AllowedGatewayIds` (1 to
10 comma-separated Gateway IDs the Runtime accepts; empty means `GatewayId`).

With `GatewayRecordParameter` set, the agent reads the Gateway URL from that record at its first answer, caches
it for 300 s and reads it again once on a 401, 404 or connection error. It retries once, only when the URL
changed. A missing, unreadable or invalid record fails the call (`gateway_record_invalid`). There is no
fallback. The fakes test this logic. A live Gateway swap is the proof.

## The aigp tags and why they are required

Every resource in the stack carries these tags:

| Tag | Value |
|---|---|
| `aigp:project` | `AIGP` |
| `aigp:owner` | `build` |
| `aigp:managed-by` | `cloudformation` |
| `aigp:capability` | `use-case` |
| `aigp:component` | the part, for example `runtime`, `knowledge-base` or `use-case-key` |
| `aigp:environment` | `AigpEnvironment` (`demo`) |
| `aigp:stage` | `AigpStage` (`prod`: the demo environment acts as Prod) |
| `aigp:use-case-ref` | `UseCaseRef` (`use-case:simple-rag`) |

aigp needs them for three reasons:

1. **Approval.** Control's checks refuse a template whose taggable resources miss a required tag (aigp's tag
   policy), and the `observability` check needs the use-case tag on the log and trace delivery.
2. **Access.** aigp's platform roles describe a use case's KMS key only by `aigp:component` = `use-case-key` and
   the use-case tag.
3. **Cost.** Billed cost per use case in Cost Explorer comes from the `aigp:use-case-ref` tag.

## Guard rules

The template must pass `infra/guard/simple-rag.guard` and aigp-platform's common guard rules. The common rules
are not committed here. To run the guard tests, in an aigp-platform checkout run:

```sh
python -m apps.console.infra.tools.use_case_kit platform-guard --kit-dir <path to this checkout>
```

It writes `infra/guard/platform/common.guard` (gitignored). Then install cfn-guard and run `./scripts/check.sh`.
Every test must pass, none skipped. This is the UAT you tick in Build.

## settings/ and the settings digest

| File | What it is |
|---|---|
| `settings/builder-input.json` | What the build needs from the Gateway: target, model, model route, `max_tokens`, rate limits, caller client. You type these values into Build > define build |
| `settings/gateway-target.json` | The Gateway target (an AgentCore Runtime HTTP target with OAuth through the Gateway runtime client) |
| `settings/agent-openapi.yaml` | The agent's API schema, inlined into the target |
| `settings/settings-change.example.json` | What the Console should render from the builder input, for reference |

The example artifact's `digest` is SHA-256 of its canonical JSON without the digest field. The Console renderer
fills the `${GatewayArn}` and `${OwnerClientId}` placeholders and recomputes it, so the approved digest differs
from the example's. After any change under `settings/`, run `python3 scripts/settings_digest.py`.
`check.sh` runs it with `--check` and fails on a stale file.

## Onboarding: Build, Control, Execute

[ONBOARDING.md](ONBOARDING.md) has every field and value. In short:

1. **Build > New use case**: register `simple-rag` with this repo and commit. Create the caller client with the
   Cognito command the form prints.
2. **Control**: approve the use-case record.
3. **Build > define build**: the template, `infra/parameters/demo.json` (aigp fills the `{{...}}` values at
   deploy), the code zip, the documents and what the build needs from the Gateway. Submit.
4. **Control**: read the checks and approve both artifacts.
5. **Execute > Onboarding**: deploy the stack, apply the settings (rate limits and the Cedar permit), ask the
   agent a question, check it's live.

To hand the kit to Build from S3 instead of the form, run `./scripts/build_package.sh --upload
s3://<bucket>/<prefix>` from a clean checkout (AWS credentials needed). It uploads
`<prefix>/simple-rag/<commit>/` with the template, `parameters/demo.json`, the zip, `docs/*.md` and, last,
`manifest.json` with each file's sha256. In Build > New build, choose From S3 and enter that folder. The Console
refuses a missing file or a digest that differs.

## New generations and Retire

Every change (code, prompt, model, template or Gateway settings) is a new generation: a new use-case ID that goes
through Build, Control and Execute again with its own approval, controls, audit and cost. On the Build page, the
use case's row has **New generation**, which opens New build filled in from the current generation. Change what
you need, set the new commit, and repeat the onboarding steps.

When the new generation is live, choose **Retire** on the older one. The Console deletes its stack and keeps its
record and audit. The template's `DeletionPolicy` decides what stays: the use-case KMS key is retained.

## Remove the use case

In an aigp-platform checkout, run:

```sh
python -m apps.console.infra.tools.aigp_deploy delete-use-case --use-case use-case:simple-rag --environment demo
```

It deletes the stack and what it retains (it schedules the KMS key's deletion), the caller client, the policies
and rate entries and the Console records. It keeps the audit chain. The onboarding can then run again.

## Execute dashboards and blocked requests

After the deploy, the Execute Dashboard shows the use case next to the others:

- **Overview**: deployments needing attention, requests yesterday, estimated cost yesterday and blocked requests
  in 24 h, then one card per section.
- **Cost**: an estimate at list price per use case. Cost may show "cost pending" for 24 h after the deploy. With
  a monthly budget set, the platform pauses the use case when it goes over until Control resumes it.
- **Blocked requests**: guardrail, `max_tokens` cap, tool, model access (default deny) and request size blocks per
  use case, and the latest blocked requests with the caller. These are the Gateway's side of the 403 outcomes
  above.
- **Controls in action**: Pause, Drain and Disable tool per use case (each a Cedar forbid), and roll back to an
  earlier approved settings artifact.

## Design choices

1. **Direct code deployment** (an S3 zip, `PYTHON_3_12`) instead of a container image, so no ECR repository. The
   zip lives in the Console's Build bundle. The stack pins its exact S3 version, so one deploy is enough.
2. **One use-case KMS key** in the stack (knowledge base and logs), retained. Demo mode sets no permissions
   boundary, and the knowledge base is a managed one.
3. **The Gateway target is in the stack** (`GatewayTarget`), so the template digest covers it and the stack
   deletion removes it. Cedar default deny keeps it closed until the settings run.
4. **Stack name** `aigp-demo-simple-rag-agent`.
