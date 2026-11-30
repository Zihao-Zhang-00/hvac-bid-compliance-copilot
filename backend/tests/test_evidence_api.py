from io import BytesIO

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

import app.main as main_module


client = TestClient(main_module.app)


def make_pdf(page_texts):
    stream = BytesIO()
    document = canvas.Canvas(stream)
    for text in page_texts:
        if text:
            document.drawString(72, 700, text)
        document.showPage()
    document.save()
    return stream.getvalue()


def upload(pdf, *, filename="manual.pdf", category="manufacturer_manual"):
    return client.post(
        "/evidence/documents",
        files={"file": (filename, pdf, "application/pdf")},
        data={"category": category},
    )


def test_upload_list_get_and_search_evidence_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("EVIDENCE_LIBRARY_DIR", str(tmp_path / "evidence"))

    response = upload(make_pdf([
        "Daikin technical manual.",
        "Cooling capacity is 48,000 BTU per hour.",
    ]))

    assert response.status_code == 201
    summary = response.json()
    assert summary["category"] == "manufacturer_manual"
    document_id = summary["document_id"]

    listed = client.get("/evidence/documents").json()
    assert [item["document_id"] for item in listed] == [document_id]

    detail = client.get(f"/evidence/documents/{document_id}")
    assert detail.status_code == 200
    assert detail.json()["pages"][1]["page_number"] == 2
    assert "48,000 BTU" in detail.json()["pages"][1]["text"]

    search = client.get(
        "/evidence/search",
        params={"query": "cooling capacity", "category": "manufacturer_manual"},
    )
    assert search.status_code == 200
    assert search.json()[0]["document_id"] == document_id
    assert search.json()[0]["source_page"] == 2
    assert "Cooling capacity" in search.json()[0]["excerpt"]


def test_api_filters_empty_search_and_missing_documents(tmp_path, monkeypatch):
    monkeypatch.setenv("EVIDENCE_LIBRARY_DIR", str(tmp_path / "evidence"))
    upload(
        make_pdf(["Licensed contractor qualification."]),
        filename="company.pdf",
        category="company_qualification",
    )

    assert client.get(
        "/evidence/documents", params={"category": "manufacturer_manual"}
    ).json() == []
    assert client.get("/evidence/search", params={"query": "not present"}).json() == []
    missing = client.get("/evidence/documents/ev_00000000000000000000000000000000")
    assert missing.status_code == 404
    traversal = client.get("/evidence/documents/..%2F..%2Fsecret")
    assert traversal.status_code in {404, 422}


def test_api_rejects_invalid_empty_oversized_and_unsupported_uploads(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("EVIDENCE_LIBRARY_DIR", str(tmp_path / "evidence"))

    assert upload(b"").status_code == 400
    assert upload(b"not pdf").status_code == 415
    assert upload(b"%PDF-corrupt structure").status_code == 422
    assert upload(b"content", filename="notes.txt").status_code == 415
    oversized = upload(b"%PDF-" + b"x" * (20 * 1024 * 1024))
    assert oversized.status_code == 413


def test_dashboard_exposes_evidence_library_controls():
    response = client.get("/")

    assert response.status_code == 200
    assert "Evidence Library" in response.text
    assert "/evidence/documents" in response.text
    assert "/evidence/search" in response.text
