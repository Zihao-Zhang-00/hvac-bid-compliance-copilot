import httpx
import pytest

from app.agent_llm import (
    OllamaAgentDecisionLLM,
    OpenAICompatibleAgentDecisionLLM,
    agent_decision_client_from_env,
)
from app.compliance_agent import AgentDecisionEnvelope
from app.llm_client import LLMConfigurationError


def test_ollama_agent_client_uses_dedicated_decision_schema(monkeypatch):
    schema = AgentDecisionEnvelope.model_json_schema()

    def fake_post(url, *, json, timeout):
        assert url == "http://localhost/api/chat"
        assert json["format"] == schema
        assert "decision" in json["format"]["properties"]
        assert json["options"]["num_predict"] == 700
        return httpx.Response(
            200,
            json={"message": {"content": '{"decision": {}}'}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    client = OllamaAgentDecisionLLM(
        "http://localhost/api/chat", "qwen3:4b-instruct", schema
    )

    assert client.decide("system", "user") == '{"decision": {}}'


def test_openai_compatible_agent_client_preserves_json_mode(monkeypatch):
    def fake_post(url, *, headers, json, timeout):
        assert headers["Authorization"] == "Bearer demo"
        assert json["response_format"] == {"type": "json_object"}
        assert json["max_tokens"] == 700
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"decision": {}}'}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    client = OpenAICompatibleAgentDecisionLLM(
        "https://example.test/chat", "demo", "model"
    )

    assert client.decide("system", "user") == '{"decision": {}}'


def test_agent_client_factory_supports_local_ollama_without_api_key():
    client = agent_decision_client_from_env(
        AgentDecisionEnvelope.model_json_schema(),
        {
            "LLM_PROVIDER": "ollama",
            "LLM_API_URL": "http://127.0.0.1:11434/api/chat",
            "LLM_MODEL": "qwen3:4b-instruct",
        },
    )

    assert isinstance(client, OllamaAgentDecisionLLM)
    with pytest.raises(LLMConfigurationError, match="LLM_PROVIDER"):
        agent_decision_client_from_env({}, {})
