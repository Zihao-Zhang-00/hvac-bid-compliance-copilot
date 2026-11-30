import json
from io import BytesIO

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

import app.agent_api as agent_api_module
import app.main as main_module
from app.evidence_library import EvidenceLibrary
from app.llm_client import LLMConfigurationError
from app.requirement_schema import SourceEvidence, SourceTrace, TenderRequirement


client = TestClient(main_module.app)


class ReplayDecisionClient:
    def __init__(self, outputs):
        self.outputs = list(outputs)

    def decide(self, system_prompt, user_prompt):
        return json.dumps(self.outputs.pop(0))


def make_pdf(text):
    stream = BytesIO()
    document = canvas.Canvas(stream)
    document.drawString(72, 700, text)
    document.showPage()
    document.save()
    return stream.getvalue()


def verified_requirement():
    text = "The proposed unit must use R-32 refrigerant."
    return TenderRequirement(
        requirement_text=text,
        category="technical",
        mandatory=True,
        source_page=4,
        evidence_needed="Manufacturer data sheet",
        needs_review=False,
        source_trace=SourceTrace(
            original_source_page=4,
            status="matched",
            verified_source_page=4,
            evidence=[SourceEvidence(
                page_number=4,
                text=text,
                start_char=0,
                end_char=len(text),
            )],
        ),
    )


def decision(action, arguments):
    return {"decision": {
        "action": action,
        "arguments": arguments,
        "justification": "Use a bounded evidence action",
    }}


def test_agent_review_api_runs_multi_step_tool_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("EVIDENCE_LIBRARY_DIR", str(tmp_path / "evidence"))
    document = EvidenceLibrary().ingest(
        make_pdf("The unit uses R-32 refrigerant."),
        "manual.pdf",
        "manufacturer_manual",
    )
    replay = ReplayDecisionClient([
        decision("search_evidence", {
            "query": "R-32 refrigerant",
            "document_id": document.document_id,
            "limit": 3,
        }),
        decision("assess_evidence", {
            "evidence_refs": ["e1"],
            "relationship": "supporting_evidence",
            "summary": "The cited text is relevant supporting evidence only.",
        }),
        decision("finish", {
            "status": "evidence_found",
            "summary": "Relevant evidence was found for human verification.",
            "evidence_refs": ["e1"],
            "missing_evidence": [],
            "unresolved_questions": [],
        }),
    ])
    monkeypatch.setattr(
        agent_api_module,
        "agent_decision_client_from_env",
        lambda schema: replay,
    )

    response = client.post("/agent/review", json={
        "requirements": [verified_requirement().model_dump(mode="json")],
        "permitted_document_ids": [document.document_id],
        "max_steps": 4,
    })

    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "evidence_found"
    assert result["citations"][0]["source_page"] == 1
    assert [step["action"] for step in result["execution_trace"]] == [
        "search_evidence", "assess_evidence", "finish"
    ]


def test_agent_review_api_reports_missing_configuration(monkeypatch):
    def missing(schema):
        raise LLMConfigurationError("LLM_PROVIDER must be configured")

    monkeypatch.setattr(
        agent_api_module,
        "agent_decision_client_from_env",
        missing,
    )

    response = client.post("/agent/review", json={
        "requirements": [verified_requirement().model_dump(mode="json")]
    })

    assert response.status_code == 503
    assert response.json()["detail"] == "LLM_PROVIDER must be configured"


def test_agent_review_api_rejects_unavailable_permitted_document(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("EVIDENCE_LIBRARY_DIR", str(tmp_path / "evidence"))
    monkeypatch.setattr(
        agent_api_module,
        "agent_decision_client_from_env",
        lambda schema: ReplayDecisionClient([]),
    )

    response = client.post("/agent/review", json={
        "requirements": [verified_requirement().model_dump(mode="json")],
        "permitted_document_ids": ["ev_" + "0" * 32],
    })

    assert response.status_code == 422
    assert "does not exist" in response.json()["detail"]


def test_agent_review_request_batch_and_step_limits_are_enforced():
    requirement_payload = verified_requirement().model_dump(mode="json")

    too_many = client.post("/agent/review", json={
        "requirements": [requirement_payload] * 6,
    })
    excessive_steps = client.post("/agent/review", json={
        "requirements": [requirement_payload],
        "max_steps": 7,
    })

    assert too_many.status_code == 422
    assert excessive_steps.status_code == 422
