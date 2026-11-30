# Evidence Library

The Evidence Library stores manufacturer manuals and company qualification
PDFs locally, preserves extracted text by physical page, and provides
deterministic keyword retrieval. It is a source-retrieval layer only: a matching
excerpt does not establish compliance, technical equivalence, certificate
validity, or approval of a substitute product.

## Local WSL setup

From the repository root:

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export EVIDENCE_LIBRARY_DIR="/mnt/c/Users/Aestival/Desktop/hvac-evidence-library"
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If `EVIDENCE_LIBRARY_DIR` is unset, storage defaults outside the repository at
`~/.local/share/hvac-bid-compliance-copilot/evidence-library`. The directory
contains `evidence.sqlite3` and UUID-named PDFs under `files/`. Back up both
together. Original upload filenames are metadata only and are never used as
filesystem paths.

Open `http://127.0.0.1:8000/` to upload, list, and search evidence through the
dashboard.

## REST API

Upload a real manufacturer manual:

```bash
curl -sS -X POST http://127.0.0.1:8000/evidence/documents \
  -F 'category=manufacturer_manual' \
  -F 'file=@/mnt/c/path/to/manufacturer-manual.pdf;type=application/pdf'
```

Example upload response:

```json
{
  "document_id": "ev_0123456789abcdef0123456789abcdef",
  "original_filename": "manufacturer-manual.pdf",
  "category": "manufacturer_manual",
  "uploaded_at": "2026-11-29T12:00:00Z",
  "page_count": 42,
  "sha256": "<content-sha256>",
  "byte_size": 1234567,
  "warnings": []
}
```

List documents or filter by category:

```bash
curl -sS http://127.0.0.1:8000/evidence/documents
curl -sS -G http://127.0.0.1:8000/evidence/documents \
  --data-urlencode 'category=manufacturer_manual'
```

Fetch one document, including page text and extractability status:

```bash
curl -sS http://127.0.0.1:8000/evidence/documents/ev_REPLACE_WITH_DOCUMENT_ID
```

Search all evidence or one document:

```bash
curl -sS -G http://127.0.0.1:8000/evidence/search \
  --data-urlencode 'query=R-32 refrigerant' \
  --data-urlencode 'category=manufacturer_manual' \
  --data-urlencode 'limit=20'

curl -sS -G http://127.0.0.1:8000/evidence/search \
  --data-urlencode 'query=cooling capacity' \
  --data-urlencode 'document_id=ev_REPLACE_WITH_DOCUMENT_ID'
```

Search results include `document_id`, original filename, category, physical
`source_page`, an exact `excerpt`, excerpt character offsets, a deterministic
score, and a ranking explanation. The offsets address the stored extracted page
text, not PDF byte positions.

Example search result:

```json
[
  {
    "document_id": "ev_0123456789abcdef0123456789abcdef",
    "original_filename": "manufacturer-manual.pdf",
    "category": "manufacturer_manual",
    "source_page": 17,
    "excerpt": "The unit uses R-32 refrigerant...",
    "start_char": 420,
    "end_char": 612,
    "score": 270,
    "ranking_explanation": "2/2 normalized query terms matched; 2 total occurrence(s); exact normalized phrase=yes"
  }
]
```

## Python tool interface

Future agent code can call the functions directly without HTTP:

```python
from app.evidence_library import (
    get_evidence_document,
    get_evidence_page,
    list_evidence_documents,
    search_evidence,
)

documents = list_evidence_documents(category="manufacturer_manual")
matches = search_evidence("R-32 refrigerant", limit=10)
document = get_evidence_document(documents[0].document_id)
page = get_evidence_page(document.document_id, 2)
```

All functions return Pydantic models. Search is case-insensitive and ranks
normalized token occurrences and exact normalized phrase matches. It performs
no LLM call, embedding lookup, or semantic inference.

## Privacy, safety, and limitations

- Keep `EVIDENCE_LIBRARY_DIR` outside Git and restrict its filesystem access to
  the intended local user. Stored PDFs and extracted page text are unencrypted
  at rest.
- The application has no authentication, authorization, deletion workflow,
  malware scanning, retention policy, or multi-user isolation. Bind it to
  `127.0.0.1` for the local demo.
- PDF text extraction uses `pypdf`. Empty or scanned pages remain explicitly
  unverified and require OCR or manual review; OCR is intentionally absent.
- Search is lexical. It can miss synonyms, tables with poor extraction order,
  hyphenation variants, and image-only specifications.
- A catalog match does not prove that equipment meets a tender requirement or
  that a committee approved a manufacturer, model, equal, or substitute.
- Uploads are limited to 20 MiB and PDFs only. Word, spreadsheet, and image
  evidence are outside this task.
- Do not commit real manuals, company qualifications, credentials, database
  files, extracted text, or locally generated search results.
