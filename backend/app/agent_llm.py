"""Dedicated structured-decision clients for the compliance agent."""

from collections.abc import Mapping
from dataclasses import dataclass
import os
from typing import Any, Protocol

import httpx

from app.llm_client import LLMConfigurationError


class AgentDecisionClient(Protocol):
    def decide(self, system_prompt: str, user_prompt: str) -> str:
        """Return one structured agent decision as JSON text."""
        ...


def _required_setting(environment: Mapping[str, str], name: str) -> str:
    value = environment.get(name, "").strip()
    if not value:
        raise LLMConfigurationError(f"Missing required LLM setting: {name}")
    return value


@dataclass(frozen=True)
class OllamaAgentDecisionLLM:
    endpoint: str
    model: str
    decision_schema: dict[str, Any]
    timeout: float = 300.0

    def decide(self, system_prompt: str, user_prompt: str) -> str:
        response = httpx.post(
            self.endpoint,
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "format": self.decision_schema,
                "stream": False,
                "options": {"temperature": 0, "num_predict": 700},
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        try:
            content = response.json()["message"]["content"]
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ValueError("Unexpected Ollama agent response format") from exc
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Ollama returned an empty agent decision")
        return content


@dataclass(frozen=True)
class OpenAICompatibleAgentDecisionLLM:
    endpoint: str
    api_key: str
    model: str

    def decide(self, system_prompt: str, user_prompt: str) -> str:
        response = httpx.post(
            self.endpoint,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0,
                "max_tokens": 700,
            },
            timeout=60.0,
        )
        response.raise_for_status()
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ValueError("Unexpected agent response format") from exc
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Provider returned an empty agent decision")
        return content


def agent_decision_client_from_env(
    decision_schema: dict[str, Any],
    environment: Mapping[str, str] | None = None,
) -> AgentDecisionClient:
    values = os.environ if environment is None else environment
    provider = values.get("LLM_PROVIDER", "").strip().casefold().replace("_", "-")
    if not provider:
        raise LLMConfigurationError(
            "LLM_PROVIDER must be set to 'ollama' or 'openai-compatible'"
        )
    endpoint = _required_setting(values, "LLM_API_URL")
    model = _required_setting(values, "LLM_MODEL")
    if provider == "ollama":
        return OllamaAgentDecisionLLM(endpoint, model, decision_schema)
    if provider == "openai-compatible":
        return OpenAICompatibleAgentDecisionLLM(
            endpoint,
            _required_setting(values, "LLM_API_KEY"),
            model,
        )
    raise LLMConfigurationError(
        "Unsupported LLM_PROVIDER; use 'ollama' or 'openai-compatible'"
    )
