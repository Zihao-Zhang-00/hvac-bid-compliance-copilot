"""Download routes for deterministic evidence-review reports."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

from app.review_report import (
    ReviewReportRequest,
    build_review_report,
    render_review_report_html,
)


router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("/review.json")
def download_review_report_json(request: ReviewReportRequest):
    report = build_review_report(request)
    return JSONResponse(
        report.model_dump(mode="json"),
        headers={"Content-Disposition": 'attachment; filename="evidence-review.json"'},
    )


@router.post("/review.html", response_class=HTMLResponse)
def download_review_report_html(request: ReviewReportRequest):
    report = build_review_report(request)
    return HTMLResponse(
        render_review_report_html(report),
        headers={"Content-Disposition": 'attachment; filename="evidence-review.html"'},
    )
