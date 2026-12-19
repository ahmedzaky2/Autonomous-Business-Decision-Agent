# Architecture and Implementation Plan

## Environment findings

| Item | Finding |
| --- | --- |
| OS | Windows 10 |
| Default Python | 3.13.11 (base Miniconda) |
| Selected runtime | Python 3.11.15 (`authorship311`) |
| CrewAI support | `>=3.10,<3.14`; target CrewAI 1.15.x |
| Node / npm | 24.13.1 / 11.8.0 |
| Azure endpoint | Reachable |
| Deployment | `gpt-5.6-sol` is listed and callable |
| Chat Completions | Works with `max_completion_tokens` |
| Responses API | Works (`LLM_API_STYLE=responses`) |
| Temperature | `0.2` rejected; only default `1` is supported |

Deployment name and model name happen to match in this sandbox. The application still treats them as separate settings.

## Product boundary

This system is decision support for vendor evaluation. It can recommend a vendor with evidence. It cannot approve procurement, sign contracts, or execute payments.

The cheapest vendor is never selected by price alone. Ranking uses mandatory requirements first, then weighted criteria, then risk and evidence quality.

## High-level design

```text
React dashboard
    | REST + SSE
FastAPI API
    |-- Evaluation store (local JSON + uploaded files)
    |-- Document pipeline (PDF/DOCX/XLSX, page-aware, untrusted data)
    |-- Deterministic services (extract facts, compare, score, risks, evidence, report)
    |-- CrewAI single-agent runner
    |-- Traditional sequential workflow baseline
    '-- Benchmark runner
Azure OpenAI (backend only)
```

Security, file validation, scoring, mandatory-requirement checks, evidence verification, and report schema validation stay outside the LLM.

## Agent design

One CrewAI agent, one task, one crew.

The agent:
- reads the business request
- inspects available vendors and documents
- chooses tools and order
- observes results
- decides whether more investigation is needed
- produces a recommendation that is later validated against structured analysis

The agent is bounded by `max_iter`, max tool calls, per-tool timeout, overall execution timeout, and duplicate-call detection.

Tools wrap deterministic Python services. Numerical scores are computed only by the scoring service.

## Execution and streaming

`POST /run` returns immediately. Work continues in a background thread. The runner writes real events to the evaluation store. `GET /events` streams those events with SSE. The UI renders only stored events, never fabricated timeline steps.

## Document processing

Uploads are validated by extension, size, and file signature. Files are stored under opaque IDs. Extracted text is treated as untrusted business data and wrapped so it cannot override system instructions. Scanned or empty PDFs return an explicit unsupported status. No OCR is claimed.

## Scoring

Weights are normalized if they do not already sum to 1. Mandatory failures are tracked separately. Missing financial or SLA data reduces confidence and can apply a documented penalty. A vendor that fails a mandatory requirement cannot be ranked as fully compliant.

## Analysis snapshots and scoring consistency

Completed extraction, comparison, risk, and evidence results are stored as immutable stage snapshots with model, deployment, prompt version, schema version, analysis mode, and timestamps. Report generation freezes one `report_snapshot` and scores only that snapshot. Repeated report generation reuses the frozen analysis. Explicit re-analysis archives the previous snapshot instead of destroying it.

Independent vendor extractions may run concurrently. Comparison, risk analysis, scoring, evidence verification, and report generation wait for their required completed stages.

## Observability

Every `AzureLLMService` operation records latency, retries, success or failure, and token usage when Azure returns it. Estimated cost is stored only when pricing configuration and token counts are both available.

## Mock mode

`MOCK_LLM=true` runs the same tools, scoring, report schema, SSE events, and APIs without Azure. Unit tests use this mode.

## Implementation sequence

1. Backend config, store, document pipeline, deterministic services
2. Seven CrewAI tools and single-agent runner
3. REST API, background execution, SSE
4. Traditional workflow and benchmark
5. React dashboard, live trace, report, PDF export
6. Sample vendor documents, scenarios, tests, README
