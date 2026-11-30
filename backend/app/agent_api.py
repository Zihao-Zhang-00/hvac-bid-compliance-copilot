"""HTTP entry point for the bounded compliance agent."""

from fastapi import APIRouter, HTTPException

from app.agent_llm import agent_decision_client_from_env
from app.compliance_agent import (
    AgentDecisionEnvelope,
    AgentReviewRequest,
    AgentReviewResponse,
    ComplianceAgent,
)
from app.evidence_library import EvidenceLibrary, EvidenceLibraryError
from app.llm_client import LLMConfigurationError


router = APIRouter(prefix="/agent", tags=["agent"])


@router.post(
    "/review",
    response_model=AgentReviewResponse,
    responses={
        422: {"description": "Invalid request or unavailable evidence document"},
        503: {"description": "Agent LLM provider is not configured"},
    },
)
def review_requirements_with_agent(request: AgentReviewRequest):
    try:
        client = agent_decision_client_from_env(
            AgentDecisionEnvelope.model_json_schema()
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        return ComplianceAgent(client, EvidenceLibrary()).review_batch(request)
    except EvidenceLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
