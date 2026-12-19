# Autonomous Business Decision Agent

Generic CrewAI task platform with Admin sign-in, document-backed analysis, and Vendor Evaluation as a built-in template.

This README describes the application as implemented. It does not claim OCR, public registration, multi-user roles, arbitrary tool execution, or universal custom-agent support.

## 1. Project overview

The application runs evidence-based analysis over uploaded PDF, DOCX, and XLSX documents. An administrator signs in, selects a task template or creates a validated custom task definition, uploads documents, and reviews a validated structured result.

Vendor Evaluation remains a specialized template. It compares proposals against mandatory requirements and weighted criteria, then recommends a vendor for human review. The system does **not** approve procurement, award a contract, sign an agreement, or authorize payment. The cheapest proposal is never selected on price alone.

## 2. Main features

- Admin sign-in with a single environment-configured account
- Dashboard metrics from persisted executions and evaluations
- Built-in templates: Vendor Evaluation, Financial Document Analysis, Contract Review, Technical Document Analysis, General Document Analysis
- Validated custom task definitions with caller-supplied extraction fields
- PDF, DOCX, and XLSX upload and page-aware text extraction
- CrewAI single-agent runs and a sequential workflow baseline
- Live SSE execution timelines
- Evidence excerpts, PDF export, and re-analysis
- JSON file persistence for evaluations, task definitions, and executions

## 3. Current architecture

```text
React UI
    | cookie session + CSRF + REST + SSE
FastAPI
    |-- Admin authentication
    |-- /evaluations                 Vendor Evaluation API
    |-- /task-templates, /task-definitions, /executions
    |-- JSON stores and uploaded files
    |-- document extraction
    |-- generic tools and vendor scoring tools
    |-- CrewAI single-agent runner
    '-- sequential workflow baseline
Azure OpenAI, backend only
```

Reliability controls retained from earlier phases include immutable stage snapshots, dependency waits, tool timeouts, duplicate-call protection, evidence validation, and LLM telemetry.

## 4. Frontend and backend technologies

| Layer | Stack |
| --- | --- |
| Frontend | React 19, React Router, Vite, Tailwind CSS, Recharts, Vitest |
| Backend | FastAPI, Uvicorn, Pydantic, CrewAI 1.15.54, bcrypt |
| Documents | PyMuPDF, python-docx, openpyxl, pandas |
| Export | ReportLab |
| Model provider | Azure OpenAI, unless `MOCK_LLM=true` |

## 5. Repository structure

```text
backend/app/            FastAPI application, auth, tasks, tools, extraction
backend/tests/          Backend unit, API, auth, and regression tests
frontend/src/           React pages, auth shell, and UI tests
data/                   Local JSON records and uploads (created at runtime)
samples/                Vendor, financial, contract, and technical sample documents
docs/                   Architecture and phase notes
.env.example            Documented configuration placeholders
```

## 6. Authentication design

There is one Admin account. Public registration is not implemented.

1. The browser requests `GET /api/v1/auth/csrf`. The backend sets a readable CSRF cookie.
2. `POST /api/v1/auth/login` verifies the username and a bcrypt hash of `ADMIN_PASSWORD`.
3. On success the backend sets an HttpOnly session cookie and a fresh CSRF cookie.
4. Later API calls send the session cookie automatically. Mutating calls also send `X-CSRF-Token`.
5. `GET /api/v1/auth/me` restores the session after refresh.
6. `POST /api/v1/auth/logout` deletes the server session and clears cookies.

Unauthenticated access to protected APIs returns HTTP 401. Failed CSRF checks return HTTP 403. Repeated failed logins return HTTP 429. Passwords are never returned by the API, written to frontend code, or stored in `localStorage`.

SSE works with the same HttpOnly cookie. The live page opens `EventSource` with credentials.

This is a local/internal demo control, not a production identity platform.

## 7. Admin account setup

Copy `.env.example` to `.env` and set:

```text
ADMIN_USERNAME=admin
ADMIN_PASSWORD=choose-a-strong-local-password
AUTH_SECRET_KEY=choose-a-long-random-secret
```

The application refuses to start if these values are missing. It does not fall back to default credentials. In production, placeholder values and short secrets are rejected.

Sign in at `/signin` with the username and password from `.env`.

## 8. Environment variables

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development` or `production`. Production enables secure cookies. |
| `ADMIN_USERNAME` | Admin username |
| `ADMIN_PASSWORD` | Admin password, hashed at startup |
| `AUTH_SECRET_KEY` | Secret used to sign session cookies |
| `SESSION_TTL_SECONDS` | Session lifetime. Default 8 hours. |
| `LOGIN_MAX_ATTEMPTS` | Failed login limit before lockout |
| `LOGIN_LOCKOUT_SECONDS` | Lockout window |
| `MOCK_LLM` | `true` runs without Azure OpenAI |
| `AZURE_OPENAI_*` | Backend Azure OpenAI configuration |
| `EXTRACTION_MODE` / `ANALYSIS_MODE` | `auto`, `llm`, or `deterministic` |
| `DATA_DIR` | JSON and upload directory |
| `CORS_ORIGINS` | Allowed browser origins |
| `MAX_UPLOAD_MB` / `ALLOWED_EXTENSIONS` | Upload limits |

See `.env.example` for the full list.

## 9. Installation prerequisites

- Python 3.11
- Node.js 20 or later
- Azure OpenAI credentials unless `MOCK_LLM=true`

## 10. Backend setup and startup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
```

Edit `.env`, then start the backend from the project root:

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Health check, which does not require sign-in:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

## 11. Frontend setup and startup

```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Vite proxies `/api` to port 8000.

## 12. How to sign in

1. Start the backend and frontend.
2. Open the app. Unauthenticated users are sent to Sign In.
3. Enter `ADMIN_USERNAME` and `ADMIN_PASSWORD`.
4. After success the dashboard loads and the header shows the Admin username.
5. Use Logout to end the session.

## 13. How to create and run a task

1. Open **New Task**.
2. Select a template, or choose **Custom Task** and define extraction fields.
3. Review or edit the task name and instructions.
4. Upload one or more PDF, DOCX, or XLSX files.
5. Choose CrewAI or the workflow baseline.
6. Start the task, watch the live timeline, then open the validated report.

Vendor Evaluation still uses the specialized setup at `/evaluations/new` for vendors, mandatory requirements, criteria, and weights.

## 14. Supported task templates

| Template | Status | Notes |
| --- | --- | --- |
| Vendor Evaluation | Implemented | Specialized extraction, mandatory checks, deterministic scoring, ranking, and decision report |
| Financial Document Analysis | Implemented | Extract figures, flag missing or conflicting amounts, summarize risks |
| Contract Review | Implemented | Review parties, obligations, liability, and termination language |
| Technical Document Analysis | Implemented | Extract capabilities, constraints, and security characteristics |
| General Document Analysis | Implemented | Extract requested facts, evidence, gaps, and limitations |
| Custom Task | Implemented with limits | Creates a validated task definition and uses generic tools only. Custom Python, shell, or user-supplied tools are rejected. |

Three demonstrated generic templates do not mean arbitrary task understanding.

## 15. How document extraction works

Uploads are validated, stored under `data/uploads/`, and parsed locally:

- PDF text is extracted with PyMuPDF
- DOCX text is extracted with python-docx
- XLSX sheets are converted to page-like text

Scanned PDFs without extractable text are rejected as insufficient. OCR is not implemented. Extracted text is treated as untrusted source data.

## 16. How CrewAI agents and tools work

Each run uses one CrewAI agent. The runner receives the selected task definition and only the tools listed on that definition.

Generic tools: `get_task_context`, `search_documents`, `extract_document_information`, `compare_against_requirements`, `analyze_risks`, `verify_evidence`, `generate_structured_report`.

Vendor tools remain available only to Vendor Evaluation: requirements lookup, proposal extraction, capability comparison, risk analysis, deterministic scoring, mandatory checks, ranking, and decision-report generation.

The workflow baseline uses a bounded, template-specific tool plan. Live CrewAI tool choice still depends on the model.

## 17. Where Azure OpenAI is configured

Azure settings live in `.env` and are read only by the backend:

- `AZURE_OPENAI_ENDPOINT`
- `AZURE_OPENAI_API_KEY`
- `AZURE_OPENAI_API_VERSION`
- `AZURE_OPENAI_DEPLOYMENT_NAME`
- `AZURE_OPENAI_MODEL`
- `AZURE_OPENAI_API_STYLE`

The React app never receives the API key. Set `MOCK_LLM=true` to run without Azure.

## 18. LLM extraction, comparison, risk analysis, and evidence verification

When Azure is configured and the corresponding mode is `auto` or `llm`:

- extraction asks the model for schema fields and source excerpts
- comparison and risk analysis use the extracted facts and document text
- evidence verification checks claims against stored excerpts

If an LLM call fails, the backend falls back to deterministic extraction or analysis and records the fallback. Mock mode uses deterministic keyword matching for generic fields.

## 19. LLM reasoning versus deterministic calculations

The model can extract facts, compare language, draft findings, and summarize risks. It does not award a vendor or invent a final score.

Vendor scores, mandatory pass/fail results, ranking, and award eligibility are calculated by deterministic backend rules. Generic reports show validated structured output. Unvalidated model output is not presented as a verified result.

## 20. JSON persistence structure

```text
data/evaluations/{evaluation_id}.json
data/task_definitions/{task_id}.json
data/task_executions/{execution_id}.json
data/uploads/{evaluation_or_execution_id}/
```

Task definitions are versioned. Executions keep documents, status, events, snapshots, telemetry, validated output, raw output for debugging, warnings, and errors. There is no database.

## 21. SSE execution events

Live pages subscribe to:

- `/api/v1/evaluations/{evaluation_id}/events`
- `/api/v1/executions/{execution_id}/events`

The stream replays stored events, then sends tool, agent, heartbeat, completion, and failure events. The UI does not invent progress percentages.

## 22. Tests

Backend:

```powershell
$env:PYTHONPATH = "backend"
$env:MOCK_LLM = "true"
.\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Frontend:

```powershell
cd frontend
npm test
```

## 23. Test data and the Phase 3 test pack

Vendor samples:

- `samples/vendor_a_northstar_proposal.pdf`
- `samples/vendor_b_helios_proposal.docx`
- `samples/vendor_c_vertex_proposal.pdf`

Document-platform vendor samples:

- `samples/Vendor_A_Northstar_Digital_Solutions.pdf`
- `samples/Vendor_B_BluePeak_Enterprise_Technologies.pdf`
- `samples/Vendor_C_Crestline_Systems_Group.pdf`

Phase 3 generic samples:

- `samples/financial_q3_report.docx`
- `samples/contract_msa_northwind.docx`
- `samples/technical_api_spec.docx`

Additional fixtures include conflict, injection, pricing, and scanned-unsupported files.

## 24. Current limitations

- One Admin account; no user management, roles, or invitations
- In-memory sessions; a backend restart signs the Admin out
- No OCR
- Generic mock extraction is keyword-based
- Custom tasks cannot add new tools or execute code
- Store locking is in-process
- Generic PDF export is a structured dump
- The three demonstrated generic scenarios are not a universal accuracy benchmark

## 25. Security considerations

- Keep `.env` local and out of git
- Use a strong Admin password and a random `AUTH_SECRET_KEY`
- Session cookies are HttpOnly; production cookies are marked Secure
- CSRF protection is required for cookie-authenticated mutations
- Login attempts are rate-limited
- Uploaded documents are untrusted input
- This demo is not a production-hardened identity or multi-tenant system

## 26. Troubleshooting

| Problem | What to check |
| --- | --- |
| Backend fails at startup | Missing `ADMIN_*` / `AUTH_SECRET_KEY`, Azure settings, or set `MOCK_LLM=true` |
| Sign-in fails | Username and password in `.env`; wait if login is locked after repeated failures |
| API returns 401 | Sign in again; the session may have expired or the backend restarted |
| API returns 403 | Refresh the page so a CSRF cookie is issued |
| Frontend cannot load tasks | Backend is running on port 8000 |
| Upload rejected | Use `.pdf`, `.docx`, or `.xlsx` under the configured size limit |
| Scanned PDF has no text | OCR is not available |
| SSE stops after logout or expiry | Sign in again, then reopen the live page |

## Additional notes

Phase 3 design notes: [docs/PHASE3.md](docs/PHASE3.md)

Phase 3.5 plan: [docs/PHASE3.5-PLAN.md](docs/PHASE3.5-PLAN.md)

Architecture notes from the original vendor-evaluation design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

Setup guide: [SETUP.md](SETUP.md)
