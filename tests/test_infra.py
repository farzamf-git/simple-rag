"""The use-case template, its parameters and the Builder's settings input agree with each other,
with the model profile and with the platform's C1 contract. cfn-lint runs always, cfn-guard
when it and the platform rules are present."""
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from cfnlint.api import ManualArgs, lint_file
from cfnlint.decode import decode

from tests.support.c1_contracts import SettingsChangeArtifact

TEMPLATE = "infra/simple-rag.yaml"
GUARDS = ("infra/guard/simple-rag.guard", "infra/guard/platform/common.guard")
ROOT = Path(__file__).resolve().parents[1]
# The platform rules are aigp-platform's (not committed here); without them the guard tests skip
# with this reason, so a skip is visible in the summary and never counts as a pass.
needs_guard = pytest.mark.skipif(
    shutil.which("cfn-guard") is None or not (ROOT / GUARDS[1]).is_file(),
    reason=f"needs cfn-guard and {GUARDS[1]} (aigp-platform: python -m "
    "apps.console.infra.tools.use_case_kit platform-guard --kit-dir <this checkout>)")


def template(root):
    data, matches = decode(str(root / TEMPLATE))
    assert not matches
    return data


def parameters(root, environment="demo"):
    rows = json.loads((root / f"infra/parameters/{environment}.json").read_text())
    return {row["ParameterKey"]: row["ParameterValue"] for row in rows}


# aigp's deploy fills these (its routes stack, the caller provider it names, the retention);
# demo never has them.
FILLED_BY_AIGP = {"demo": {"ModelRouteTarget", "ModelRouteModelArn", "GatewayCallerProvider",
                           "LogRetentionDays"},
                  "standalone": set()}


@pytest.mark.parametrize("environment", ["demo", "standalone"])
def test_parameters_file_names_every_template_parameter(root, environment):
    assert set(parameters(root, environment)) == (
        set(template(root)["Parameters"]) - FILLED_BY_AIGP[environment])


@pytest.mark.parametrize("environment", ["demo", "standalone"])
def test_parameter_model_is_the_profile_model(root, environment):
    defaults = tomllib.loads((root / "config/default.toml").read_text())
    profile = tomllib.loads(
        (root / f"config/model_profiles/{defaults['model_profile']}.toml").read_text())
    assert parameters(root, environment)["ModelId"] == profile["model_id"]


def test_demo_keeps_the_gateway_jwt_and_only_standalone_uses_iam(root):
    assert parameters(root)["AuthMode"] == "JWT"
    assert template(root)["Parameters"]["AuthMode"]["Default"] == "JWT"
    assert parameters(root, "standalone")["AuthMode"] == "IAM"


@pytest.mark.parametrize("environment", ["demo", "standalone"])
def test_environment_fits_the_runtime_name(root, environment):
    # AgentRuntimeName is simple_rag_<environment>: letters, digits and underscores only.
    declared = template(root)["Parameters"]["AigpEnvironment"]["AllowedPattern"]
    assert not re.fullmatch(declared, "demo-2")
    value = parameters(root, environment)["AigpEnvironment"]
    assert re.fullmatch(declared, value)
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", f"simple_rag_{value}")


def test_unfilled_parameters_cannot_deploy(root):
    declared = template(root)["Parameters"]
    for key, value in parameters(root).items():
        if value.startswith("REPLACE_WITH_"):
            assert not re.fullmatch(declared[key]["AllowedPattern"], value), key


def test_runtime_may_decrypt_the_knowledge_base_through_bedrock(root):
    # Live finding: Retrieve on the managed knowledge base needs kms:Decrypt for the Runtime role.
    statements = template(root)["Resources"]["RuntimeRole"]["Properties"]["Policies"][0][
        "PolicyDocument"]["Statement"]
    decrypt = next(s for s in statements if s.get("Sid") == "DecryptKnowledgeBase")
    assert decrypt["Action"] == "kms:Decrypt"
    assert decrypt["Condition"]["StringEquals"]["kms:ViaService"] == {
        "Fn::Sub": "bedrock.${AWS::Region}.${AWS::URLSuffix}"}


def test_cfn_lint_passes(root):
    findings = lint_file(root / TEMPLATE, config=ManualArgs())
    assert not findings, [str(finding) for finding in findings]


def guard(root, path):
    command = ["cfn-guard", "validate", "-d", str(path)]
    for rules in GUARDS:
        command += ["-r", str(root / rules)]
    return subprocess.run(command + ["--show-summary", "fail"], capture_output=True, text=True)


@needs_guard
def test_guard_rules_pass(root):
    result = guard(root, root / TEMPLATE)
    assert result.returncode == 0, result.stdout + result.stderr


@needs_guard
@pytest.mark.parametrize("old,new", [
    ("Action: bedrock:Retrieve", "Action: iam:CreateUser"),
    ("Action: bedrock:Retrieve", 'Action: "*"'),
    ("        - {Key: aigp:use-case-ref, Value: !Ref UseCaseRef}\n", ""),
    ("    Default: JWT\n", "    Default: IAM\n"),
    ("        - CustomJWTAuthorizer:", "        - CustomJWTAuthorizerX:"),
])
def test_guard_rules_catch_a_broken_template(root, tmp_path, old, new):
    text = (root / TEMPLATE).read_text()
    assert old in text
    broken = tmp_path / "broken.yaml"
    broken.write_text(text.replace(old, new, 1))
    assert guard(root, broken).returncode != 0


def test_settings_example_matches_the_c1_contract_and_its_digest(root):
    artifact = SettingsChangeArtifact.model_validate_json(
        (root / "settings/settings-change.example.json").read_text())
    target = json.loads((root / "settings/gateway-target.json").read_text())
    assert artifact.gateway_target.name == target["name"]
    action = f'AgentCore::Action::"{target["name"]}___POST:/invocations"'
    assert all(action in policy.definition for policy in artifact.cedar_policies)
    result = subprocess.run([sys.executable, str(root / "scripts/settings_digest.py"), "--check"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


@needs_guard
def test_guard_rules_catch_a_runtime_without_trace_delivery(root, tmp_path):
    broken = tmp_path / "broken.yaml"
    text = (root / TEMPLATE).read_text()
    broken.write_text(text.replace("DeliveryDestinationType: XRAY", "DeliveryDestinationType: S3"))
    assert "runtime_delivers_logs_and_traces" in guard(root, broken).stdout


def test_the_stack_owns_its_gateway_target_with_the_settings_schema(root):
    """The target is in the approved template (deleted with the stack); its inline OpenAPI is the
    settings file's."""
    target = template(root)["Resources"]["GatewayTarget"]["Properties"]
    runtime = target["TargetConfiguration"]["Http"]["AgentcoreRuntime"]
    assert target["Name"] == json.loads((root / "settings/gateway-target.json").read_text())["name"]
    schema = (root / "settings/agent-openapi.yaml").read_text()
    assert runtime["Schema"]["Source"]["InlinePayload"] == schema
    credentials = target["CredentialProviderConfigurations"][0]
    assert credentials["CredentialProviderType"] == "OAUTH"


def test_demo_parameters_name_only_the_values_aigp_fills_at_deploy(root):
    """Execute > Deploy approved stack fills these from the approval, the bundle and the
    platform."""
    known = {"{{environment}}", "{{gateway_id}}", "{{registry_arn}}", "{{user_pool_id}}",
             "{{bundle_bucket}}", "{{bundle_code_key}}", "{{bundle_code_version}}",
             "{{bundle_documents_prefix}}",
             "{{permissions_boundary}}", "{{gateway_record}}", "{{allowed_gateway_ids}}"}
    for key, value in parameters(root).items():
        for name in re.findall(r"\{\{[^}]*\}\}", value):
            assert name in known or name.startswith("{{identity:"), (key, name)


def test_the_stack_owns_its_registry_record_tagged_with_the_use_case(root):
    """aigp's registry-record row reads the stack's own record; deleting the stack removes it."""
    record = template(root)["Resources"]["RegistryRecord"]
    assert record["Type"] == "AWS::AgentRegistry::RegistryRecord"
    assert record["Condition"] == "HasRegistry"
    tags = {item["Key"]: item["Value"] for item in record["Properties"]["Tags"]}
    assert tags["aigp:use-case-ref"] == {"Ref": "UseCaseRef"}


def test_the_gateway_record_is_read_only_from_its_own_parameter_and_ids_cap_at_ten(root):
    """aigp's swappable Gateway: ssm:GetParameter on exactly the record; 1 to 10 allowed IDs."""
    data = template(root)
    declared = data["Parameters"]
    assert declared["GatewayRecordParameter"]["Default"] == ""
    assert declared["AllowedGatewayIds"]["Default"] == ""  # empty: GatewayId only, as before
    pattern = declared["AllowedGatewayIds"]["AllowedPattern"]
    assert re.fullmatch(pattern, ",".join(f"gw-{i}" for i in range(10)))
    assert not re.fullmatch(pattern, ",".join(f"gw-{i}" for i in range(11)))
    statements = data["Resources"]["RuntimeRole"]["Properties"]["Policies"][0][
        "PolicyDocument"]["Statement"]
    condition, statement, _ = next(
        s["Fn::If"] for s in statements if "Fn::If" in s and s["Fn::If"][1].get(
            "Sid") == "ReadGatewayRecord")
    assert (condition, statement["Action"]) == ("UseGatewayRecord", "ssm:GetParameter")
    assert statement["Resource"] == {"Fn::Sub": "arn:${AWS::Partition}:ssm:${AWS::Region}:"
                                     "${AWS::AccountId}:parameter${GatewayRecordParameter}"}
    runtime = data["Resources"]["Runtime"]["Properties"]
    assert runtime["EnvironmentVariables"]["AIGP_GATEWAY_RECORD"] == {
        "Fn::If": ["UseGatewayRecord", {"Ref": "GatewayRecordParameter"}, ""]}
    hosting = runtime["AuthorizerConfiguration"]["Fn::If"][1]["CustomJWTAuthorizer"][
        "AllowedWorkloadConfiguration"]["HostingEnvironments"]
    assert len(hosting) == 10
