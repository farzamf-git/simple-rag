"""AgentCore Runtime entrypoint (HTTP protocol: POST /invocations, GET /ping on port 8080).

Payload: {"prompt": "<question, up to 1000 characters>"}. Reply: the Answer record as JSON;
a Gateway 403 gets {"outcome": "blocked|guard_error|default_deny|refused", "policy", "answer": null,
"citations": []}.
A bad payload gets {"error": ...}; it is never answered.
"""

from __future__ import annotations

import logging
from pathlib import Path

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from pydantic import ValidationError

from simple_rag.bootstrap import build_service
from simple_rag.contracts import Question
from simple_rag.llm import (
    GatewayRecordInvalid,
    GatewayTransportFailed,
    ModelCallDenied,
    ModelCallRefused,
)

logging.basicConfig(level=logging.INFO)
app = BedrockAgentCoreApp()
service = build_service(Path(__file__).resolve().parent)


@app.entrypoint
def invoke(payload: dict) -> dict:
    try:
        question = Question.model_validate(payload)
    except ValidationError as error:
        return {
            "error": "invalid_request",
            "detail": error.errors(include_input=False, include_url=False),
        }
    try:
        return service.ask(question).model_dump(mode="json")
    except ModelCallDenied as error:  # a 403: why it was blocked, never an answer
        return error.payload()
    except (
        ModelCallRefused
    ) as error:  # the Gateway's answer verbatim (a Cedar deny, a throttle), never an answer
        return {"error": "model_call_refused", "status": error.status, "detail": error.detail}
    except GatewayRecordInvalid:  # fail closed: no fallback Gateway; the detail stays in the log
        logging.getLogger(__name__).exception("Gateway record invalid")
        return {"error": "gateway_record_invalid"}
    except GatewayTransportFailed:
        logging.getLogger(__name__).exception("Gateway unreachable")
        return {"error": "gateway_unreachable"}


if __name__ == "__main__":
    app.run()
