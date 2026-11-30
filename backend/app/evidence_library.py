"""Persistent local Evidence Library and agent-compatible retrieval functions."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Iterable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.pdf_parser import PDFParseError, parse_pdf


MAX_EVIDENCE_PDF_SIZE = 20 * 1024 * 1024
DEFAULT_SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 100
_DOCUMENT_ID = re.compile(r"^ev_[0-9a-f]{32}$")
_TOKEN = re.compile(r"[\w-]+", re.UNICODE)


class EvidenceLibraryError(ValueError):
    """Base error for invalid evidence operations."""


class EvidenceFileError(EvidenceLibraryError):
    """Uploaded evidence is unsupported or cannot be parsed."""


class EvidenceCategory(str, Enum):
    MANUFACTURER_MANUAL = "manufacturer_manual"
    COMPANY_QUALIFICATION = "company_qualification"
    PERSONNEL_CREDENTIAL = "personnel_credential"
    OTHER = "other"


class EvidencePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    text: str
    extractable: bool
    warnings: list[str]


class EvidenceDocumentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    original_filename: str
    category: EvidenceCategory
    uploaded_at: datetime
    page_count: int = Field(ge=1)
    sha256: str
    byte_size: int = Field(ge=1)
    warnings: list[str]


class EvidenceDocument(EvidenceDocumentSummary):
    pages: list[EvidencePage]


class EvidenceSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    original_filename: str
    category: EvidenceCategory
    source_page: int = Field(ge=1)
    excerpt: str
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)
    score: int = Field(ge=1)
    ranking_explanation: str


def _default_root() -> Path:
    configured = os.environ.get("EVIDENCE_LIBRARY_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "share" / "hvac-bid-compliance-copilot" / "evidence-library"


def _category_value(category: EvidenceCategory | str | None) -> str | None:
    if category is None:
        return None
    try:
        return EvidenceCategory(category).value
    except ValueError as exc:
        raise EvidenceLibraryError(f"Unsupported evidence category: {category}") from exc


def _validate_document_id(document_id: str) -> None:
    if not _DOCUMENT_ID.fullmatch(document_id):
        raise EvidenceLibraryError("Invalid evidence document ID")


def _page_warnings(page_number: int, text: str) -> list[str]:
    if text.strip():
        return []
    return [f"Page {page_number} has no extractable text; OCR or manual review is required"]


def _document_warnings(pages: Iterable[dict]) -> list[str]:
    unreadable = [str(page["page_number"]) for page in pages if not page["text"].strip()]
    if not unreadable:
        return []
    return [
        "No extractable text on physical page(s) "
        + ", ".join(unreadable)
        + "; content remains unverified"
    ]


def _restrict_permissions(path: Path, mode: int) -> None:
    try:
        path.chmod(mode)
    except OSError:
        # Some Windows-mounted filesystems do not implement POSIX permissions.
        pass


class EvidenceLibrary:
    """SQLite metadata/page store plus UUID-named original PDF files."""

    def __init__(self, root: str | Path | None = None):
        self.root = (Path(root) if root is not None else _default_root()).resolve()
        self.files_dir = self.root / "files"
        self.database_path = self.root / "evidence.sqlite3"
        self.files_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        _restrict_permissions(self.files_dir, 0o700)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    original_filename TEXT NOT NULL,
                    category TEXT NOT NULL,
                    uploaded_at TEXT NOT NULL,
                    page_count INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    stored_filename TEXT NOT NULL UNIQUE,
                    warnings_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pages (
                    document_id TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    extractable INTEGER NOT NULL,
                    warnings_json TEXT NOT NULL,
                    PRIMARY KEY (document_id, page_number),
                    FOREIGN KEY (document_id) REFERENCES documents(document_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_documents_category
                    ON documents(category);
                """
            )
        _restrict_permissions(self.database_path, 0o600)

    def ingest(
        self,
        pdf_bytes: bytes,
        original_filename: str,
        category: EvidenceCategory | str,
    ) -> EvidenceDocument:
        category_value = _category_value(category)
        filename = re.split(r"[\\/]", original_filename)[-1]
        if not filename or not filename.lower().endswith(".pdf"):
            raise EvidenceFileError("Only PDF evidence documents are supported")
        if not pdf_bytes:
            raise EvidenceFileError("Uploaded PDF is empty")
        if len(pdf_bytes) > MAX_EVIDENCE_PDF_SIZE:
            raise EvidenceFileError("PDF exceeds the 20 MiB size limit")
        if not pdf_bytes.startswith(b"%PDF-"):
            raise EvidenceFileError("Invalid PDF file content")
        try:
            parsed = parse_pdf(pdf_bytes, allow_no_text=True)
        except PDFParseError as exc:
            raise EvidenceFileError(str(exc)) from exc

        document_id = f"ev_{uuid4().hex}"
        stored_filename = f"{document_id}.pdf"
        stored_path = self.files_dir / stored_filename
        uploaded_at = datetime.now(timezone.utc)
        digest = hashlib.sha256(pdf_bytes).hexdigest()
        warnings = _document_warnings(parsed["pages"])

        try:
            with stored_path.open("xb") as destination:
                destination.write(pdf_bytes)
            _restrict_permissions(stored_path, 0o600)
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO documents (
                        document_id, original_filename, category, uploaded_at,
                        page_count, sha256, byte_size, stored_filename, warnings_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        document_id,
                        filename,
                        category_value,
                        uploaded_at.isoformat(),
                        parsed["page_count"],
                        digest,
                        len(pdf_bytes),
                        stored_filename,
                        json.dumps(warnings),
                    ),
                )
                connection.executemany(
                    """INSERT INTO pages (
                        document_id, page_number, text, extractable, warnings_json
                    ) VALUES (?, ?, ?, ?, ?)""",
                    [
                        (
                            document_id,
                            page["page_number"],
                            page["text"],
                            bool(page["text"].strip()),
                            json.dumps(_page_warnings(page["page_number"], page["text"])),
                        )
                        for page in parsed["pages"]
                    ],
                )
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise
        document = self.get_document(document_id)
        if document is None:  # pragma: no cover - transaction invariant
            raise RuntimeError("Evidence document persistence failed")
        return document

    @staticmethod
    def _summary(row: sqlite3.Row) -> EvidenceDocumentSummary:
        return EvidenceDocumentSummary(
            document_id=row["document_id"],
            original_filename=row["original_filename"],
            category=row["category"],
            uploaded_at=datetime.fromisoformat(row["uploaded_at"]),
            page_count=row["page_count"],
            sha256=row["sha256"],
            byte_size=row["byte_size"],
            warnings=json.loads(row["warnings_json"]),
        )

    def list_documents(
        self,
        category: EvidenceCategory | str | None = None,
    ) -> list[EvidenceDocumentSummary]:
        category_value = _category_value(category)
        query = "SELECT * FROM documents"
        parameters: tuple[str, ...] = ()
        if category_value is not None:
            query += " WHERE category = ?"
            parameters = (category_value,)
        query += " ORDER BY uploaded_at DESC, document_id ASC"
        with self._connect() as connection:
            return [self._summary(row) for row in connection.execute(query, parameters)]

    def get_document(self, document_id: str) -> EvidenceDocument | None:
        _validate_document_id(document_id)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
            if row is None:
                return None
            pages = [
                EvidencePage(
                    page_number=page["page_number"],
                    text=page["text"],
                    extractable=bool(page["extractable"]),
                    warnings=json.loads(page["warnings_json"]),
                )
                for page in connection.execute(
                    "SELECT * FROM pages WHERE document_id = ? ORDER BY page_number",
                    (document_id,),
                )
            ]
        return EvidenceDocument(**self._summary(row).model_dump(), pages=pages)

    def get_page(self, document_id: str, page_number: int) -> EvidencePage | None:
        _validate_document_id(document_id)
        if page_number < 1:
            raise EvidenceLibraryError("Page number must be positive")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM pages WHERE document_id = ? AND page_number = ?",
                (document_id, page_number),
            ).fetchone()
        if row is None:
            return None
        return EvidencePage(
            page_number=row["page_number"],
            text=row["text"],
            extractable=bool(row["extractable"]),
            warnings=json.loads(row["warnings_json"]),
        )

    def search(
        self,
        query: str,
        category: EvidenceCategory | str | None = None,
        document_id: str | None = None,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> list[EvidenceSearchResult]:
        terms = list(dict.fromkeys(token.casefold() for token in _TOKEN.findall(query)))
        if not terms:
            raise EvidenceLibraryError("Search query must contain text")
        if not 1 <= limit <= MAX_SEARCH_LIMIT:
            raise EvidenceLibraryError(
                f"Search limit must be between 1 and {MAX_SEARCH_LIMIT}"
            )
        category_value = _category_value(category)
        clauses = ["p.extractable = 1"]
        parameters: list[str] = []
        if category_value is not None:
            clauses.append("d.category = ?")
            parameters.append(category_value)
        if document_id is not None:
            _validate_document_id(document_id)
            clauses.append("d.document_id = ?")
            parameters.append(document_id)
        sql = (
            "SELECT d.*, p.page_number, p.text FROM documents d "
            "JOIN pages p ON p.document_id = d.document_id WHERE "
            + " AND ".join(clauses)
        )
        with self._connect() as connection:
            rows = connection.execute(sql, parameters).fetchall()

        results: list[EvidenceSearchResult] = []
        normalized_query = " ".join(query.casefold().split())
        for row in rows:
            text = row["text"]
            folded = text.casefold()
            positions = [folded.find(term) for term in terms]
            matched = [position for position in positions if position >= 0]
            if not matched:
                continue
            distinct_matches = len(matched)
            occurrences = sum(folded.count(term) for term in terms)
            phrase_match = normalized_query in " ".join(folded.split())
            score = distinct_matches * 100 + occurrences * 10 + int(phrase_match) * 50
            start = min(matched)
            excerpt_start = max(0, start - 80)
            excerpt_end = min(len(text), start + 240)
            results.append(EvidenceSearchResult(
                document_id=row["document_id"],
                original_filename=row["original_filename"],
                category=row["category"],
                source_page=row["page_number"],
                excerpt=text[excerpt_start:excerpt_end],
                start_char=excerpt_start,
                end_char=excerpt_end,
                score=score,
                ranking_explanation=(
                    f"{distinct_matches}/{len(terms)} normalized query terms matched; "
                    f"{occurrences} total occurrence(s); exact normalized phrase="
                    f"{'yes' if phrase_match else 'no'}"
                ),
            ))
        results.sort(
            key=lambda item: (
                -item.score,
                item.original_filename.casefold(),
                item.source_page,
                item.document_id,
            )
        )
        return results[:limit]


def ingest_evidence_document(
    pdf_bytes: bytes,
    original_filename: str,
    category: EvidenceCategory | str,
    *,
    library: EvidenceLibrary | None = None,
) -> EvidenceDocument:
    return (library or EvidenceLibrary()).ingest(pdf_bytes, original_filename, category)


def list_evidence_documents(
    category: EvidenceCategory | str | None = None,
    *,
    library: EvidenceLibrary | None = None,
) -> list[EvidenceDocumentSummary]:
    return (library or EvidenceLibrary()).list_documents(category)


def get_evidence_document(
    document_id: str,
    *,
    library: EvidenceLibrary | None = None,
) -> EvidenceDocument | None:
    return (library or EvidenceLibrary()).get_document(document_id)


def get_evidence_page(
    document_id: str,
    page_number: int,
    *,
    library: EvidenceLibrary | None = None,
) -> EvidencePage | None:
    return (library or EvidenceLibrary()).get_page(document_id, page_number)


def search_evidence(
    query: str,
    category: EvidenceCategory | str | None = None,
    document_id: str | None = None,
    limit: int = DEFAULT_SEARCH_LIMIT,
    *,
    library: EvidenceLibrary | None = None,
) -> list[EvidenceSearchResult]:
    return (library or EvidenceLibrary()).search(query, category, document_id, limit)
