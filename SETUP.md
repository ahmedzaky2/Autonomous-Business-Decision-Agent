# Setup and Run Guide

This guide explains how to install dependencies and start the Autonomous Business Decision Agent on Windows.

The app has two processes:

- FastAPI backend on `http://127.0.0.1:8000`
- React frontend on `http://127.0.0.1:5173`

Use two terminals. Keep both processes running while you use the UI.

## 1. Prerequisites

Install:

| Tool | Version used by this project |
| --- | --- |
| Python | 3.11 |
| Node.js | 20 or later |
| npm | Included with Node.js |

Confirm the tools:

```powershell
python --version
node --version
npm --version
```

Azure OpenAI is required for a live CrewAI run. Tests and local demo runs can use `MOCK_LLM=true` and do not need Azure.

## 2. Open the project

```powershell
cd C:\Users\Ahmed.Zsayed\Documents\Autonomous-Business-Decision-Agent
```

If the project is stored elsewhere, use that folder instead.

## 3. Create the Python environment

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

If PowerShell blocks activation, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## 4. Install backend dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

This installs FastAPI, Uvicorn, CrewAI, PDF/DOCX/XLSX readers, and the test tools listed in `backend/requirements.txt`.

## 5. Install frontend dependencies

```powershell
cd frontend
npm install
cd ..
```

This installs React, Vite, Tailwind, and the frontend test tools listed in `frontend/package.json`.

## 6. Configure environment variables

Copy the example file and edit the copy:

```powershell
Copy-Item .env.example .env
```

Set at least:

```text
ADMIN_USERNAME=admin
ADMIN_PASSWORD=choose-a-strong-local-password
AUTH_SECRET_KEY=choose-a-long-random-secret
MOCK_LLM=false
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-key
AZURE_OPENAI_API_VERSION=2025-04-01-preview
AZURE_OPENAI_DEPLOYMENT_NAME=your-deployment-name
AZURE_OPENAI_MODEL=your-model-name
AZURE_OPENAI_API_STYLE=responses
AZURE_OPENAI_TEMPERATURE=1
```

Notes:

- Keep `.env` local. Do not commit real keys.
- The Azure deployment name can differ from the model name.
- This sandbox model currently accepts temperature `1`.
- Azure credentials stay on the backend. The React app never receives the API key.

To run without Azure:

```text
MOCK_LLM=true
```

## 7. Generate sample vendor documents

Sample proposals already exist in `samples/`. Recreate them if needed:

```powershell
.\.venv\Scripts\python.exe scripts\generate_samples.py
```

Useful files:

| File | Use |
| --- | --- |
| `samples/vendor_a_northstar_proposal.pdf` | Default demo Vendor A |
| `samples/vendor_b_helios_proposal.docx` | Default demo Vendor B |
| `samples/vendor_c_vertex_proposal.pdf` | Default demo Vendor C |
| `samples/Vendor_A_Northstar_Digital_Solutions.pdf` | Document-platform Vendor A |
| `samples/Vendor_B_BluePeak_Enterprise_Technologies.pdf` | Document-platform Vendor B |
| `samples/Vendor_C_Crestline_Systems_Group.pdf` | Document-platform Vendor C |

## 8. Start the backend

From the project root:

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

For development reload:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Check health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

Expected result:

```json
{"status":"ok"}
```

API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

## 9. Start the frontend

In a second terminal:

```powershell
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173).

The Vite dev server proxies `/api` to the backend on port 8000.

## 10. Use the app

1. Sign in with the Admin account from `.env`.
2. Open New Task and select a template, or open Vendor Evaluation setup.
3. For Vendor Evaluation, keep or edit mandatory requirements, criteria, and weights.
4. Upload PDF, DOCX, or XLSX documents.
5. Start the run.
6. Watch the live execution timeline.
7. Open the validated report, inspect evidence, and export PDF.

The report is decision support only. It does not approve procurement, award a contract, or authorize payment.

## 11. Run tests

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

## 12. Production frontend build

```powershell
cd frontend
npm run build
npm run preview
```

The backend still needs to be running for API calls.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Backend fails at startup | `.env` values, Admin credentials, Azure deployment name, or set `MOCK_LLM=true` |
| Sign-in fails | `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` |
| Frontend cannot load evaluations | Backend is running on port 8000 and the Admin session is active |
| Port already in use | Stop the old process, or change the port and CORS origin |
| Upload rejected | Use `.pdf`, `.docx`, or `.xlsx` under 15 MB |
| Scanned PDF has no text | The app does not run OCR; upload a text PDF, DOCX, or XLSX |
| CrewAI run fails | Confirm Azure settings, then inspect the live timeline and backend logs |

## Related docs

- [README.md](../README.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [DEMO.md](DEMO.md)
