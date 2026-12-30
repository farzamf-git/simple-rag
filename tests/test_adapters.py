import importlib

import boto3
import pytest

from simple_rag.bootstrap import build_service
from simple_rag.knowledge_base import KnowledgeBaseRetriever
from simple_rag.llm import StrandsAnswerer
from simple_rag.settings import load_model_profile, load_settings
from tests.support.fakes import FakeAgentRuntimeClient

RESPONSE = {
    "retrievalResults": [
        {
            "content": {"text": " first chunk "},
            "location": {"type": "S3", "s3Location": {"uri": "s3://b/published/a.md"}},
            "score": 0.71,
        },
        {"content": {"text": ""}},
        {"content": {"text": "second"}, "location": {"type": "CUSTOM"}},
    ]
}


def test_retriever_maps_results_and_sends_the_configured_count(root, env):
    settings = load_settings(root, env)
    client = FakeAgentRuntimeClient(RESPONSE)
    sources = KnowledgeBaseRetriever(settings.retrieval, lambda: client).retrieve("q?")
    assert [(s.number, s.text, s.uri, s.score) for s in sources] == [
        (1, "first chunk", "s3://b/published/a.md", 0.71),
        (2, "second", None, None),
    ]
    request = client.requests[0]
    assert request["knowledgeBaseId"] == "KB12345678"
    assert request["retrievalConfiguration"]["managedSearchConfiguration"]["numberOfResults"] == 5


@pytest.fixture
def no_clients(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an AWS client was created")

    monkeypatch.setattr(boto3, "client", refuse)
    monkeypatch.setattr(boto3.session.Session, "client", refuse)


def test_building_the_service_and_importing_main_make_no_client(root, env, monkeypatch, no_clients):
    build_service(root, env)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    main = importlib.import_module("main")
    assert main.invoke({"prompt": ""})["error"] == "invalid_request"


def test_gateway_mode_never_builds_a_bedrock_model(root, env, monkeypatch):
    """aigp: with the stack's Gateway variables set, the answer path is the route only (the
    Runtime role has no InvokeModel; live 24 Dec: a zip without this path called Bedrock)."""
    import strands.models

    from simple_rag.llm import GatewayAnswerer

    def refuse(*_args, **_kwargs):
        raise AssertionError("Gateway mode built a BedrockModel")

    monkeypatch.setattr(strands.models, "BedrockModel", refuse)
    service = build_service(root, {
        **env,
        "SIMPLE_RAG_GATEWAY_URL": "https://gw.gateway.bedrock-agentcore.us-west-2.amazonaws.com",
        "SIMPLE_RAG_GATEWAY_PROVIDER": "simple-rag-demo-caller",
        "SIMPLE_RAG_GATEWAY_MODEL_TARGET": "aigp-route-r-aaf2504534",
        "SIMPLE_RAG_GATEWAY_MODEL":
            "arn:aws:bedrock:us-west-2:111111111111:application-inference-profile/abc",
    })
    answerer = service._answerer
    assert isinstance(answerer, GatewayAnswerer)
    urls = []
    answerer._token = lambda: "t"
    answerer._post = lambda url, *_: (urls.append(url), (200, '{"content": []}'))[1]
    answerer.answer("system", "turn", 512)
    assert urls == [
        "https://gw.gateway.bedrock-agentcore.us-west-2.amazonaws.com/inference/model/"
        "aigp-route-r-aaf2504534%2Farn%3Aaws%3Abedrock%3Aus-west-2%3A111111111111%3A"
        "application-inference-profile%2Fabc/invoke"
    ]


def test_strands_model_gets_every_profile_argument(root, env):
    settings = load_settings(root, env)
    profile = load_model_profile(root, settings.model_profile)
    config = StrandsAnswerer(profile, settings.aws_region)._bedrock_model().get_config()
    assert config["model_id"] == profile.model_id
    assert config["max_tokens"] == profile.max_tokens
    assert "temperature" not in config  # the model rejects it (live finding, 22 Dec)


def test_the_gateway_answerer_calls_the_inference_target_as_the_caller_client_and_surfaces_a_deny():
    """aigp: one InvokeModel through the Gateway with the Token Vault token; a Cedar deny comes
    back verbatim."""
    from simple_rag.llm import GatewayAnswerer, ModelCallRefused
    from simple_rag.settings import GatewaySettings, ModelProfile

    profile = ModelProfile(
        model_id="us.anthropic.claude-haiku-5-5",
        max_tokens=1024,
        max_attempts=3,
        connect_timeout_seconds=5,
        read_timeout_seconds=60,
    )
    gateway = GatewaySettings(
        url="https://gw.gateway.bedrock-agentcore.us-west-2.amazonaws.com",
        provider="simple-rag-demo-caller",
        model_target="aigp-route-r-aaf2504534",
        model="arn:aws:bedrock:us-west-2:111111111111:application-inference-profile/abc",
    )
    calls = []

    def post(url, body, token, timeout):
        calls.append((url, body["max_tokens"], token))
        return (
            (200, '{"content": [{"type": "text", "text": "Opens at 08:00 [1]."}]}')
            if len(calls) == 1
            else (403, '{"message": "Denied by policy"}')
        )

    answerer = GatewayAnswerer(profile, gateway, token=lambda: "vault-token", post=post)
    assert answerer.answer("system", "turn") == "Opens at 08:00 [1]."
    url, max_tokens, token = calls[0]
    assert url.endswith(
        "/inference/model/aigp-route-r-aaf2504534%2Farn%3Aaws%3Abedrock%3Aus-west-2%3A111111111111"
        "%3Aapplication-inference-profile%2Fabc/invoke"
    ) and (max_tokens, token) == (1024, "vault-token")
    with pytest.raises(ModelCallRefused) as refused:
        answerer.answer("system", "turn", max_tokens=4096)
    assert (refused.value.status, calls[1][1]) == (403, 4096)



RECORD = "/aigp/demo/gateway-record"
OLD_URL = "https://old.gateway.bedrock-agentcore.us-west-2.amazonaws.com"
NEW_URL = "https://new.gateway.bedrock-agentcore.us-west-2.amazonaws.com"


def record(url):
    import json

    return json.dumps({
        "version": 2, "gateway_id": "new", "gateway_url": url,
        "gateway_arn": "arn:aws:bedrock-agentcore:us-west-2:111111111111:gateway/new",
        "policy_engine_id": "engine1",
        "policy_engine_arn":
            "arn:aws:bedrock-agentcore:us-west-2:111111111111:policy-engine/engine1",
        "previous_gateway_id": "old", "updated_at": "2026-12-29T03:00:00Z", "updated_by": "aigp",
    })


def record_answerer(ssm, replies, clock=lambda: 0.0):
    from simple_rag.llm import GatewayAnswerer, RecordUrlSource
    from simple_rag.settings import GatewaySettings, ModelProfile

    profile = ModelProfile(model_id="m", max_tokens=1024, max_attempts=3,
                           connect_timeout_seconds=5, read_timeout_seconds=60)
    gateway = GatewaySettings(record=RECORD, provider="p", model_target="aigp-route-r-1",
                              model="arn:aws:bedrock:us-west-2:111111111111:"
                                    "application-inference-profile/abc")
    urls = []

    def post(url, *_):
        urls.append(url.split("/inference")[0])
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    source = RecordUrlSource(RECORD, lambda: ssm, clock=clock)
    return GatewayAnswerer(profile, gateway, token=lambda: "t", post=post,
                           url_source=source), urls


OK = (200, '{"content": [{"type": "text", "text": "ok"}]}')


def test_the_record_url_is_read_at_the_first_answer_and_cached_for_300_seconds():
    from tests.support.fakes import FakeSsmClient

    now = [0.0]
    ssm = FakeSsmClient(record(OLD_URL), record(NEW_URL))
    answerer, urls = record_answerer(ssm, [OK, OK, OK], clock=lambda: now[0])
    assert ssm.names == []  # nothing read before the first answer
    answerer.answer("s", "t")
    now[0] = 299
    answerer.answer("s", "t")
    now[0] = 300
    answerer.answer("s", "t")
    assert (urls, ssm.names) == ([OLD_URL, OLD_URL, NEW_URL], [RECORD, RECORD])


@pytest.mark.parametrize("first", [(404, "gone"), (401, "bad pool"), "transport"])
def test_a_moved_gateway_is_re_read_once_and_retried_once_on_the_new_url(first):
    from simple_rag.llm import GatewayTransportFailed
    from tests.support.fakes import FakeSsmClient

    first = GatewayTransportFailed("refused") if first == "transport" else first
    ssm = FakeSsmClient(record(OLD_URL), record(NEW_URL))
    answerer, urls = record_answerer(ssm, [first, OK])
    assert answerer.answer("s", "t") == "ok"
    assert (urls, len(ssm.names)) == ([OLD_URL, NEW_URL], 2)


@pytest.mark.parametrize("status", [403, 429, 500, 503])
def test_a_deny_throttle_or_server_error_never_re_reads_the_record(status):
    from simple_rag.llm import ModelCallRefused
    from tests.support.fakes import FakeSsmClient

    ssm = FakeSsmClient(record(OLD_URL), record(NEW_URL))
    answerer, urls = record_answerer(ssm, [(status, "no")])
    with pytest.raises(ModelCallRefused):
        answerer.answer("s", "t")
    assert (urls, len(ssm.names)) == ([OLD_URL], 1)


def test_an_unchanged_url_is_not_retried():
    from simple_rag.llm import GatewayTransportFailed, ModelCallRefused
    from tests.support.fakes import FakeSsmClient

    answerer, urls = record_answerer(FakeSsmClient(record(OLD_URL)), [(404, "gone")])
    with pytest.raises(ModelCallRefused):
        answerer.answer("s", "t")
    answerer, urls = record_answerer(FakeSsmClient(record(OLD_URL)),
                                     [GatewayTransportFailed("timed out")])
    with pytest.raises(GatewayTransportFailed):
        answerer.answer("s", "t")
    assert urls == [OLD_URL]


def test_a_missing_denied_or_invalid_record_fails_closed():
    from botocore.exceptions import ClientError

    from simple_rag.llm import GatewayRecordInvalid
    from tests.support.fakes import FakeSsmClient

    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetParameter")
    missing = ClientError({"Error": {"Code": "ParameterNotFound"}}, "GetParameter")
    for value in (denied, missing, "{}", record("http://plain.example.com"),
                  record(OLD_URL).replace('"aigp"}', '"aigp", "extra": 1}')):
        answerer, urls = record_answerer(FakeSsmClient(value), [OK])
        with pytest.raises(GatewayRecordInvalid):
            answerer.answer("s", "t")
        assert urls == []


def test_the_record_setting_selects_the_record_source(root, env, no_clients):
    from simple_rag.llm import GatewayAnswerer, RecordUrlSource

    service = build_service(root, {
        **env,
        "AIGP_GATEWAY_RECORD": RECORD,
        "SIMPLE_RAG_GATEWAY_URL": OLD_URL,
        "SIMPLE_RAG_GATEWAY_PROVIDER": "p",
        "SIMPLE_RAG_GATEWAY_MODEL_TARGET": "aigp-route-r-1",
        "SIMPLE_RAG_GATEWAY_MODEL":
            "arn:aws:bedrock:us-west-2:111111111111:application-inference-profile/abc",
    })
    assert isinstance(service._answerer, GatewayAnswerer)
    assert isinstance(service._answerer._url_source, RecordUrlSource)


BLOCKED_BODY = (
    '{"message":"Request Denied: Gateway Target request not allowed due to policy enforcement '
    '[Policy evaluation denied due to '
    'aigp_usecase_simple_rag_guard_in_prom_b3cd38d7d0-ntukzjvxgp]"}'
)
GUARD_ERROR_BODY = (
    '{"message":"Request Denied: Gateway Target request not allowed due to policy enforcement '
    '[Authorization denied: a guardrail policy could not be evaluated]"}'
)


@pytest.mark.parametrize(("body", "outcome", "policy"), [
    (BLOCKED_BODY, "blocked", "guard_in_prom"),
    (GUARD_ERROR_BODY, "guard_error", None),
    ('{"message":"Request Denied: No policy applies to the request"}', "default_deny", None),
    ('{"message":"Forbidden"}', "refused", None),
])
def test_a_403_is_classified_into_a_reply_and_one_json_log_line(body, outcome, policy, caplog):
    import json

    from simple_rag.llm import ModelCallDenied
    from tests.support.fakes import FakeSsmClient

    ssm = FakeSsmClient(record(OLD_URL), record(NEW_URL))
    answerer, urls = record_answerer(ssm, [(403, body)])
    with caplog.at_level("WARNING", logger="simple_rag.llm"), \
            pytest.raises(ModelCallDenied) as denied:
        answerer.answer("s", "t")
    assert denied.value.payload() == {
        "outcome": outcome, "policy": policy, "answer": None, "citations": []}
    line = json.loads(caplog.records[-1].getMessage())
    assert (line["outcome"], line["http_status"], line["trace_id"]) == (outcome, 403, None)
    assert line["policy_id"] == (
        "aigp_usecase_simple_rag_guard_in_prom_b3cd38d7d0-ntukzjvxgp" if policy else None)
    assert ("body" in line) == (outcome == "refused")
    assert len(urls) == 1  # a 403 never re-reads the record or retries


def test_main_returns_the_deny_payload(root, env, monkeypatch, no_clients):
    import importlib

    from simple_rag.llm import classify_deny

    for name, value in env.items():
        monkeypatch.setenv(name, value)
    main = importlib.import_module("main")

    def deny(question):
        raise classify_deny(BLOCKED_BODY)

    monkeypatch.setattr(main.service, "ask", deny)
    assert main.invoke({"prompt": "hi"}) == {
        "outcome": "blocked", "policy": "guard_in_prom", "answer": None, "citations": []}
