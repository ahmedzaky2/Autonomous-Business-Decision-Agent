# Autonomous Business Decision Agent

CrewAI and Azure OpenAI decision-support app for vendor evaluation.

## Objective

The objective of this application is to help a business user compare vendor proposals against stated requirements and produce an evidence-based recommendation.

A user can:

- define mandatory requirements, scoring criteria, and weights
- upload vendor proposals as PDF, DOCX, or XLSX files
- extract structured facts from those documents
- compare technical capability, price, SLA, and risk
- verify claims against page-level excerpts
- review a ranked recommendation with trade-offs and missing information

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
    |-- local evaluation store
    |-- document extraction
    |-- scoring, risks, evidence, report
    |-- CrewAI agent tools
    '-- sequential workflow baseline
Azure OpenAI, backend only
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

Phase 1 LLM extraction notes: [docs/PHASE1.md](docs/PHASE1.md)

Phase 2.5 reliability notes: [docs/PHASE2.5.md](docs/PHASE2.5.md)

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

1. Create a new evaluation.
2. Upload sample proposals from `samples/`.
3. Start the CrewAI run or the workflow baseline.
4. Inspect the live timeline, mandatory failures, evidence, and report.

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
- [Demo scenarios](docs/DEMO.md)
