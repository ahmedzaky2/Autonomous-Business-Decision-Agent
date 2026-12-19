# Phase 3 — Generic AI Task Platform

Phase 3 generalizes the vendor-evaluation application into a task execution platform. Vendor Evaluation remains a built-in template and keeps the existing `/api/v1/evaluations` contract, deterministic scoring, ranking, snapshots, and report behavior.

This phase demonstrates three task types. It does not claim universal document understanding or arbitrary-task support.

## 1. Before / after architecture

### Before

```text
React vendor dashboard
    | REST + SSE
FastAPI /evaluations
    |-- Evaluation store
    |-- Vendor extraction, comparison, scoring, risks, evidence, report
    |-- CrewAI vendor tools
    '-- Sequential vendor workflow
```

### After

```text
React dashboard
    |-- Vendor Evaluation screens (unchanged specialized flow)
    '-- Generic task screens (templates, executions, results)
        | REST + SSE
FastAPI
    |-- /evaluations          existing vendor API
    |-- /task-templates
    |-- /task-definitions
    '-- /executions           generic lifecycle
            |-- Task definition store (versioned JSON)
            |-- Task execution store (isolated per execution_id)
            |-- Generic tools + retained vendor tools
            |-- CrewAI single-agent runner scoped to TaskDefinition
            '-- Bounded template-aware workflow / mock path
Shared reliability layer
    snapshots, dependencies, tool runtime, evidence validation, LLM telemetry
```

## 2. Generic task data model

`TaskDefinition` is independent of vendor evaluation and includes:

- `task_id`, `name`, `description`, `objective`, `instructions`
- `input_types`
- `extraction_schema`, `analysis_instructions`
- `available_tools`
- `output_schema`, `validation_rules`, `configuration`
- `version`, `created_at`, `updated_at`

Schemas are JSON Schema objects or the existing field-list representation. Configuration is validated. Unknown tools, executable configuration keys, and vendor scoring tools on generic tasks are rejected. User-supplied Python, shell, or custom tool source is not accepted.

## 3. Template architecture

Built-in templates:

| Template | Domain | Distinguishing tools |
| --- | --- | --- |
| Vendor Evaluation | vendor | vendor extraction, scoring, mandatory checks, ranking, decision report |
| Financial Document Analysis | generic | search, extract, risks, evidence, structured report |
| Contract Review | generic | extract, compare against requirements, risks, evidence, structured report |
| Technical Document Analysis | generic | extract, compare, evidence, structured report |
| General Document Analysis | generic | search, extract, evidence, structured report |

Vendor Evaluation keeps mandatory requirements, deterministic scoring, ranking, and the existing report. Generic tasks do not use vendor scoring or eligibility logic.

## 4. CrewAI execution flow

The runner receives a `TaskDefinition` and builds only the tools listed on that definition.

The agent is given:

- task objective and instructions
- available documents
- extraction schema
- allowed tools
- output schema
- previous stage results

The live CrewAI path still lets the agent choose tools and order. The mock/workflow path uses a bounded, template-specific tool plan rather than one universal sequence. Limits retained from Phase 2.5: max iterations, execution timeout, tool timeout, duplicate-call protection, dependency waits, structured tool validation, LLM telemetry, and immutable snapshots.

The architecture remains one agent. Multi-agent orchestration was not introduced.

## 5. Tool catalog and dependency model

Generic tools:

- `get_task_context`
- `extract_document_information`
- `search_documents`
- `compare_against_requirements`
- `analyze_risks`
- `verify_evidence`
- `generate_structured_report`

Vendor-specific tools retained:

- `get_business_requirements`
- `extract_vendor_proposal`
- `compare_vendor_capabilities`
- `analyze_vendor_risks`
- `calculate_vendor_score`
- `evaluate_mandatory_vendor_requirements`
- `rank_vendors`
- `generate_decision_report`

Generic dependencies:

```text
extract(document)     independent across documents
compare               depends on extract
risks                 depends on extract
evidence              depends on extract
report                depends on extract and any required later stages
```

Vendor dependencies remain the Phase 2.5 rules. Tool execution is scoped to the evaluation or execution ID.

## 6. Persistence and API changes

New records:

- `data/task_definitions/{task_id}.json` plus version files
- `data/task_executions/{execution_id}.json`

A task execution tracks definition ID/version, documents, status, stage snapshots, tool events, LLM telemetry, validated output, raw output for debugging, errors, warnings, and timestamps.

New APIs:

- `GET /api/v1/task-templates`
- `GET/POST /api/v1/task-definitions`
- `POST/GET /api/v1/executions`
- document upload, run, SSE, status, validated result, debug raw output, export, reanalyze

Existing `/api/v1/evaluations` routes are unchanged. Storage remains file-backed behind store classes so a database implementation can replace JSON later.

Different executions write separate files and tool-runtime state. They do not share analysis dictionaries.

## 7. Frontend changes

- Dashboard lists generic executions and keeps the vendor evaluation list.
- `/tasks/new` selects a template, edits instructions, and uploads documents.
- Vendor Evaluation still opens the existing specialized setup at `/evaluations/new`.
- Shared live timeline works for both evaluations and executions.
- Generic result page shows validated findings, risks, missing information, and evidence.
- Internal system prompts are not exposed.

## 8. Demonstration scenarios

Measured with `MOCK_LLM=true` and the workflow engine. No Azure calls were made.

### Vendor Evaluation

Existing evaluation API, three sample proposals, workflow engine.

- Status: completed
- Duration: 301 ms
- Recommended vendor: Helios Digital
- Tools: `get_business_requirements`, `extract_vendor_proposal`, `compare_vendor_capabilities`, `analyze_vendor_risks`, `calculate_vendor_score`, `verify_evidence`, `generate_decision_report`
- Token usage: none; workflow path did not call the LLM

### Financial Document Analysis

Document: `samples/financial_q3_report.docx`

- Status: completed, output validated
- Duration: 49 ms
- Tools: `get_task_context`, `search_documents`, `extract_document_information`, `analyze_risks`, `verify_evidence`, `generate_structured_report`
- Extracted fields included `revenue = Revenue was 12.4 million USD.` and `currency = Currency USD.`
- Token usage: none

### Contract Review

Document: `samples/contract_msa_northwind.docx`

- Status: completed, output validated
- Duration: 48 ms
- Tools: `get_task_context`, `extract_document_information`, `compare_against_requirements`, `analyze_risks`, `verify_evidence`, `generate_structured_report`
- Extracted fields included parties, term, liability cap, and termination
- Token usage: none

The financial plan used document search and did not use requirement comparison. The contract plan used requirement comparison and did not use document search. Neither generic task used vendor scoring tools.

## 9. Regression test results

```text
backend: 104 passed
frontend: 6 passed
frontend build: succeeded
```

The previous backend suite had 90 tests. Phase 3 added 14 tests covering task definitions, templates, generic execution, schemas, tool catalogs, missing/conflicting information, evidence/output validation, snapshots, concurrent executions, SSE, export, mock mode, LLM fallback, and vendor regression.

## 10. Performance and token telemetry

The demonstration runs used the deterministic workflow/mock path. Token counts were recorded as unavailable or zero because no LLM call was made. Cost was not estimated.

Generic mock extraction currently uses schema keyword matching. Live Azure extraction remains available when `MOCK_LLM=false`, with the existing fallback to deterministic extraction if the model call fails.

## 11. Remaining limitations

- Three demonstrated task types do not prove arbitrary task support.
- Mock/deterministic generic extraction is keyword-based and can miss paraphrases.
- Evidence verification can mark a field `not_found` when the claim text does not closely match the source sentence, even if extraction stored the excerpt.
- The mock/workflow path uses a template-specific bounded plan. Live CrewAI tool choice still depends on the model.
- Store locking remains in-process.
- Generic PDF export is a structured dump, not a designed decision-report layout.
- Re-analysis is available through the API; the generic UI does not yet expose a dedicated re-analyze control.
- No labeled accuracy benchmark was run.
