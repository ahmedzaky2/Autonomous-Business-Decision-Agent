from __future__ import annotations

import json
import queue

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from app.config import get_settings
from app.documents.extractor import extract_document
from app.documents.validator import UploadValidationError, validate_upload
from app.schemas import (
    DEFAULT_REQUIREMENTS,
    EvaluationRecord,
    VendorRef,
    new_id,
)
from app.security import sanitize_filename
from app.services.pdf_export import export_report_pdf
from app.services.requirements import canonicalize_requirements
from app.store import store
from app.tasks.execution import start_task_job
from app.tasks.export import export_task_result
from app.tasks.models import (
    TaskDefinition,
    TaskDefinitionCreate,
    TaskDocumentRecord,
    TaskExecutionCreate,
    TaskExecutionRecord,
    TaskRunRequest,
)
from app.tasks.services import load_definition, reanalyze_execution
from app.tasks.store import definition_store, execution_store
from app.tasks.templates import get_template, list_templates
from app.tasks.validation import TaskValidationError, validate_configuration, validate_task_definition
from app.runtime import subscribe_runtime, unsubscribe_runtime, get_runtime_record

router = APIRouter(prefix="/api/v1")


def seed_templates() -> None:
    for template in list_templates():
        if definition_store.get(template.task_id) is None:
            definition_store.save(template)


def _definition_or_404(task_id: str) -> TaskDefinition:
    seed_templates()
    record = definition_store.get(task_id) or get_template(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Task definition not found.")
    return record


def _execution_or_404(execution_id: str) -> TaskExecutionRecord:
    record = execution_store.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Task execution not found.")
    return record


@router.get("/task-templates")
def task_templates() -> dict:
    seed_templates()
    return {"items": [item.model_dump() for item in list_templates()]}


@router.get("/task-definitions")
def list_task_definitions() -> dict:
    seed_templates()
    stored = {item.task_id: item for item in definition_store.list()}
    for template in list_templates():
        stored.setdefault(template.task_id, template)
    return {"items": [item.model_dump() for item in stored.values()]}


@router.post("/task-definitions", status_code=201)
def create_task_definition(payload: TaskDefinitionCreate) -> dict:
    seed_templates()
    if payload.template_id:
        base = get_template(payload.template_id)
        if base is None:
            raise HTTPException(status_code=404, detail="Template not found.")
        data = base.model_dump()
        data["builtin"] = False
        data["task_id"] = new_id("task")
        data["template_id"] = payload.template_id
        for field in (
            "name",
            "description",
            "objective",
            "instructions",
            "analysis_instructions",
            "extraction_schema",
            "output_schema",
            "available_tools",
            "input_types",
        ):
            value = getattr(payload, field)
            if value is not None:
                data[field] = value
        if payload.validation_rules is not None:
            data["validation_rules"] = [item.model_dump() for item in payload.validation_rules]
        if payload.configuration is not None:
            data["configuration"] = {**data.get("configuration", {}), **payload.configuration}
    else:
        if not payload.name or not payload.extraction_schema or not payload.output_schema:
            raise HTTPException(status_code=400, detail="Custom tasks require a name, extraction schema, and output schema.")
        data = {
            "task_id": new_id("task"),
            "name": payload.name,
            "description": payload.description or payload.name,
            "objective": payload.objective or payload.instructions or payload.name,
            "instructions": payload.instructions or payload.objective or payload.name,
            "analysis_instructions": payload.analysis_instructions or payload.instructions or "Extract, verify, and report.",
            "extraction_schema": payload.extraction_schema,
            "output_schema": payload.output_schema,
            "available_tools": payload.available_tools
            or [
                "get_task_context",
                "extract_document_information",
                "verify_evidence",
                "generate_structured_report",
            ],
            "validation_rules": [item.model_dump() for item in (payload.validation_rules or [])],
            "configuration": payload.configuration or {},
            "input_types": payload.input_types or [".pdf", ".docx", ".xlsx"],
            "domain": "generic",
            "builtin": False,
        }
    try:
        definition = validate_task_definition(TaskDefinition.model_validate(data))
        definition.configuration = validate_configuration(definition.configuration)
    except (TaskValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    definition_store.save(definition)
    return definition.model_dump()


@router.get("/task-definitions/{task_id}")
def get_task_definition(task_id: str) -> dict:
    return _definition_or_404(task_id).model_dump()


@router.post("/executions", status_code=201)
def create_execution(payload: TaskExecutionCreate) -> dict:
    definition = _definition_or_404(payload.task_definition_id)
    try:
        configuration = validate_configuration({**definition.configuration, **(payload.configuration or {})})
    except TaskValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    execution = TaskExecutionRecord(
        execution_id=new_id("exec"),
        task_definition_id=definition.task_id,
        task_definition_version=definition.version,
        template_id=definition.template_id,
        name=payload.name or definition.name,
        instructions=payload.instructions or definition.instructions,
        configuration=configuration,
    )
    if definition.domain == "vendor_evaluation":
        requirements_payload = configuration.get("requirements") or DEFAULT_REQUIREMENTS.model_dump()
        from app.schemas import BusinessRequirements

        requirements, _notes = canonicalize_requirements(BusinessRequirements.model_validate(requirements_payload))
        evaluation = EvaluationRecord(
            evaluation_id=new_id("eval"),
            name=execution.name,
            project_description=definition.description,
            business_request=execution.instructions,
            requirements=requirements,
        )
        store.save(evaluation)
        execution.linked_evaluation_id = evaluation.evaluation_id
    return execution_store.save(execution).model_dump()


@router.get("/executions")
def list_executions() -> dict:
    items = execution_store.list()
    return {
        "items": [
            {
                "execution_id": item.execution_id,
                "task_definition_id": item.task_definition_id,
                "template_id": item.template_id,
                "name": item.name,
                "status": item.status,
                "engine": item.engine,
                "document_count": len(item.documents),
                "created_at": item.created_at,
                "output_validated": item.output_validated,
                "linked_evaluation_id": item.linked_evaluation_id,
                "error": item.error,
            }
            for item in items
        ]
    }


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str) -> dict:
    record = _execution_or_404(execution_id)
    public = record.model_copy(deep=True)
    public.events = []
    return public.model_dump()


@router.post("/executions/{execution_id}/documents", status_code=201)
async def upload_execution_document(
    execution_id: str,
    file: UploadFile = File(...),
    entity_id: str | None = Form(None),
    vendor_id: str | None = Form(None),
    vendor_name: str | None = Form(None),
) -> dict:
    record = _execution_or_404(execution_id)
    definition = load_definition(record)
    content = await file.read()
    try:
        meta = validate_upload(file.filename or "document", content, file.content_type)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if str(meta["extension"]) not in definition.input_types:
        raise HTTPException(status_code=400, detail="File type is not allowed for this task.")

    document_id = new_id("doc")
    stored_filename = f"{document_id}{meta['extension']}"
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads" / execution_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / stored_filename
    path.write_bytes(content)
    extracted = extract_document(path, str(meta["extension"]))
    path.with_suffix(path.suffix + ".extracted.json").write_text(json.dumps(extracted, indent=2), encoding="utf-8")

    document = TaskDocumentRecord(
        document_id=document_id,
        entity_id=entity_id or vendor_id or document_id,
        original_filename=sanitize_filename(file.filename or stored_filename),
        stored_filename=stored_filename,
        content_type=str(meta["content_type"]),
        extension=str(meta["extension"]),
        size_bytes=int(meta["size_bytes"]),
        extraction_status=extracted.get("status", "failed"),  # type: ignore[arg-type]
        page_count=extracted.get("page_count"),
        extracted_char_count=int(extracted.get("char_count") or 0),
        error=extracted.get("error"),
    )
    record.documents.append(document)
    record.document_ids.append(document_id)
    execution_store.save(record)

    if record.linked_evaluation_id:
        evaluation = store.get(record.linked_evaluation_id)
        if evaluation is not None:
            vendor_key = vendor_id or entity_id or "vendor_a"
            vendor = next((item for item in evaluation.vendors if item.vendor_id == vendor_key), None)
            if vendor is None:
                vendor = VendorRef(vendor_id=vendor_key, display_name=vendor_name or vendor_key)
                evaluation.vendors.append(vendor)
            eval_dir = settings.data_dir / "uploads" / evaluation.evaluation_id
            eval_dir.mkdir(parents=True, exist_ok=True)
            eval_path = eval_dir / stored_filename
            eval_path.write_bytes(content)
            eval_path.with_suffix(eval_path.suffix + ".extracted.json").write_text(
                json.dumps(extracted, indent=2), encoding="utf-8"
            )
            from app.schemas import DocumentRecord

            evaluation.documents.append(
                DocumentRecord(
                    document_id=document_id,
                    vendor_id=vendor_key,
                    original_filename=document.original_filename,
                    stored_filename=stored_filename,
                    content_type=document.content_type,
                    extension=document.extension,
                    size_bytes=document.size_bytes,
                    extraction_status=document.extraction_status,
                    page_count=document.page_count,
                    extracted_char_count=document.extracted_char_count,
                    error=document.error,
                )
            )
            vendor.document_ids.append(document_id)
            store.save(evaluation)
    return document.model_dump()


@router.post("/executions/{execution_id}/run", status_code=202)
def run_execution(execution_id: str, payload: TaskRunRequest | None = None) -> dict:
    record = _execution_or_404(execution_id)
    if record.status == "running":
        raise HTTPException(status_code=409, detail="Execution is already running.")
    if not record.documents:
        raise HTTPException(status_code=400, detail="Upload at least one document before running.")
    payload = payload or TaskRunRequest()
    engine = payload.engine
    if get_settings().mock_llm and engine == "crewai":
        engine = "mock"
    record.status = "queued"
    record.events = []
    record.output = None
    record.output_validated = False
    record.error = None
    if not record.linked_evaluation_id:
        record.analysis = {}
    execution_store.save(record)
    if record.linked_evaluation_id:
        evaluation = store.get(record.linked_evaluation_id)
        if evaluation is not None:
            evaluation.status = "queued"
            evaluation.events = []
            evaluation.report = None
            evaluation.analysis = {}
            evaluation.error = None
            store.save(evaluation)
    start_task_job(execution_id, engine)
    return {"execution_id": execution_id, "status": "queued", "engine": engine}


@router.get("/executions/{execution_id}/events")
def stream_execution_events(execution_id: str) -> StreamingResponse:
    record = _execution_or_404(execution_id)
    scope_id = record.linked_evaluation_id or execution_id

    def generator():
        listener: queue.Queue = queue.Queue()
        subscribe_runtime(scope_id, listener)
        try:
            current = get_runtime_record(scope_id)
            if current:
                for event in current.events:
                    yield f"data: {event.model_dump_json()}\n\n"
                if current.status in {"completed", "failed"}:
                    yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': current.status})}\n\n"
                    return
            while True:
                try:
                    event = listener.get(timeout=15)
                    yield f"data: {event.model_dump_json()}\n\n"
                    if event.event_type in {"run_completed", "run_failed"}:
                        yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': event.status})}\n\n"
                        break
                except queue.Empty:
                    latest = get_runtime_record(scope_id)
                    yield f"data: {json.dumps({'event_type': 'heartbeat', 'status': latest.status if latest else 'unknown'})}\n\n"
                    if latest and latest.status in {"completed", "failed"}:
                        yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': latest.status})}\n\n"
                        break
        finally:
            unsubscribe_runtime(scope_id, listener)

    return StreamingResponse(generator(), media_type="text/event-stream")


@router.get("/executions/{execution_id}/events/history")
def execution_event_history(execution_id: str) -> dict:
    record = _execution_or_404(execution_id)
    if record.linked_evaluation_id:
        evaluation = store.get(record.linked_evaluation_id)
        if evaluation is not None:
            return {"status": evaluation.status, "events": [item.model_dump() for item in evaluation.events]}
    return {"status": record.status, "events": [item.model_dump() for item in record.events]}


@router.get("/executions/{execution_id}/result")
def get_execution_result(execution_id: str) -> dict:
    record = _execution_or_404(execution_id)
    if record.linked_evaluation_id:
        evaluation = store.get(record.linked_evaluation_id)
        if evaluation and evaluation.report is not None:
            return {
                "execution_id": execution_id,
                "validated": True,
                "output": evaluation.report.model_dump(),
                "raw_output_available": True,
            }
    if not record.output_validated or record.output is None:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Validated result is not available.",
                "validation_errors": record.validation_errors,
                "status": record.status,
            },
        )
    return {
        "execution_id": execution_id,
        "validated": True,
        "output": record.output,
        "warnings": record.warnings,
        "raw_output_available": record.raw_output is not None,
    }


@router.get("/executions/{execution_id}/result/debug")
def get_execution_debug(execution_id: str) -> dict:
    record = _execution_or_404(execution_id)
    return {
        "execution_id": execution_id,
        "output_validated": record.output_validated,
        "validation_errors": record.validation_errors,
        "raw_output": record.raw_output,
        "warnings": record.warnings,
    }


@router.get("/executions/{execution_id}/export")
def export_execution(execution_id: str) -> Response:
    record = _execution_or_404(execution_id)
    if record.linked_evaluation_id:
        evaluation = store.get(record.linked_evaluation_id)
        if evaluation is None or evaluation.report is None:
            raise HTTPException(status_code=404, detail="Report is not available yet.")
        pdf = export_report_pdf(evaluation.report)
        filename = f"{execution_id}-decision-report.pdf"
        return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    if not record.output_validated or record.output is None:
        raise HTTPException(status_code=409, detail="Validated result is not available.")
    pdf = export_task_result(record.output, title=record.name)
    filename = f"{execution_id}-task-result.pdf"
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/executions/{execution_id}/reanalyze")
def reanalyze(execution_id: str) -> dict:
    record = _execution_or_404(execution_id)
    if record.linked_evaluation_id:
        from app.services.analysis import reanalyze_evaluation

        report = reanalyze_evaluation(record.linked_evaluation_id)
        evaluation = store.get(record.linked_evaluation_id)
        return {
            "execution_id": execution_id,
            "output": report,
            "snapshot_history": ((evaluation.analysis or {}).get("snapshot_history") if evaluation else []),
        }
    output = reanalyze_execution(execution_id)
    refreshed = execution_store.get(execution_id)
    return {
        "execution_id": execution_id,
        "output": output,
        "snapshot_history": ((refreshed.analysis or {}).get("snapshot_history") if refreshed else []),
    }


@router.get("/executions/{execution_id}/documents/{document_id}/excerpt")
def execution_excerpt(execution_id: str, document_id: str, page: int | None = None) -> dict:
    record = _execution_or_404(execution_id)
    document = next((item for item in record.documents if item.document_id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    settings = get_settings()
    extracted_path = settings.data_dir / "uploads" / execution_id / f"{document.stored_filename}.extracted.json"
    if not extracted_path.exists():
        raise HTTPException(status_code=404, detail="Extracted text is not available.")
    extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    pages = extracted.get("pages") or []
    if page is not None:
        pages = [item for item in pages if item.get("page_number") == page]
    return {
        "document_id": document_id,
        "filename": document.original_filename,
        "pages": [{"page_number": item.get("page_number"), "text": (item.get("text") or "")[:1500]} for item in pages],
    }
