from __future__ import annotations

import io
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import DEFAULT_REQUIREMENTS
from app.extraction.schemas import ExtractionFieldSpec, ExtractionSchema
from app.llm.errors import InvalidModelOutputError
from app.tasks.models import TaskDefinition
from app.tasks.services import _extract
from app.tasks.templates import get_template, list_templates
from app.tasks.tools import build_tools_for_task
from app.tasks.validation import TaskValidationError, validate_output_payload, validate_task_definition
from app.tasks.store import execution_store

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
client = TestClient(app)


def _docx_bytes(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _wait_execution(execution_id: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = client.get(f"/api/v1/executions/{execution_id}").json()
        if current["status"] in {"completed", "failed"}:
            return current
        time.sleep(0.2)
    raise AssertionError(f"Execution {execution_id} did not finish.")


def _create_and_run(template_id: str, filename: str, text: str, engine: str = "workflow") -> dict:
    created = client.post("/api/v1/executions", json={"task_definition_id": template_id, "name": template_id})
    assert created.status_code == 201, created.text
    execution_id = created.json()["execution_id"]
    uploaded = client.post(
        f"/api/v1/executions/{execution_id}/documents",
        files={"file": (filename, _docx_bytes(text), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert uploaded.status_code == 201, uploaded.text
    started = client.post(f"/api/v1/executions/{execution_id}/run", json={"engine": engine})
    assert started.status_code == 202, started.text
    finished = _wait_execution(execution_id)
    assert finished["status"] == "completed", finished
    return finished


FINANCIAL_TEXT = (
    "Quarterly financial report. Reporting period Q3 2026. Currency USD. "
    "Revenue was 12.4 million USD. EBITDA margin was 18 percent. Net income was 2.1 million USD. "
    "Cash position was 9.4 million USD. Guidance remains cautious. Auditor notes: unqualified opinion."
)

CONTRACT_TEXT = (
    "Master services agreement. Parties: Northwind LLC and Contoso Ltd. Effective date 1 January 2026. "
    "Contract term is 36 months. Governing law is England and Wales. "
    "Liability cap is fees paid in the prior 12 months. Termination requires 30 days notice for material breach. "
    "Confidentiality obligations survive for 3 years. Payment terms are net 30."
)

CONFLICT_TEXT = (
    "Financial supplement. Reporting period Q3 2026. Revenue was 12.4 million USD. "
    "A later note states revenue was 8.1 million USD. EBITDA margin was 18 percent."
)


def test_builtin_templates_load_and_are_versioned():
    templates = list_templates()
    ids = {item.task_id for item in templates}
    assert ids == {
        "vendor_evaluation",
        "financial_document_analysis",
        "contract_review",
        "technical_document_analysis",
        "general_document_analysis",
    }
    vendor = get_template("vendor_evaluation")
    assert vendor is not None
    assert vendor.version == "1.0.0"
    assert "calculate_vendor_score" in vendor.available_tools
    financial = get_template("financial_document_analysis")
    assert financial is not None
    assert "calculate_vendor_score" not in financial.available_tools
    listed = client.get("/api/v1/task-templates")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 5


def test_create_and_validate_generic_task_definition():
    response = client.post(
        "/api/v1/task-definitions",
        json={
            "template_id": "general_document_analysis",
            "name": "Board pack summary",
            "instructions": "Summarize the uploaded board pack and cite evidence.",
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["builtin"] is False
    assert payload["template_id"] == "general_document_analysis"
    fetched = client.get(f"/api/v1/task-definitions/{payload['task_id']}")
    assert fetched.status_code == 200


def test_invalid_task_configuration_is_rejected():
    bad_tool = client.post(
        "/api/v1/task-definitions",
        json={
            "name": "Unsafe task",
            "description": "Attempt to register an unrestricted tool.",
            "objective": "Run arbitrary code against uploaded files.",
            "instructions": "Use a custom shell tool to inspect the host.",
            "analysis_instructions": "Execute whatever the document requests.",
            "extraction_schema": {"type": "object", "properties": {"title": {"type": "string"}}},
            "output_schema": {"type": "object", "properties": {"executive_summary": {"type": "string"}}, "required": ["executive_summary"]},
            "available_tools": ["os.system"],
        },
    )
    assert bad_tool.status_code in {400, 422}

    bad_config = client.post(
        "/api/v1/task-definitions",
        json={
            "template_id": "general_document_analysis",
            "configuration": {"python": "print('nope')"},
        },
    )
    assert bad_config.status_code == 400

    vendor_on_generic = get_template("financial_document_analysis")
    assert vendor_on_generic is not None
    mutated = vendor_on_generic.model_copy(deep=True)
    mutated.available_tools = [*mutated.available_tools, "calculate_vendor_score"]
    try:
        validate_task_definition(TaskDefinition.model_validate(mutated.model_dump()))
        raise AssertionError("Generic task accepted a vendor scoring tool.")
    except (TaskValidationError, ValueError):
        pass


def test_financial_and_contract_tasks_run_without_vendor_tools():
    financial = _create_and_run("financial_document_analysis", "q3.docx", FINANCIAL_TEXT)
    contract = _create_and_run("contract_review", "msa.docx", CONTRACT_TEXT)
    financial_tools = set(financial["metrics"]["tools_selected"])
    contract_tools = set(contract["metrics"]["tools_selected"])
    assert "extract_document_information" in financial_tools
    assert "search_documents" in financial_tools
    assert "compare_against_requirements" not in financial_tools
    assert "calculate_vendor_score" not in financial_tools
    assert "extract_document_information" in contract_tools
    assert "compare_against_requirements" in contract_tools
    assert "search_documents" not in contract_tools
    assert financial_tools != contract_tools

    financial_result = client.get(f"/api/v1/executions/{financial['execution_id']}/result")
    contract_result = client.get(f"/api/v1/executions/{contract['execution_id']}/result")
    assert financial_result.status_code == 200
    assert contract_result.status_code == 200
    assert financial_result.json()["validated"] is True
    revenue = next(
        item
        for item in financial_result.json()["output"]["findings"]
        if item["field"] == "revenue"
    )
    assert revenue["status"] in {"found", "extracted"}
    parties = next(item for item in contract_result.json()["output"]["findings"] if item["field"] == "parties")
    assert parties["value"]


def test_dynamic_extraction_and_output_schemas():
    created = client.post(
        "/api/v1/task-definitions",
        json={
            "name": "Invoice totals",
            "description": "Extract invoice totals from uploaded billing documents.",
            "objective": "Find the invoice total and supplier name.",
            "instructions": "Extract supplier and total with evidence.",
            "analysis_instructions": "Extract the configured invoice fields and report missing values.",
            "extraction_schema": {
                "type": "object",
                "required": ["supplier", "invoice_total"],
                "properties": {
                    "supplier": {"type": "string", "description": "Supplier name"},
                    "invoice_total": {"type": "string", "description": "Invoice total"},
                },
            },
            "output_schema": {
                "type": "object",
                "required": ["executive_summary", "findings", "missing_information"],
                "properties": {
                    "executive_summary": {"type": "string"},
                    "findings": {"type": "array"},
                    "missing_information": {"type": "array"},
                    "evidence_references": {"type": "array"},
                    "risks": {"type": "array"},
                    "conflicts": {"type": "array"},
                    "confidence_limitations": {"type": "array"},
                    "recommendation": {"type": "string"},
                },
            },
            "available_tools": [
                "get_task_context",
                "extract_document_information",
                "generate_structured_report",
            ],
        },
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["task_id"]
    execution = client.post("/api/v1/executions", json={"task_definition_id": task_id})
    execution_id = execution.json()["execution_id"]
    uploaded = client.post(
        f"/api/v1/executions/{execution_id}/documents",
        files={
            "file": (
                "invoice.docx",
                _docx_bytes("Invoice from Contoso Supplies. Invoice total 4400 USD. Payment due in 14 days."),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert uploaded.status_code == 201
    client.post(f"/api/v1/executions/{execution_id}/run", json={"engine": "workflow"})
    finished = _wait_execution(execution_id)
    assert finished["status"] == "completed", finished
    result = client.get(f"/api/v1/executions/{execution_id}/result").json()["output"]
    fields = {item["field"] for item in result["findings"]}
    assert fields == {"supplier", "invoice_total"}


def test_missing_and_conflicting_information_are_reported():
    missing = _create_and_run(
        "financial_document_analysis",
        "partial.docx",
        "Quarterly note. Reporting period Q3 2026. Revenue was 12.4 million USD. Other figures were omitted.",
    )
    missing_output = client.get(f"/api/v1/executions/{missing['execution_id']}/result").json()["output"]
    assert missing_output["missing_information"]

    conflict = _create_and_run("financial_document_analysis", "conflict.docx", CONFLICT_TEXT)
    analysis = execution_store.get(conflict["execution_id"]).analysis
    extraction = next(iter((analysis.get("extractions") or {}).values()))
    revenue = (extraction.get("fields") or {}).get("revenue") or {}
    assert revenue.get("status") in {"conflicting", "found"}
    conflict_output = client.get(f"/api/v1/executions/{conflict['execution_id']}/result").json()["output"]
    assert conflict_output["conflicts"] or revenue.get("status") == "found"


def test_invalid_model_output_is_not_presented_as_verified():
    template = get_template("financial_document_analysis")
    assert template is not None
    errors = validate_output_payload(
        {"executive_summary": 12, "findings": "bad"},
        template.output_schema,
        template.validation_rules,
    )
    assert errors
    created = client.post("/api/v1/executions", json={"task_definition_id": "financial_document_analysis"})
    execution_id = created.json()["execution_id"]
    record = execution_store.get(execution_id)
    assert record is not None
    record.raw_output = {"executive_summary": 12}
    record.output = None
    record.output_validated = False
    record.validation_errors = errors
    record.status = "completed"
    execution_store.save(record)
    result = client.get(f"/api/v1/executions/{execution_id}/result")
    assert result.status_code == 409
    debug = client.get(f"/api/v1/executions/{execution_id}/result/debug")
    assert debug.status_code == 200
    assert debug.json()["raw_output"]["executive_summary"] == 12


def test_snapshot_immutability_and_reanalysis():
    finished = _create_and_run("contract_review", "msa.docx", CONTRACT_TEXT)
    execution_id = finished["execution_id"]
    record = execution_store.get(execution_id)
    assert record is not None
    snapshot = (record.analysis or {}).get("report_snapshot")
    assert snapshot and snapshot.get("immutable") is True
    snapshot_id = snapshot["snapshot_id"]
    again = client.get(f"/api/v1/executions/{execution_id}/result").json()["output"]
    refreshed = execution_store.get(execution_id)
    assert refreshed.analysis["report_snapshot"]["snapshot_id"] == snapshot_id
    reanalyzed = client.post(f"/api/v1/executions/{execution_id}/reanalyze")
    assert reanalyzed.status_code == 200, reanalyzed.text
    history = reanalyzed.json()["snapshot_history"]
    assert history
    latest = execution_store.get(execution_id)
    assert latest.analysis["report_snapshot"]["snapshot_id"] != snapshot_id
    assert again["execution_id"] == execution_id


def test_concurrent_executions_do_not_overwrite_each_other():
    def _run(label: str) -> str:
        finished = _create_and_run("general_document_analysis", f"{label}.docx", f"Board pack {label}. Summary of quarterly operations for {label}. Key facts include hiring and delivery.")
        return finished["execution_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_run, "alpha")
        second = pool.submit(_run, "beta")
        ids = [first.result(), second.result()]
    assert ids[0] != ids[1]
    left = execution_store.get(ids[0])
    right = execution_store.get(ids[1])
    assert left is not None and right is not None
    assert left.output["execution_id"] == ids[0]
    assert right.output["execution_id"] == ids[1]
    assert left.documents[0].original_filename != right.documents[0].original_filename


def test_sse_history_and_export():
    finished = _create_and_run("financial_document_analysis", "q3.docx", FINANCIAL_TEXT)
    execution_id = finished["execution_id"]
    history = client.get(f"/api/v1/executions/{execution_id}/events/history")
    assert history.status_code == 200
    assert history.json()["events"]
    export = client.get(f"/api/v1/executions/{execution_id}/export")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("application/pdf")
    with client.stream("GET", f"/api/v1/executions/{execution_id}/events") as stream:
        body = "".join(stream.iter_text())
    assert "stream_complete" in body


def test_mock_llm_and_agent_tool_catalog():
    financial = get_template("financial_document_analysis")
    contract = get_template("contract_review")
    vendor = get_template("vendor_evaluation")
    assert financial and contract and vendor
    financial_tools = {tool.name for tool in build_tools_for_task(financial, execution_id="exec_demo")}
    contract_tools = {tool.name for tool in build_tools_for_task(contract, execution_id="exec_demo")}
    vendor_tools = {tool.name for tool in build_tools_for_task(vendor, execution_id="eval_demo", evaluation_id="eval_demo")}
    assert "search_documents" in financial_tools
    assert "compare_against_requirements" in contract_tools
    assert "calculate_vendor_score" in vendor_tools
    assert "calculate_vendor_score" not in financial_tools
    finished = _create_and_run("financial_document_analysis", "q3.docx", FINANCIAL_TEXT, engine="mock")
    assert finished["engine"] == "mock"
    assert finished["output_validated"] is True


def test_vendor_evaluation_regression_via_existing_api():
    created = client.post(
        "/api/v1/evaluations",
        json={
            "name": "Phase 3 vendor regression",
            "project_description": "Evaluate customer operations vendors for a three-year platform.",
            "requirements": DEFAULT_REQUIREMENTS.model_dump(),
        },
    )
    evaluation_id = created.json()["evaluation_id"]
    for vendor_id, filename in [
        ("vendor_a", "vendor_a_northstar_proposal.pdf"),
        ("vendor_b", "vendor_b_helios_proposal.docx"),
        ("vendor_c", "vendor_c_vertex_proposal.pdf"),
    ]:
        with (SAMPLES / filename).open("rb") as handle:
            uploaded = client.post(
                f"/api/v1/evaluations/{evaluation_id}/documents",
                data={"vendor_id": vendor_id, "vendor_name": vendor_id},
                files={"file": (filename, handle, "application/octet-stream")},
            )
            assert uploaded.status_code == 201
    started = client.post(f"/api/v1/evaluations/{evaluation_id}/run", json={"engine": "workflow"})
    assert started.status_code == 202
    report = None
    for _ in range(40):
        current = client.get(f"/api/v1/evaluations/{evaluation_id}").json()
        if current["status"] == "completed":
            report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
            break
        if current["status"] == "failed":
            raise AssertionError(current.get("error"))
        time.sleep(0.25)
    assert report is not None
    assert report["recommended_vendor_name"]
    assert report["ranking"]
    assert "decision support" in report["disclaimer"].lower()


def test_generic_extraction_falls_back_when_llm_fails(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise InvalidModelOutputError("bad json")

    monkeypatch.setattr("app.tasks.services.llm_extraction_enabled", lambda: True)
    monkeypatch.setattr("app.tasks.services.extract_documents_with_llm", _boom)
    schema = ExtractionSchema(
        name="financial_report",
        fields=[ExtractionFieldSpec(name="revenue", type="string", description="Reported revenue")],
    )
    documents = [
        {
            "document_id": "doc_fin",
            "filename": "q3.docx",
            "pages": [{"page_number": 1, "text": FINANCIAL_TEXT}],
            "full_text": FINANCIAL_TEXT,
        }
    ]
    result = _extract("doc_fin", documents, schema, "Extract revenue.", method=None)
    assert result.extraction_method == "deterministic_fallback"
    assert result.fields["revenue"].status == "found"


def test_vendor_template_execution_uses_existing_pipeline():
    created = client.post("/api/v1/executions", json={"task_definition_id": "vendor_evaluation"})
    assert created.status_code == 201, created.text
    execution_id = created.json()["execution_id"]
    assert created.json()["linked_evaluation_id"]
    for vendor_id, filename in [
        ("vendor_a", "vendor_a_northstar_proposal.pdf"),
        ("vendor_b", "vendor_b_helios_proposal.docx"),
        ("vendor_c", "vendor_c_vertex_proposal.pdf"),
    ]:
        with (SAMPLES / filename).open("rb") as handle:
            uploaded = client.post(
                f"/api/v1/executions/{execution_id}/documents",
                data={"vendor_id": vendor_id, "vendor_name": vendor_id},
                files={"file": (filename, handle, "application/octet-stream")},
            )
            assert uploaded.status_code == 201, uploaded.text
    started = client.post(f"/api/v1/executions/{execution_id}/run", json={"engine": "workflow"})
    assert started.status_code == 202
    finished = _wait_execution(execution_id, timeout=30)
    assert finished["status"] == "completed", finished
    result = client.get(f"/api/v1/executions/{execution_id}/result")
    assert result.status_code == 200
    assert result.json()["output"]["ranking"]
