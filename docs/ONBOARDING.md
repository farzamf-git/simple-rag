# Onboard simple-rag through the aigp Console

This is the path from this repo to a live agent behind the shared aigp Gateway, in the `demo` environment.
It needs a deployed [aigp platform](https://github.com/farzamf-git/aigp-platform) (Console, shared Gateway
and identity) in your AWS account.
You play each persona in turn: Builder, Controller, owner, Executor. Demo mode allows one person to prepare and
approve.

Time: about 60 to 90 minutes the first time. Most of it is CloudFormation and knowledge base ingestion.

[AIGP.md](AIGP.md) explains how simple-rag works inside aigp: the Gateway, the policies, the tags and the
dashboards. This page is the step-by-step.

Every step runs in the Console. The only commands outside it are the ones the Console prints: the owner's
Cognito command on Build > New use case and the executor's commands on Execute > Onboarding.

## Names used everywhere

| What | Value |
|---|---|
| Use case | `use-case:simple-rag` (ID `simple-rag`, application `application:simple-rag`) |
| Environment | `demo` |
| Stack | `aigp-demo-simple-rag-agent` |
| Tag on every resource | `aigp:use-case-ref` = `use-case:simple-rag` |
| Gateway target | `simple-rag-agent` (an AgentCore Runtime HTTP target) |
| Model route | `route:r-aaf2504534`: hub Gateway inference target `aigp-route-r-aaf2504534`, `us.anthropic.claude-haiku-5-5`, max 4096 tokens per call |
| Caller client | `simple-rag-demo-caller` (Cognito, client credentials) |

## Which file goes where

| Step | Console field | File |
|---|---|---|
| 2 | New use case > Kit repository and Kit commit | this repo's `.git` URL and the commit SHA |
| 4 | Define build > CloudFormation template | `infra/simple-rag.yaml` |
| 4 | Define build > Stack parameters | `infra/parameters/demo.json` (the `{{...}}` values are filled at deploy) |
| 4 | Define build > Code zip and Documents | `build/simple-rag.zip` and `samples/docs/*.md` |
| 4 | Define build > What the build needs | `settings/builder-input.json` (values) |
| 4 | Reference only | `settings/settings-change.example.json`: what the Console should render |

## 1. Run the local checks (Builder, 2 minutes)

```sh
git clone https://github.com/farzamf-git/simple-rag.git && cd simple-rag
./scripts/check.sh
```

Every test must pass, with none skipped: write `infra/guard/platform/common.guard` first with aigp-platform's
`python -m apps.console.infra.tools.use_case_kit platform-guard --kit-dir <this checkout>` (run in the aigp-platform
checkout), and install cfn-guard. This is the UAT you tick in step 4: the agent flow against fakes, the template against
cfn-lint and the guard rules. No live UAT is possible before the Executor deploys.

## 2. Build > New use case (Builder and owner, 10 minutes)

1. Open **Build**, choose **New build**, set **Name** `simple-rag` and **Owner** `owner:<you>`.
2. In **Use case**, choose **New use case** and fill in the form:

| Field | Value |
|---|---|
| Use case ID | `simple-rag` |
| Data classification | `classification:internal` (or your classification) |
| Kit repository | `https://github.com/farzamf-git/simple-rag.git` |
| Kit commit | the 40-character SHA of the commit you onboard |
| Kit path | `.` |
| Settings generator | `simple-rag` |
| Runtime target | `kit:simplerag/main.py` |
| Environment | `demo` |
| Group granted | the Builder, Controller and Executor groups, comma separated (`console-builder, console-admin, console-operator`) |
| Reason | `Onboard simple-rag` |

3. The form prints the Cognito command for the Gateway caller client (`simple-rag-demo-caller`, client credentials,
   the Gateway caller scope). The owner runs it once; it prints the client ID. Keep the client secret out of files
   and chat (it never needs to leave Cognito).
4. Paste the client ID into **Gateway client ID** and choose **Create use case**. The Console checks the client
   (it exists in the shared pool, client credentials only, with the Gateway caller scope) before it saves the draft.

## 3. Control > Candidate reviews > Use-case records (Controller, 2 minutes)

Approve the pending `use-case:simple-rag` record. Its groups then hold the use case.

## 4. Build > define build (Builder, 10 minutes)

1. Select **Use case** `simple-rag`.
2. Under **CloudFormation artifact**: **Stack name** `aigp-demo-simple-rag-agent`, **CloudFormation template**
   `infra/simple-rag.yaml`, **Stack parameters** `infra/parameters/demo.json`, **Code zip** `build/simple-rag.zip`
   (from `./scripts/build_package.sh`, run at the Kit commit: a zip from an older commit has no Gateway model
   path and calls Bedrock directly, which the Runtime role refuses), **Documents** the files in `samples/docs/` (not README.md).
3. Under **What the build needs**: **Tools** `simple-rag-agent___POST:/invocations`, **Models**
   `us.anthropic.claude-haiku-5-5`, **Target** `target:simple-rag-agent`, **max_tokens** `1024`, **RPM** `60`,
   **TPM** `100000`.
   **Model route**: pick `route:r-aaf2504534` when the hub list shows it. Before the first onboarding it is not
   there: choose **New route** with model `us.anthropic.claude-haiku-5-5` and max tokens `4096`. aigp names it
   `aigp-route-r-aaf2504534`. aigp's deploy fills the route and caller
   parameters, so `infra/parameters/demo.json` carries none of them, and fills its `{{...}}` values
   ([AIGP.md](AIGP.md#the-gateway-model-route)).
4. Open **Rendered Cedar** and choose **Check needs against the controls**. Expect no conflict.
5. Tick **UAT passed** and choose **Submit both artifacts**. The code zip and the documents upload to the
   Console's bundle bucket; the candidate pins the code's exact S3 version.

## 5. Control > Candidate reviews > Native candidates (Controller, 10 minutes)

1. Select `use-case:simple-rag`. Read the check rows of both artifacts. `observability` must pass.
2. Read the agent panel (advisory only), give a reason and choose **Approve both artifacts**. A new route shows as `new`: approving the candidate
   approves the route too.

## 6. Execute > Onboarding (Executor, 30 minutes, clicks only)

1. **Deploy approved stack**: Execute first adds a new route to the hub routes stack. Then **Create change set**, read the changes, **Execute change set**. One deploy creates
   the key, the knowledge base (and its ingestion, inside the stack), the Runtime, its log and trace delivery, the
   Gateway target and the registry record. The managed knowledge base takes about 17 minutes.
2. **Run settings artifact**: the rate limits and the Cedar permit, read back. Before this the Gateway lets no
   traffic through to simple-rag (default deny).
3. **Ask the agent** "When does the Harbour Lane office open?". Expected: `"outcome": "answered"`, 08:00 with
   `[1]`, and a citation whose `uri` ends in `office-hours.md`.
4. **Check it's live (native)**: every row must pass; cost may show "cost pending" for 24 h after the deploy.

## Change it or remove it

- A change is a new generation, and **Retire** removes an older one: see
  [AIGP.md](AIGP.md#new-generations-and-retire). Repeat steps 2 to 6 for the new generation.
- To remove the use case, see [AIGP.md](AIGP.md#remove-the-use-case). The journey can then run again from step 2.
