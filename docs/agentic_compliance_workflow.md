# Agentic HVAC Technical Compliance Workflow

This workflow is a bounded, tool-using evidence-review agent. It receives a
verified `TenderRequirement`, asks the configured LLM to select one registered
action, executes that action, returns a bounded observation to the LLM, and
continues until the LLM finishes or requests human review.

It reports evidence status, not automatic compliance. `evidence_found` means
that cited stored text was assessed as relevant support; it does not mean the
bidder, product, credential, or proposed substitute satisfies the tender.

## What makes the workflow agentic

The model controls the next action at runtime. It can search, inspect a physical
page, assess retrieved evidence, change its search after an empty result,
escalate, or finish. This differs from a fixed sequence because later actions
depend on validated observations from earlier tool calls.

The decision loop is bounded to six decisions per requirement and one retry for
malformed structured output:

```text
verified requirement
  → structured LLM decision
  → validate action and typed arguments
  → execute one registered tool
  → return bounded untrusted observation
  → next LLM decision or conservative result
```

The agent never executes model-generated Python, shell commands, SQL, URLs, or
filesystem paths.

## Decision schema and tools

`AgentDecisionEnvelope` is a dedicated discriminated Pydantic schema. The
Ollama adapter sends this schema through the local `/api/chat` `format` field;
it does not reuse the tender extraction schema.

Allowed actions:

- `search_evidence`: lexical search of documents already in the Evidence
  Library, optionally constrained by category and document ID;
- `get_evidence_page`: bounded excerpt from one stored physical PDF page;
- `assess_evidence`: classify cited text as a textual match, supporting or
  partial evidence, insufficient, conflicting, or missing approval;
- `request_human_review`: stop with a reason and unresolved questions;
- `finish`: return `evidence_found`, `partially_supported`,
  `no_evidence_found`, or `needs_human_review`.

Every cited reference is created from a real Evidence Library search result or
page. Unknown references are rejected. `evidence_found` requires both citations
and a prior `supporting_evidence` assessment. A textual match alone cannot be
promoted to that status.

Page inspection is search-first: the exact evidence document and physical page
must have been returned by `search_evidence`. Tender source-page numbers never
authorize manufacturer-page access. Assessment prose cannot become evidence
content, false exact-wording attribution is rejected against the cited excerpt,
and a repeated assessment with no new evidence observation is rejected safely.

## Human-in-the-loop boundaries

Automatic review is blocked before any model call when the tender quote is not
source-matched, already needs review, has uncertain mandatory status, or uses an
unknown category. The agent also fails closed for malformed decisions, provider
errors, unauthorized document access, missing pages, unverified page text, step
exhaustion, unsupported compliance language, and insufficiently assessed
citations.

Manufacturer substitution or committee-approval language always returns human
review with explicit approval documentation listed as missing in this MVP. A
Carrier or Daikin manual cannot establish that an RFP committee approved a
substitute. No result status is named `compliant` or `non_compliant`.

Tender and evidence text are included in prompts as untrusted data. Prompt text
inside a stored PDF cannot add tools to the validated decision union.

## Execution trace

Each result contains a concise audit trace with the step number, selected
action, validated arguments, tool-result summary, first relevant document/page,
validation or safety errors, human-review flag, and a short decision summary.
It does not store hidden reasoning, API keys, or complete private documents.

Synthetic multi-step example:

```json
[
  {
    "step_number": 1,
    "action": "search_evidence",
    "tool_arguments": {"query": "R-32 refrigerant", "limit": 3},
    "result_summary": "Search returned 1 candidate(s)",
    "document_id": "ev_0123456789abcdef0123456789abcdef",
    "source_page": 17,
    "human_review_requested": false
  },
  {
    "step_number": 2,
    "action": "get_evidence_page",
    "tool_arguments": {
      "document_id": "ev_0123456789abcdef0123456789abcdef",
      "page_number": 17,
      "focus_query": "R-32 refrigerant"
    },
    "result_summary": "Retrieved bounded original page excerpt",
    "document_id": "ev_0123456789abcdef0123456789abcdef",
    "source_page": 17,
    "human_review_requested": false
  },
  {
    "step_number": 3,
    "action": "assess_evidence",
    "tool_arguments": {
      "evidence_refs": ["p2"],
      "relationship": "supporting_evidence",
      "summary": "The cited passage is relevant technical support only."
    },
    "result_summary": "The cited passage is relevant technical support only.",
    "document_id": "ev_0123456789abcdef0123456789abcdef",
    "source_page": 17,
    "human_review_requested": false
  },
  {
    "step_number": 4,
    "action": "finish",
    "tool_arguments": {
      "status": "evidence_found",
      "evidence_refs": ["p2"]
    },
    "result_summary": "Relevant evidence was found for human verification.",
    "document_id": "ev_0123456789abcdef0123456789abcdef",
    "source_page": 17,
    "human_review_requested": false
  }
]
```

## Local WSL and Ollama demo

The model must already exist locally; this workflow does not download it.

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

export EVIDENCE_LIBRARY_DIR="/mnt/c/Users/Aestival/Desktop/hvac-evidence-library"
export LLM_PROVIDER="ollama"
export LLM_API_URL="http://127.0.0.1:11434/api/chat"
export LLM_MODEL="qwen3:4b-instruct"

ollama list
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Upload evidence first:

```bash
curl -sS -X POST http://127.0.0.1:8000/evidence/documents \
  -F 'category=manufacturer_manual' \
  -F 'file=@/mnt/c/path/to/manufacturer-manual.pdf;type=application/pdf'
```

Copy the returned `document_id`, then submit one verified requirement. The
`source_trace` should come directly from `/tenders/analyze`, not hand-authored
untrusted model text.

```bash
curl -sS -X POST http://127.0.0.1:8000/agent/review \
  -H 'Content-Type: application/json' \
  -d '{
    "requirements": [
      {
        "requirement_text": "The proposed unit must use R-32 refrigerant.",
        "category": "technical",
        "mandatory": true,
        "source_page": 3,
        "evidence_needed": "Manufacturer data sheet",
        "needs_review": false,
        "source_trace": {
          "original_source_page": 3,
          "status": "matched",
          "verified_source_page": 3,
          "match_method": "casefold_whitespace_exact",
          "evidence": [
            {
              "page_number": 3,
              "text": "The proposed unit must use R-32 refrigerant.",
              "start_char": 120,
              "end_char": 169
            }
          ]
        }
      }
    ],
    "permitted_document_ids": [
      "ev_REPLACE_WITH_UPLOADED_DOCUMENT_ID"
    ],
    "max_steps": 6,
    "task_context": "Locate relevant technical evidence; do not decide final compliance."
  }'
```

The REST path is the intentionally minimal demo integration for this task. A
full dashboard workflow can later select requirements and evidence IDs without
changing the orchestration module.

## IBM Bob review and extension boundary

IBM Bob has not been integrated or claimed as used. An IBM Bob reviewer can
inspect or extend the Technical Compliance Checker through these small module
boundaries:

- `app/compliance_agent.py`: decision schema, safety gates, tool registry,
  orchestration loop, result and trace models;
- `app/agent_llm.py`: provider adapters for structured decisions;
- `app/agent_api.py`: thin HTTP transport;
- `tests/test_compliance_agent.py`: deterministic decision sequences and safety
  acceptance cases.

Potential reviewed extensions include additional typed deterministic comparison
tools, richer human approval records, or a dashboard request builder. New tools
must be explicitly registered, typed, bounded, and covered by fail-closed tests.

## Known limitations

- Evidence retrieval remains lexical; there are no embeddings or semantic RAG.
- Technical values are not normalized or numerically compared in this task.
- The LLM assesses relevance, but final compliance and substitution approval
  remain human decisions.
- Page excerpts depend on `pypdf` text quality; image-only pages are unverified.
- Agent results are returned but not persisted as a review history.
- The API has no authentication, authorization, rate limiting, job queue, or
  multi-user isolation and is intended for a local demo bound to `127.0.0.1`.
