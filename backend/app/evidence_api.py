"""REST routes for the local Evidence Library."""

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.evidence_library import (
    MAX_EVIDENCE_PDF_SIZE,
    EvidenceCategory,
    EvidenceDocument,
    EvidenceDocumentSummary,
    EvidenceFileError,
    EvidenceLibrary,
    EvidenceLibraryError,
    EvidenceSearchResult,
)


router = APIRouter(prefix="/evidence", tags=["evidence"])


@router.post(
    "/documents",
    response_model=EvidenceDocumentSummary,
    status_code=201,
)
def upload_evidence_document(
    file: UploadFile = File(...),
    category: EvidenceCategory = Form(...),
):
    filename = file.filename or ""
    try:
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=415, detail="Only PDF files are supported")
        pdf_bytes = file.file.read(MAX_EVIDENCE_PDF_SIZE + 1)
        if not pdf_bytes:
            raise HTTPException(status_code=400, detail="Uploaded PDF is empty")
        if len(pdf_bytes) > MAX_EVIDENCE_PDF_SIZE:
            raise HTTPException(status_code=413, detail="PDF exceeds the 20 MiB size limit")
        if not pdf_bytes.startswith(b"%PDF-"):
            raise HTTPException(status_code=415, detail="Invalid PDF file content")
        try:
            return EvidenceLibrary().ingest(pdf_bytes, filename, category)
        except EvidenceFileError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        file.file.close()


@router.get("/documents", response_model=list[EvidenceDocumentSummary])
def list_evidence_document_route(
    category: EvidenceCategory | None = None,
):
    return EvidenceLibrary().list_documents(category)


@router.get("/documents/{document_id}", response_model=EvidenceDocument)
def get_evidence_document_route(document_id: str):
    try:
        document = EvidenceLibrary().get_document(document_id)
    except EvidenceLibraryError as exc:
        raise HTTPException(status_code=404, detail="Evidence document not found") from exc
    if document is None:
        raise HTTPException(status_code=404, detail="Evidence document not found")
    return document


@router.get("/search", response_model=list[EvidenceSearchResult])
def search_evidence_route(
    query: str = Query(min_length=1, max_length=500),
    category: EvidenceCategory | None = None,
    document_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
):
    try:
        return EvidenceLibrary().search(query, category, document_id, limit)
    except EvidenceLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
