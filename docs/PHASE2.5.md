# Phase 2.5 — Reliability, Consistency & Generalization Readiness

This phase hardens the Phase 2 LLM analysis path. It does not start Phase 3 generic task configuration, and it does not change the business scoring formula.

The application remains a vendor-evaluation decision-support system. Shared extraction, comparison, risk, and evidence services were tested with additional document types, but that does not mean arbitrary tasks are supported.

## 1. Reliability review findings

| Area | Finding |
| --- | --- |
| Report generation | Completed analysis could be treated as stale and silently re-extracted when `technical_capabilities` was empty. Repeated report generation could therefore consume a different analysis than the first report. |
| Scoring inputs | `calculate_vendor_score` could run before risks were stored, so the risk criterion could be scored against an empty list and later change after risk analysis. |
| Snapshots | Extraction, comparison, risk, and evidence results were stored as mutable `analysis` dictionaries without provenance, prompt version, schema version, or freeze semantics. |
| Evidence | A single supporting excerpt could mark a claim `supported` or `contradicted` without searching remaining pages and documents. Deterministic verification also kept only the best excerpt. |
| Risks | Unknown categories were mapped to `operational`. Duplicate titles were only partly filtered. Risk IDs depended on raw titles and were not snapshotted for regeneration. Generic risks without evidence could survive. |
| Concurrency | `EvaluationStore.update` was already locked, but tools often did get-modify-`save` on a stale record. `execute_tool` cache/count updates were racy. Report generation could start while other tools were still writing analysis. |
| Observability | Token usage was recorded only when callers remembered to do so. Latency, retries, success/failure, tool identity, and cost were not persisted per Azure call. Cost was never estimated because pricing was not configured. |
| Generalization | `extract_documents_with_llm` already accepted a schema, but vendor evaluation always used the default vendor schema. There were no tests for financial reports, contracts, or technical specifications. |

## 2. Root causes and fixes

### Evaluation reproducibility

**Root cause.** Analysis lived in one mutable dictionary. Report generation filled gaps and could replace an existing extraction. Scoring recomputed from whatever was currently in the store.

**Fix.**
- Each completed stage is stored as an immutable stage snapshot with provenance: model, deployment, prompt version, schema version, analysis mode, method, and timestamps.
- Report generation freezes one `report_snapshot` and scores only that snapshot.
- Repeated report generation reuses the frozen snapshot and does not re-run completed extraction, comparison, risk, or evidence.
- `POST /api/v1/evaluations/{id}/reanalyze` archives the previous snapshot, then runs a fresh analysis. History is retained.

Deterministic outputs: document text extraction, excerpt validation, weight normalization, mandatory checks, scoring, ranking, and report assembly from a snapshot.

Model-dependent outputs: LLM extraction, semantic comparison, risk analysis, and evidence judgement.

Hybrid outputs: LLM results after deterministic source validation or fallback.

### Evidence verification

**Root cause.** Verification trusted the cited excerpt set. One supporting sentence could hide a contradiction on another page or document.

**Fix.** `collect_claim_sources` searches every relevant page, keeps document ID and page number, and classifies supporting, contradicting, and context-dependent excerpts. `reconcile_claim_status` then:
- uses `conflicting` when sources disagree
- uses `contradicted` when sources consistently contradict the claim
- uses `inconclusive` when the available evidence cannot establish the claim
- never treats one supporting excerpt as proof that contradictory information does not exist elsewhere

### Risk analysis

**Root cause.** Category fallback defaulted to `operational`. Deduplication was title-based and incomplete. High-severity items without evidence were downgraded, but generic items could remain.

**Fix.**
- Infer meaningful categories from title, description, and field when the model returns a weak label.
- Drop generic, non-actionable risks that have neither evidence nor uncertainty.
- Require evidence or an explicit uncertainty explanation.
- Classify `confirmed`, `potential`, and `missing_information`.
- Generate stable IDs from vendor, normalized title, category, and field.
- Reuse snapshotted risks on report regeneration so IDs stay stable.

### Parallel execution

**Root cause.** Independent vendor tools could write analysis concurrently through full-record saves. Dependent tools could observe incomplete analysis. Identical tool calls could both miss the cache.

**Fix.**
- Stage coordinator: independent vendor extracts may run together; compare/risk/score/evidence/report wait for required completed stages.
- Scoring waits for extraction, comparison, and risks.
- Report generation waits for in-flight analysis, completes only missing stages, then freezes one snapshot.
- Store writes for completion metrics use field-level updates so they do not clobber concurrent analysis.
- Identical concurrent tool calls wait for the in-flight owner and reuse the cached result.

Dependency rules:

```text
extract(vendor)           independent across vendors
compare(vendor)           depends on extract(vendor)
risks(vendor)             depends on extract(vendor)
score(vendor)             depends on extract, compare, and risks
evidence                  depends on extractions
report                    depends on extract, compare, risks, and evidence
```

### Observability

**Root cause.** `AzureLLMService` returned usage to callers, but persistence was optional and incomplete.

**Fix.** Every `complete_structured` call records operation name, deployment, token usage when Azure provides it, latency, retry count, success/failure, evaluation, and tool. Estimated cost is stored only when both per-million-token prices are configured and token counts are present. Missing usage is recorded as unavailable. Tokens and costs are not fabricated.

## 3. Updated architecture and data flow

```text
CrewAI / workflow tools
    | execute_tool (per-eval cache, identical-call coalescing)
    v
Analysis services
    | wait for dependency stages
    | reuse completed immutable stage snapshot unless force/reanalyze
    v
LLM services --> AzureLLMService.complete_structured
    | persist llm_operations + llm_metrics
    v
EvaluationRecord.analysis
    | stage_results.{extractions,comparisons,risks,evidence}
    | report_snapshot (immutable scoring input)
    | snapshot_history
    | llm_operations / llm_usage / llm_metrics
    v
Deterministic scoring + report assembly
```

Scoring still uses the existing formula. The change is that every vendor score in a report is computed from the same frozen snapshot.

## 4. Files changed

- `backend/app/services/analysis.py`
- `backend/app/services/snapshots.py` (new)
- `backend/app/services/dependencies.py` (new)
- `backend/app/services/llm_evidence.py`
- `backend/app/services/llm_risks.py`
- `backend/app/services/evidence.py`
- `backend/app/services/risks.py`
- `backend/app/services/llm_extraction.py`
- `backend/app/extraction/evidence.py`
- `backend/app/llm/service.py`
- `backend/app/llm/usage.py`
- `backend/app/llm/context.py` (new)
- `backend/app/llm/versions.py` (new)
- `backend/app/tools/runtime.py`
- `backend/app/store.py`
- `backend/app/schemas.py`
- `backend/app/config.py`
- `backend/app/api/routes.py`
- `backend/app/execution.py`
- `backend/app/workflow/baseline.py`
- `backend/app/agents/runner.py`
- `backend/app/agents/mock_runner.py`
- `backend/tests/test_phase25_reliability.py` (new)
- `.env.example`
- `docs/ARCHITECTURE.md`
- `docs/PHASE2.5.md`
- `README.md`

## 5. Test results

```text
90 passed
```

The previous suite had 75 tests. Phase 2.5 added 15 tests covering:
- repeated report generation
- snapshot consistency
- conflicting evidence across documents
- contradictions across pages
- concurrent tool execution
- stable risk IDs
- token usage aggregation
- LLM failure without fabricated tokens
- non-vendor document extraction

No labeled accuracy benchmark was run. These tests check consistency, fallback, and source handling. They do not measure extraction or verification accuracy.

## 6. Performance measurements

Latest measured execution path: workflow baseline with `MOCK_LLM=true` on the three sample vendor documents.

| Tool | Aggregated duration |
| --- | --- |
| `generate_decision_report` | 34 ms |
| `compare_vendor_capabilities` | 29 ms |
| `extract_vendor_proposal` | 28 ms |
| `calculate_vendor_score` | 26 ms |
| `analyze_vendor_risks` | 24 ms |
| `verify_evidence` | 22 ms |
| `get_business_requirements` | 2 ms |

Workflow duration: 280 ms. End-to-end wait including polling: 426 ms. No Azure calls were made, so token usage and cost were not applicable.

On the live LLM path, extraction is expected to be the main latency contributor because it issues one Azure request per document chunk. Comparison, risk, and evidence then add one request per vendor or claim batch. That expectation is architectural; this Phase 2.5 run did not capture a live Azure timing sample, so no LLM latency ranking is claimed from production traffic.

## 7. Remaining limitations

- The store lock is in-process. Multiple Uvicorn workers would need a cross-process lock.
- Evidence aggregation is deterministic and subject-based. It can miss contradictions phrased without the expected subject terms.
- Risk quality still depends on the model. The post-processor can drop generic items and stabilize IDs, but it cannot guarantee expert-level risk judgement.
- Re-analysis is available through the API. The frontend was not redesigned to expose it.
- Cost estimates remain unavailable until `AZURE_OPENAI_INPUT_USD_PER_1M_TOKENS` and `AZURE_OPENAI_OUTPUT_USD_PER_1M_TOKENS` are configured.
- Shared LLM services can extract from non-vendor schemas in tests. The product workflow, scoring rules, and UI are still vendor-evaluation specific.
- No labeled dataset was used, so no accuracy claim is made.

## 8. Readiness assessment for Phase 3

The current architecture is ready to start Phase 3 design work on generic task configuration, with these conditions:

- Phase 3 should treat extraction schemas, analysis instructions, and snapshot provenance as first-class configuration.
- Scoring must continue to consume one frozen analysis snapshot.
- Generic task support should not be claimed until task configuration is implemented and tested.
- Live Azure evaluations should be re-measured after Phase 3 to confirm latency and token aggregation under real model calls.

Phase 3 was not started.
