# Agentic AI HVAC Bid Intelligence & Compliance Copilot

[![Backend CI](https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot/actions/workflows/backend-tests.yml/badge.svg?branch=main)](https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot/actions/workflows/backend-tests.yml)

A **human-in-the-loop AI application** that helps heating, ventilation, and air conditioning (HVAC) bid teams turn tender PDFs into structured requirements, retrieve supporting documents, and review evidence with traceable citations.

Developed as a two-person team project for the **IBM SkillsBuild AI Experiential Learning Lab — Fall 2026**. The integrated local MVP includes a tender analysis pipeline, persistent evidence library, bounded LLM agent, review dashboard, and downloadable reports.

**Validation milestone:** [330 passing backend tests and 93.55% coverage with branch measurement enabled](https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot/pull/37). CI enforces a 90% coverage threshold.

## Problem and approach

HVAC contractors must review lengthy solicitations, identify mandatory clauses and technical requirements, locate supporting product and qualification documents, and resolve inconsistencies before submitting a bid. Manual review is time-consuming, and missing or misinterpreted evidence can create costly errors.

The project was scoped around feedback from six bid-preparation staff. Rather than attempting to generate an entire bid or make final compliance decisions, the MVP prioritizes evidence retrieval, source verification, and human review.

> Use AI for interpretation, deterministic software for validation, and human judgment for high-risk decisions.

## Implemented features

| Component | Functionality |
| --- | --- |
| Tender analyzer | Extracts and classifies PDF requirements; separates actionable candidates, review items, contextual notices, and excluded content. Flags ambiguous requirements and conflicting procurement dates. |
| Source tracing | Verifies extracted quotations against original parser page text, preserving physical page numbers, exact excerpts, character offsets, and explicit missing or ambiguous match statuses. |
| Evidence library | Ingests manufacturer manuals and other evidence PDFs into local storage and SQLite; supports deterministic keyword search with page-level citations. |
| Agentic evidence review | Uses an LLM to select typed tools dynamically, inspect retrieved evidence, assess relevance, and escalate insufficient or uncertain support. |
| Web dashboard | Provides tender analysis, evidence uploads and search, requirement and document selection, and review results with execution traces. |
| Report export | Downloads deterministic JSON and standalone HTML evidence-review reports containing citations, missing evidence, and human-review reasons. |

## Architecture

```mermaid
flowchart TD
    T["Tender PDF"] --> P["PDF parsing and LLM extraction"]
    P --> V["Validation, classification and source tracing"]
    V --> D["FastAPI web dashboard"]
    E["Evidence PDFs"] --> L["SQLite evidence library and local PDF storage"]
    D -->|"Verified requirements and permitted document IDs"| A["Bounded LLM agent"]
    A -->|"Validated tool requests"| R["Evidence search and page inspection"]
    R --> L
    L --> R
    R -->|"Bounded observations"| A
    A -->|"Citations, status and trace"| D
    D --> H["Human review"]
    D --> X["JSON and HTML reports"]
```

### What makes the agent agentic?

Instead of following a fixed retrieval sequence, the model selects its next action based on observations from previous tool calls. Each decision is validated against a dedicated Pydantic schema before execution.

| Registered action | Purpose |
| --- | --- |
| `search_evidence` | Find relevant text in permitted evidence documents. |
| `get_evidence_page` | Inspect a physical PDF page discovered by a prior search. |
| `assess_evidence` | Assess the relationship between retrieved text and a requirement. |
| `request_human_review` | Escalate unresolved questions or missing evidence. |
| `finish` | Return a conservative evidence status and citations. |

The loop is limited to six decisions per requirement, with one retry for malformed structured output. The default review statuses are `evidence_found`, `partially_supported`, `no_evidence_found`, and `needs_human_review`.

Safety controls include a tool allowlist, permitted document IDs, search-first page access, citation validation, repeated-assessment rejection, and conservative handling of invalid decisions or missing approval documentation. Uploaded document text is treated as untrusted data, not executable instructions.

**Evidence found does not mean compliance proven.** A source match verifies textual provenance; a relevant manufacturer excerpt does not establish technical equivalence, committee approval, or final bid compliance.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Backend and API | Python 3.12, FastAPI, Uvicorn, Pydantic, HTTPX |
| AI application | Ollama structured JSON output, configurable OpenAI-compatible provider, custom tool-using LLM decision loop |
| Document processing and storage | pypdf, SQLite, local PDF storage, deterministic lexical retrieval |
| Frontend and reporting | HTML, CSS, JavaScript, JSON and standalone HTML reports |
| Software quality | pytest, pytest-cov, GitHub Actions, Git, Agile development |

## Quick start

### Prerequisites

- Python 3.12 (the version used by CI).
- A running Ollama instance accessible from your shell, with a compatible model already installed. The project demo used `qwen3:4b-instruct`.
- Text-extractable tender and evidence PDFs that you are authorized to use.

### Run locally (Linux, macOS, or WSL)

```bash
git clone https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot.git
cd hvac-bid-compliance-copilot/backend

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export LLM_PROVIDER="ollama"
export LLM_API_URL="http://127.0.0.1:11434/api/chat"
export LLM_MODEL="qwen3:4b-instruct"
export EVIDENCE_LIBRARY_DIR="$HOME/.local/share/hvac-bid-compliance-copilot/evidence-library"

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Set `LLM_MODEL` to the exact model installed in your Ollama instance. The app does not download models. For an alternative provider, configure `LLM_PROVIDER=openai-compatible`, the provider's chat completions endpoint, model, and `LLM_API_KEY` locally. Never commit API keys.

- Dashboard: <http://127.0.0.1:8000/>
- Interactive API documentation: <http://127.0.0.1:8000/docs>

### Try the workflow

1. Upload a tender PDF and analyze a selected page range (start with a few pages).
2. Inspect document coverage, extracted requirements, source traces, the review queue, and date conflicts.
3. Upload one or more evidence PDFs, such as manufacturer technical manuals, and try keyword search.
4. Select up to five verified actionable requirements and the evidence documents that the agent is permitted to inspect.
5. Run agent review; inspect citations, missing evidence, action traces, and human-review reasons.
6. Download the JSON or HTML report for further manual review.

PDF uploads are limited to 20 MiB. Tender analysis accepts up to 50 selected pages and 100,000 extracted characters per request. Scanned or unreadable pages are not silently treated as verified.

### Main API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/tenders/analyze` | Analyze a tender PDF and optional page range. |
| POST | `/evidence/documents` | Upload an evidence PDF. |
| GET | `/evidence/documents` | List stored evidence documents. |
| GET | `/evidence/search` | Search stored page text. |
| POST | `/agent/review` | Run bounded evidence review. |
| POST | `/reports/review.json` | Export a structured review report. |
| POST | `/reports/review.html` | Export a standalone HTML report. |

## Testing and evaluation

Run the same backend test command used by GitHub Actions from `backend/`:

```bash
python -m pytest tests -v \
  --cov=app \
  --cov-branch \
  --cov-report=term-missing \
  --cov-fail-under=90
```

The [reliability-hardening milestone (PR #37)](https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot/pull/37) recorded **330 passing tests** and **93.55% coverage with branch measurement enabled**, including regression tests for invalid evidence attribution, page access before search, repeated assessments, and unsupported compliance claims. See [the main-branch CI run](https://github.com/Zihao-Zhang-00/hvac-bid-compliance-copilot/actions/runs/46346282539).

Tests cover extraction and classification, provenance, evidence persistence and search, structured agent decisions, API integration, and report generation. Deterministic tests exercise agent behavior without requiring live model inference; passing tests do not establish model accuracy on unseen tenders.

The repository also includes a real-world dataset audit and reviewed-label evaluation workflow for assessing requirement relevance and mandatory-item retention. No unverified accuracy, time-saving, or compliance-rate claims are made.

## Repository guide

| Path | Responsibility |
| --- | --- |
| [`backend/app/main.py`](backend/app/main.py) | FastAPI entry point |
| [`backend/app/tender_analysis.py`](backend/app/tender_analysis.py) | Tender analysis pipeline |
| [`backend/app/requirement_provenance.py`](backend/app/requirement_provenance.py) | Requirement source tracing |
| [`backend/app/evidence_library.py`](backend/app/evidence_library.py) | Persistent evidence storage and retrieval |
| [`backend/app/compliance_agent.py`](backend/app/compliance_agent.py) | Typed agent decisions, tools, safety gates and orchestration |
| [`backend/app/agent_llm.py`](backend/app/agent_llm.py) | LLM provider adapters |
| [`backend/app/static/dashboard.html`](backend/app/static/dashboard.html) | Browser-based review interface |
| [`backend/app/review_report.py`](backend/app/review_report.py) | JSON and HTML report generation |
| [`backend/tests/`](backend/tests/) | Automated backend tests |
| [`docs/`](docs/) | Technical specifications and reproducible workflows |

Further reading: [Tender analysis](docs/tender_analysis_dashboard.md), [source tracing contract](docs/us05-source-tracing.md), [evidence library](docs/evidence_library.md), [agent workflow](docs/agentic_compliance_workflow.md), and [dataset audit](docs/real_world_dataset.md). Some guides document earlier implementation milestones; this README describes the integrated MVP.

## Limitations and responsible use

- Retrieval is lexical, not embedding-based or semantic RAG. OCR and automatic technical parameter normalization/comparison are not implemented.
- Evidence status is advisory. Final compliance, product substitution approval, personnel assignment, pricing, signatures, bid generation and submission remain outside the automated workflow.
- The local prototype has no authentication, multi-user isolation, or persisted agent-review history; it is not intended for public production deployment.
- Keep private tenders, personnel credentials, company documents, evidence-library storage, generated reports, and API keys outside Git. Local evidence is not encrypted by the application.
- The implemented runtime uses the custom Python agent and configured LLM provider; IBM Bob and watsonx Orchestrate are not integrated runtime components.

## Project context

Built by Team Multibasket as part of the IBM SkillsBuild AI Experiential Learning Lab (Fall 2026), using feature branches, pull requests, code review, and automated CI. This is an educational project, not an official IBM product.

