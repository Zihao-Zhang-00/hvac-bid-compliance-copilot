from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.main as main_module
from app.review_report import (
    REPORT_DISCLAIMER,
    ReviewReportRequest,
    build_review_report,
    render_review_report_html,
)


client = TestClient(main_module.app)


def requirement_payload(*, text="Unit must use <R-32>.", source_trace=True):
    requirement = {
        "requirement_text": text,
        "category": "technical",
        "mandatory": True,
        "source_page": 2,
        "evidence_needed": "Manufacturer manual",
        "needs_review": False,
    }
    if source_trace:
        requirement["source_trace"] = {
            "original_source_page": 2,
            "status": "matched",
            "verified_source_page": 2,
            "match_method": "casefold_whitespace_exact",
            "evidence": [{
                "page_number": 2,
                "text": text,
                "start_char": 10,
                "end_char": 10 + len(text),
            }],
        }
    return requirement


def analysis_payload(requirement=None):
    requirement = requirement or requirement_payload()
    return {
        "filename": '<tender & "bid">.pdf',
        "total_page_count": 4,
        "requested_pages": [2, 3],
        "analyzed_pages": [2, 3],
        "pages_with_extractable_text": [1, 2, 3, 4],
        "pages_without_extractable_text": [],
        "coverage": {
            "status": "incomplete",
            "full_document_requested": False,
            "unverified_pages": [],
            "unanalyzed_pages": [1, 4],
            "warnings": ["Only selected pages were analyzed."],
        },
        "requirements": [requirement],
        "review_queue": [],
        "notices": [],
        "excluded": [],
        "date_conflicts": [{
            "event_type": "bid_submission_deadline",
            "conflicting_values": ["2026-10-01 14:00", "2026-10-02 14:00"],
            "source_pages": [2, 3],
            "evidence": [{
                "value": "2026-10-01 14:00",
                "source_page": 2,
                "exact_text": "Bid deadline: October 1, 2026 at 2 PM",
                "tentative": False,
            }],
            "status": "review_required",
            "reason": "conflicting_values",
        }],
        "summary": {
            "requirement_count": 1,
            "needs_review_count": 0,
            "review_queue_count": 0,
            "notice_count": 0,
            "excluded_count": 0,
            "date_conflict_count": 1,
            "mandatory_count": 1,
            "optional_count": 0,
            "unknown_mandatory_count": 0,
            "category_counts": {"technical": 1},
            "source_trace_status_counts": {"matched": 1},
            "input_text_characters": 250,
        },
    }


def agent_payload(*, text="Unit must use <R-32>.", human_review=False):
    return {"results": [{
        "requirement_text": text,
        "tender_source_page": 2,
        "status": "needs_human_review" if human_review else "evidence_found",
        "summary": "Relevant <evidence> found for human verification.",
        "citations": [{
            "reference_id": "e1",
            "document_id": "ev_" + "1" * 32,
            "original_filename": "manual<script>.pdf",
            "category": "manufacturer_manual",
            "source_page": 7,
            "excerpt": "R-32 & <script>alert(1)</script>",
            "start_char": 4,
            "end_char": 38,
        }],
        "missing_evidence": ["Approval <record>"],
        "unresolved_questions": ["Is approval documented?"],
        "human_review_reason": "Committee <approval> required" if human_review else None,
        "execution_trace": [{
            "step_number": 1,
            "action": "search_evidence",
            "tool_arguments": {"query": "R-32"},
            "result_summary": "Found <one> candidate",
            "document_id": "ev_" + "1" * 32,
            "source_page": 7,
            "validation_or_safety_error": None,
            "human_review_requested": human_review,
            "decision_summary": "Search <manuals>",
        }],
    }]}


def report_request(*, requirement=None, agent=None):
    requirement = requirement or requirement_payload()
    return ReviewReportRequest.model_validate({
        "tender_analysis": analysis_payload(requirement),
        "reviewed_requirements": [requirement],
        "agent_review": agent or agent_payload(text=requirement["requirement_text"]),
    })


def test_report_uses_actual_analyzed_requirement_and_preserves_source_trace():
    request = report_request()
    report = build_review_report(request)

    reviewed = report.requirements_reviewed[0]
    assert reviewed.requirement == request.tender_analysis.requirements[0]
    assert reviewed.requirement.source_trace.model_dump() == (
        request.tender_analysis.requirements[0].source_trace.model_dump()
    )
    assert report.requested_pages == [2, 3]
    assert report.detected_tender_date_conflicts[0].source_pages == [2, 3]
    assert report.disclaimer == REPORT_DISCLAIMER


def test_report_rejects_modified_or_mismatched_workflow_objects():
    analysis = analysis_payload()
    changed = deepcopy(analysis["requirements"][0])
    changed["requirement_text"] = "Edited in the browser"

    with pytest.raises(ValidationError, match="unchanged requirements"):
        ReviewReportRequest.model_validate({
            "tender_analysis": analysis,
            "reviewed_requirements": [changed],
            "agent_review": agent_payload(text="Edited in the browser"),
        })

    mismatched = agent_payload()
    mismatched["results"][0]["tender_source_page"] = 3
    with pytest.raises(ValidationError, match="correspond to selected"):
        ReviewReportRequest.model_validate({
            "tender_analysis": analysis,
            "reviewed_requirements": analysis["requirements"],
            "agent_review": mismatched,
        })


def test_html_report_is_complete_and_escapes_untrusted_text():
    report = build_review_report(report_request(agent=agent_payload(human_review=True)))
    html = render_review_report_html(report)

    assert "HVAC Evidence Review Report" in html
    assert "Assessment status" in html
    assert "Original tender source page" in html
    assert "manual&lt;script&gt;.pdf" in html
    assert "R-32 &amp; &lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Approval &lt;record&gt;" in html
    assert "Committee &lt;approval&gt; required" in html
    assert "Detected tender date conflicts" in html
    assert "search_evidence" in html
    assert REPORT_DISCLAIMER in html
    assert "<script>alert(1)</script>" not in html
    assert '<tender & "bid">.pdf' not in html


def test_missing_source_trace_is_reported_as_unverified_without_invention():
    requirement = requirement_payload(text="Manual review required.", source_trace=False)
    agent = agent_payload(text=requirement["requirement_text"], human_review=True)
    request = report_request(requirement=requirement, agent=agent)

    html = render_review_report_html(build_review_report(request))

    assert "unverified" in html
    assert "Committee &lt;approval&gt; required" in html


def test_report_download_endpoints_return_json_and_standalone_html():
    payload = report_request(agent=agent_payload(human_review=True)).model_dump(mode="json")

    json_response = client.post("/reports/review.json", json=payload)
    html_response = client.post("/reports/review.html", json=payload)

    assert json_response.status_code == 200
    assert json_response.json()["tender_filename"] == '<tender & "bid">.pdf'
    assert json_response.json()["requirements_reviewed"][0]["assessment"]["citations"][0]["source_page"] == 7
    assert "evidence-review.json" in json_response.headers["content-disposition"]
    assert html_response.status_code == 200
    assert html_response.text.startswith("<!doctype html>")
    assert "evidence-review.html" in html_response.headers["content-disposition"]


def test_dashboard_builds_agent_request_from_selected_response_objects():
    response = client.get("/")

    assert response.status_code == 200
    assert "/agent/review" in response.text
    assert "responseData.requirements[index]" in response.text
    assert "requirements," in response.text
    assert "permitted_document_ids" in response.text
    assert "source_trace" not in response.text.split("body: JSON.stringify({", 1)[1].split("})", 1)[0]
    assert "textContent" in response.text
    assert "innerHTML" not in response.text
    assert "/reports/review.json" not in response.text  # format is appended safely
    assert "`/reports/review.${format}`" in response.text
