"""Deterministic JSON and standalone HTML evidence-review reports."""

from __future__ import annotations

from html import escape
import json

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.compliance_agent import (
    AgentReviewResponse,
    ComplianceReviewResult,
    MAX_REQUIREMENTS_PER_REQUEST,
)
from app.requirement_schema import TenderRequirement
from app.tender_analysis import TenderAnalysisResponse
from app.tender_date_conflicts import DateConflict


REPORT_DISCLAIMER = (
    "Evidence retrieval and matching do not prove compliance, technical "
    "equivalence, credential validity, or approval of a substitute. A qualified "
    "human reviewer must verify every conclusion before bid submission."
)


class ReviewReportRequest(BaseModel):
    """Existing workflow responses plus the exact requirements selected by a user."""

    model_config = ConfigDict(extra="forbid")

    tender_analysis: TenderAnalysisResponse
    reviewed_requirements: list[TenderRequirement] = Field(
        min_length=1,
        max_length=MAX_REQUIREMENTS_PER_REQUEST,
    )
    agent_review: AgentReviewResponse

    @model_validator(mode="after")
    def validate_workflow_relationships(self):
        available = [
            item.model_dump(mode="json")
            for item in self.tender_analysis.requirements
        ]
        selected = [
            item.model_dump(mode="json")
            for item in self.reviewed_requirements
        ]
        if any(item not in available for item in selected):
            raise ValueError(
                "reviewed_requirements must be unchanged requirements from tender_analysis"
            )
        selected_keys = {
            json.dumps(item, ensure_ascii=False, sort_keys=True)
            for item in selected
        }
        if len(selected_keys) != len(selected):
            raise ValueError("reviewed_requirements must not contain duplicates")
        if len(self.agent_review.results) != len(self.reviewed_requirements):
            raise ValueError("agent_review result count must match reviewed_requirements")
        for requirement, result in zip(
            self.reviewed_requirements,
            self.agent_review.results,
            strict=True,
        ):
            source_page = (
                requirement.source_trace.verified_source_page
                if requirement.source_trace is not None
                and requirement.source_trace.verified_source_page is not None
                else requirement.source_page
            )
            if (
                result.requirement_text != requirement.requirement_text
                or result.tender_source_page != source_page
            ):
                raise ValueError(
                    "agent_review results must correspond to selected requirements"
                )
        return self


class ReviewedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: TenderRequirement
    assessment: ComplianceReviewResult


class ReviewReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str = "HVAC evidence review"
    tender_filename: str
    total_page_count: int
    requested_pages: list[int]
    analyzed_pages: list[int]
    coverage_status: str
    requirements_reviewed: list[ReviewedRequirement]
    detected_tender_date_conflicts: list[DateConflict]
    disclaimer: str = REPORT_DISCLAIMER


def build_review_report(request: ReviewReportRequest) -> ReviewReport:
    """Build a stable report without adding model output or inferred metadata."""

    analysis = request.tender_analysis
    return ReviewReport(
        tender_filename=analysis.filename,
        total_page_count=analysis.total_page_count,
        requested_pages=analysis.requested_pages,
        analyzed_pages=analysis.analyzed_pages,
        coverage_status=analysis.coverage.status,
        requirements_reviewed=[
            ReviewedRequirement(requirement=requirement, assessment=result)
            for requirement, result in zip(
                request.reviewed_requirements,
                request.agent_review.results,
                strict=True,
            )
        ],
        detected_tender_date_conflicts=analysis.date_conflicts,
    )


def _list(values: list[str], empty: str = "None") -> str:
    if not values:
        return f"<p>{escape(empty)}</p>"
    return "<ul>" + "".join(f"<li>{escape(str(value))}</li>" for value in values) + "</ul>"


def render_review_report_html(report: ReviewReport) -> str:
    """Render a self-contained report, escaping every untrusted string."""

    sections: list[str] = []
    for index, item in enumerate(report.requirements_reviewed, start=1):
        requirement = item.requirement
        assessment = item.assessment
        citations = "".join(
            "<tr>"
            f"<td>{escape(citation.original_filename)}</td>"
            f"<td>{citation.source_page}</td>"
            f"<td>{escape(citation.category.value)}</td>"
            f"<td>{escape(citation.excerpt)}</td>"
            "</tr>"
            for citation in assessment.citations
        ) or '<tr><td colspan="4">No evidence citations</td></tr>'
        trace_rows = []
        for step in assessment.execution_trace:
            step_citation = next(
                (
                    citation
                    for citation in assessment.citations
                    if citation.document_id == step.document_id
                    and (
                        step.source_page is None
                        or citation.source_page == step.source_page
                    )
                ),
                None,
            )
            evidence_file = (
                step_citation.original_filename if step_citation is not None else ""
            )
            trace_rows.append(
                "<tr>"
                f"<td>{step.step_number}</td>"
                f"<td>{escape(step.action)}</td>"
                f"<td>{escape(step.decision_summary)}</td>"
                f"<td>{escape(step.result_summary)}</td>"
                f"<td>{escape(evidence_file)}</td>"
                f"<td>{escape(str(step.source_page or ''))}</td>"
                f"<td>{'Yes' if step.human_review_requested else 'No'}</td>"
                "</tr>"
            )
        trace = "".join(trace_rows) or '<tr><td colspan="7">No agent actions recorded</td></tr>'
        source_trace = requirement.source_trace
        trace_status = source_trace.status if source_trace is not None else "unverified"
        sections.append(f"""
<section>
  <h2>{index}. {escape(requirement.requirement_text)}</h2>
  <dl>
    <dt>Assessment status</dt><dd>{escape(assessment.status)}</dd>
    <dt>Original tender source page</dt><dd>{assessment.tender_source_page}</dd>
    <dt>Source trace status</dt><dd>{escape(trace_status)}</dd>
    <dt>Assessment summary</dt><dd>{escape(assessment.summary)}</dd>
    <dt>Human-review reason</dt><dd>{escape(assessment.human_review_reason or 'None')}</dd>
  </dl>
  <h3>Evidence citations</h3>
  <table><thead><tr><th>Original filename</th><th>Physical PDF page</th><th>Category</th><th>Exact excerpt</th></tr></thead><tbody>{citations}</tbody></table>
  <h3>Missing evidence</h3>{_list(assessment.missing_evidence)}
  <h3>Unresolved questions</h3>{_list(assessment.unresolved_questions)}
  <h3>Agent action summaries</h3>
  <table><thead><tr><th>Step</th><th>Tool action</th><th>Short justification</th><th>Result summary</th><th>Evidence filename</th><th>Physical PDF page</th><th>Review escalation</th></tr></thead><tbody>{trace}</tbody></table>
</section>""")

    conflicts = "".join(
        "<li>"
        f"{escape(conflict.event_type)}: "
        f"{escape(' vs '.join(conflict.conflicting_values))}; pages "
        f"{escape(', '.join(map(str, conflict.source_pages)))}; "
        f"{escape(conflict.status)} ({escape(conflict.reason)})"
        "</li>"
        for conflict in report.detected_tender_date_conflicts
    ) or "<li>None detected</li>"
    requested = escape(", ".join(map(str, report.requested_pages)))
    analyzed = escape(", ".join(map(str, report.analyzed_pages)))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>HVAC Evidence Review Report</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#17212b}}h1,h2{{color:#075985}}section{{border-top:1px solid #ccd6dd;padding:1rem 0}}table{{border-collapse:collapse;width:100%;overflow-wrap:anywhere}}th,td{{border:1px solid #ccd6dd;padding:.45rem;text-align:left;vertical-align:top}}th{{background:#edf3f6}}dt{{font-weight:700}}dd{{margin:0 0 .5rem}}.disclaimer{{border:2px solid #b45309;background:#fffbeb;padding:1rem}}</style>
</head><body>
<h1>HVAC Evidence Review Report</h1>
<dl><dt>Tender filename</dt><dd>{escape(report.tender_filename)}</dd><dt>Total PDF pages</dt><dd>{report.total_page_count}</dd><dt>Requested page range</dt><dd>{requested}</dd><dt>Analyzed pages</dt><dd>{analyzed}</dd><dt>Coverage status</dt><dd>{escape(report.coverage_status)}</dd></dl>
<p class="disclaimer"><strong>Important:</strong> {escape(report.disclaimer)}</p>
{''.join(sections)}
<section><h2>Detected tender date conflicts</h2><ul>{conflicts}</ul></section>
</body></html>"""
