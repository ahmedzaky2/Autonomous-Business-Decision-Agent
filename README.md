# Autonomous Business Decision Agent

CrewAI and Azure OpenAI task platform with Vendor Evaluation as a built-in template.

## Objective

The objective of this application is to run evidence-based analysis tasks over uploaded documents. Vendor Evaluation remains the specialized built-in template for comparing proposals against stated requirements.

A user can:

- select a built-in task template or create a validated task definition
- define mandatory requirements, scoring criteria, and weights for Vendor Evaluation
- upload PDF, DOCX, or XLSX documents
- extract structured facts using the task extraction schema
- compare findings, review risks, and verify claims against page-level excerpts
- review a validated structured result, including the vendor ranking report when that template is used

The system recommends a vendor for human review. It does **not** approve procurement, award a contract, sign an agreement, or authorize payment. The cheapest proposal is never selected on price alone.

## Screenshots

### Dashboard

The dashboard shows evaluation activity, configurable setup areas, and recent recommendations.

![Evaluation dashboard](docs/images/dashboard.png)

![Recent evaluations](docs/images/dashboard-recent.png)

### New evaluation

Create an evaluation, edit requirements, set weights, and upload vendor documents.

![New evaluation](docs/images/new-evaluation.png)

![Mandatory requirements](docs/images/mandatory-requirements.png)

![Vendors and documents](docs/images/vendors-documents.png)

### Live execution

The live page streams backend events. Tool calls are shown separately from agent summaries.

![Live agent execution](docs/images/live-execution.png)

![Execution timeline](docs/images/live-timeline.png)

### Decision report

The report shows the recommendation, ranking, scores, risks, and evidence excerpts. A vendor that fails a mandatory requirement can still appear in the score table, but it is marked not award-eligible.

![Decision report](docs/images/decision-report.png)

![Vendor ranking](docs/images/vendor-ranking.png)

![Score comparison](docs/images/score-charts.png)

![Evidence excerpts](docs/images/evidence.png)

## What the app does

1. Captures the business request and evaluation rules.
2. Treats uploaded documents as the source of truth.
3. Extracts vendor facts such as capabilities, pricing, SLA, support, RTO, and RPO.
4. Checks mandatory requirements before award eligibility.
5. Scores vendors with deterministic rules, not LLM arithmetic.
6. Records risks, missing information, and evidence status.
7. Generates a decision report and PDF export.

## Architecture

```text
React dashboard
    | REST + SSE
FastAPI backend
    |-- evaluation store and task execution store
    |-- task templates and validated task definitions
    |-- document extraction
    |-- generic analysis tools and vendor scoring tools
    |-- CrewAI agent tools
    '-- sequential workflow baseline
Azure OpenAI, backend only
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

Phase 1 LLM extraction notes: [docs/PHASE1.md](docs/PHASE1.md)

Phase 2.5 reliability notes: [docs/PHASE2.5.md](docs/PHASE2.5.md)

Phase 3 generic task platform notes: [docs/PHASE3.md](docs/PHASE3.md)

## Quick start

Full install and run steps: [docs/SETUP.md](docs/SETUP.md)

Prerequisites: Python 3.11, Node.js 20+, and Azure OpenAI credentials unless `MOCK_LLM=true`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
cd frontend
npm install
cd ..
```

Start the backend:

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal:

```powershell
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173).

## Demo flow

1. Create a new evaluation, or open New Task and select a template.
2. Upload sample proposals from `samples/`, or use `financial_q3_report.docx` and `contract_msa_northwind.docx`.
3. Start the CrewAI run or the workflow baseline.
4. Inspect the live timeline, extracted facts, evidence, and validated result.

Default sample set:

- Vendor A: `vendor_a_northstar_proposal.pdf`
- Vendor B: `vendor_b_helios_proposal.docx`
- Vendor C: `vendor_c_vertex_proposal.pdf`

Document-platform sample set:

- `Vendor_A_Northstar_Digital_Solutions.pdf`
- `Vendor_B_BluePeak_Enterprise_Technologies.pdf`
- `Vendor_C_Crestline_Systems_Group.pdf`

Scenario notes: [docs/DEMO.md](docs/DEMO.md)

## Tests

```powershell
$env:PYTHONPATH = "backend"
$env:MOCK_LLM = "true"
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend
npm test
```

## Documentation

- [Setup and run guide](docs/SETUP.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Phase 2.5 reliability](docs/PHASE2.5.md)
- [Phase 3 generic task platform](docs/PHASE3.md)
- [Demo scenarios](docs/DEMO.md)
