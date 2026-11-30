import hashlib
from io import BytesIO

import pytest
from pypdf import PdfWriter
from reportlab.pdfgen import canvas

from app.evidence_library import (
    MAX_EVIDENCE_PDF_SIZE,
    EvidenceFileError,
    EvidenceLibrary,
    EvidenceLibraryError,
    get_evidence_document,
    get_evidence_page,
    list_evidence_documents,
    search_evidence,
)


def make_pdf(page_texts):
    stream = BytesIO()
    document = canvas.Canvas(stream)
    for text in page_texts:
        if text:
            document.drawString(72, 700, text)
        document.showPage()
    document.save()
    return stream.getvalue()


def make_encrypted_pdf():
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    writer.write(stream)
    return stream.getvalue()


def test_ingestion_preserves_metadata_pages_hash_and_original_file(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")
    pdf = make_pdf([
        "Carrier model 48ABC technical manual.",
        "Unit uses R-32 refrigerant at 460 volts.",
    ])

    document = library.ingest(pdf, "Carrier Manual.pdf", "manufacturer_manual")

    assert document.document_id.startswith("ev_")
    assert document.original_filename == "Carrier Manual.pdf"
    assert document.category.value == "manufacturer_manual"
    assert document.page_count == 2
    assert document.sha256 == hashlib.sha256(pdf).hexdigest()
    assert document.byte_size == len(pdf)
    assert [page.page_number for page in document.pages] == [1, 2]
    assert "R-32 refrigerant" in document.pages[1].text
    assert document.pages[1].extractable is True
    assert (library.files_dir / f"{document.document_id}.pdf").read_bytes() == pdf


def test_metadata_and_pages_survive_storage_reinitialization(tmp_path):
    root = tmp_path / "persistent"
    original = EvidenceLibrary(root).ingest(
        make_pdf(["Licensed mechanical contractor since 2018."]),
        "qualifications.pdf",
        "company_qualification",
    )

    reopened = EvidenceLibrary(root)
    restored = reopened.get_document(original.document_id)

    assert restored is not None
    assert restored.model_dump() == original.model_dump()
    assert reopened.get_page(original.document_id, 1).text == original.pages[0].text


def test_search_returns_exact_excerpt_offsets_page_and_deterministic_ranking(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")
    first = library.ingest(
        make_pdf(["Overview.", "The compressor uses R-32 refrigerant for operation."]),
        "manual-a.pdf",
        "manufacturer_manual",
    )
    library.ingest(
        make_pdf(["R-32 appears once in this separate manual."]),
        "manual-b.pdf",
        "manufacturer_manual",
    )

    results = library.search("r-32 refrigerant")

    assert results[0].document_id == first.document_id
    assert results[0].source_page == 2
    page = library.get_page(first.document_id, 2)
    assert page.text[results[0].start_char:results[0].end_char] == results[0].excerpt
    assert "R-32 refrigerant" in results[0].excerpt
    assert "2/2 normalized query terms matched" in results[0].ranking_explanation


def test_category_document_filters_limits_and_empty_results(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")
    manual = library.ingest(
        make_pdf(["Airflow rating is 1200 CFM."]),
        "manual.pdf",
        "manufacturer_manual",
    )
    qualification = library.ingest(
        make_pdf(["Company airflow commissioning experience."]),
        "company.pdf",
        "company_qualification",
    )

    assert [item.document_id for item in library.list_documents("manufacturer_manual")] == [
        manual.document_id
    ]
    assert [item.document_id for item in library.search(
        "airflow", category="company_qualification"
    )] == [qualification.document_id]
    assert [item.document_id for item in library.search(
        "airflow", document_id=manual.document_id, limit=1
    )] == [manual.document_id]
    assert library.search("nonexistent specification") == []
    with pytest.raises(EvidenceLibraryError, match="between 1 and 100"):
        library.search("airflow", limit=101)


def test_unreadable_pages_remain_unverified_and_are_not_searched(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")

    document = library.ingest(
        make_pdf(["Readable first page.", ""]),
        "mixed.pdf",
        "other",
    )

    assert document.pages[1].page_number == 2
    assert document.pages[1].text == ""
    assert document.pages[1].extractable is False
    assert "OCR or manual review" in document.pages[1].warnings[0]
    assert "physical page(s) 2" in document.warnings[0]
    assert library.search("anything", document_id=document.document_id) == []


def test_fully_scanned_pdf_is_stored_as_unverified_not_understood(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")

    document = library.ingest(make_pdf([""]), "scan.pdf", "other")

    assert document.page_count == 1
    assert document.pages[0].extractable is False
    assert document.warnings


@pytest.mark.parametrize(
    ("pdf_bytes", "filename", "message"),
    [
        (b"", "empty.pdf", "empty"),
        (b"not pdf", "bad.pdf", "Invalid PDF"),
        (b"content", "notes.txt", "Only PDF"),
        (b"%PDF-" + b"x" * MAX_EVIDENCE_PDF_SIZE, "large.pdf", "20 MiB"),
    ],
    ids=["empty", "invalid-content", "unsupported-extension", "oversized"],
)
def test_invalid_empty_unsupported_and_oversized_files_are_rejected(
    tmp_path, pdf_bytes, filename, message
):
    with pytest.raises(EvidenceFileError, match=message):
        EvidenceLibrary(tmp_path / "library").ingest(pdf_bytes, filename, "other")


def test_encrypted_pdf_is_rejected(tmp_path):
    with pytest.raises(EvidenceFileError, match="Encrypted"):
        EvidenceLibrary(tmp_path / "library").ingest(
            make_encrypted_pdf(), "encrypted.pdf", "personnel_credential"
        )


def test_path_traversal_filename_and_document_id_cannot_escape_storage(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")

    document = library.ingest(
        make_pdf(["Safe content."]),
        "../../private/manual.pdf",
        "other",
    )

    assert document.original_filename == "manual.pdf"
    assert sorted(path.name for path in library.files_dir.iterdir()) == [
        f"{document.document_id}.pdf"
    ]
    assert not (tmp_path / "manual.pdf").exists()
    with pytest.raises(EvidenceLibraryError, match="Invalid evidence document ID"):
        library.get_document("../../private/manual.pdf")


def test_agent_compatible_functions_use_structured_library_results(tmp_path):
    library = EvidenceLibrary(tmp_path / "library")
    document = library.ingest(
        make_pdf(["Technician holds an HVAC license."]),
        "credential.pdf",
        "personnel_credential",
    )

    assert list_evidence_documents(library=library)[0].document_id == document.document_id
    assert get_evidence_document(document.document_id, library=library) == document
    assert get_evidence_page(document.document_id, 1, library=library).page_number == 1
    assert search_evidence("HVAC license", library=library)[0].source_page == 1
    assert library.get_document("ev_" + "0" * 32) is None
