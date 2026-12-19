# Phase 3 migration plan

This plan was written after inspecting the Phase 2.5 vendor-evaluation application. Implementation follows this sequence and preserves snapshot, dependency, telemetry, security, and evidence-validation behavior.

## Reusable components

- `backend/app/documents/` — upload validation, PDF/DOCX/XLSX text extraction, chunking
- `backend/app/extraction/` — schema-driven LLM extraction, merge, excerpt validation
- `backend/app/services/snapshots.py`, `dependencies.py` — immutable stages, freeze, archive, waits
- `backend/app/tools/runtime.py` — timeouts, max calls, duplicate-call cache, coalescing
- `backend/app/llm/` — Azure client, retries, token/latency telemetry
- `backend/app/store.py`, `events.py` — locked JSON persistence and SSE
- `backend/app/security.py` — filename sanitization and untrusted-document wrapping
- Shared React building blocks: `Layout`, `SectionCard`, live timeline, API client

## Vendor-specific components

- `EvaluationRecord`, vendor facts, scores, and `DecisionReport`
- `/api/v1/evaluations` lifecycle and PDF decision report
- Vendor extraction adapter, scoring, ranking, mandatory-requirement rules
- CrewAI tools named around vendors, vendor prompts, sequential vendor workflow
- Dashboard, New Evaluation, and vendor report pages

## Implementation sequence

1. TaskDefinition model, schema validation, and built-in templates
2. Generic execution store and APIs, keeping `/evaluations` unchanged
3. Generic tools plus retained vendor scoring tools
4. Task-aware CrewAI runner, mock runner, and bounded workflow
5. Output validation for every task type
6. Frontend template selection and shared execution/result views
7. Regression tests, three-task demonstration, and Phase 3 notes

Vendor Evaluation remains the existing evaluation pipeline. Financial and contract tasks must not use vendor scoring or eligibility logic.
