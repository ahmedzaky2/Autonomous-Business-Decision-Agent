from __future__ import annotations

import json
import queue
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from app.config import get_settings
from app.documents.extractor import extract_document
from app.documents.validator import UploadValidationError, validate_upload
from app.execution import start_evaluation_job
from app.schemas import (
    DEFAULT_REQUIREMENTS,
    DocumentRecord,
    EvaluationCreate,
    EvaluationRecord,
    EvaluationUpdateRequirements,
    RunRequest,
    VendorRef,
    new_id,
    utc_now,
)
from app.security import sanitize_filename
from app.benchmark.runner import run_benchmark
from app.services.analysis import reanalyze_evaluation
from app.services.pdf_export import export_report_pdf
from app.services.requirements import canonicalize_requirements
from app.store import store

router = APIRouter(prefix="/api/v1")


def _get_or_404(evaluation_id: str) -> EvaluationRecord:
    record = store.get(evaluation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Evaluation not found.")
    return record


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/defaults")
def defaults() -> dict:
    return {
        "requirements": DEFAULT_REQUIREMENTS.model_dump(),
        "disclaimer": (
            "This application provides decision support only and does not constitute procurement approval."
        ),
    }


@router.post("/evaluations", status_code=201)
def create_evaluation(payload: EvaluationCreate) -> EvaluationRecord:
    requirements, _notes = canonicalize_requirements(payload.requirements)
    record = EvaluationRecord(
        evaluation_id=new_id("eval"),
        name=payload.name,
        project_description=payload.project_description,
        business_request=payload.business_request,
        requirements=requirements,
        vendors=payload.vendors,
    )
    return store.save(record)


@router.get("/evaluations")
def list_evaluations() -> dict:
    records = store.list()
    return {
        "items": [
            {
                "evaluation_id": item.evaluation_id,
                "name": item.name,
                "status": item.status,
                "engine": item.engine,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
                "vendor_count": len(item.vendors),
                "document_count": len(item.documents),
                "recommended_vendor": item.report.recommended_vendor_name if item.report else None,
            }
            for item in records
        ],
        "stats": {
            "total_evaluations": len(records),
            "completed_evaluations": sum(1 for item in records if item.status == "completed"),
            "uploaded_vendors": sum(len(item.vendors) for item in records),
        },
    }


@router.get("/evaluations/{evaluation_id}")
def get_evaluation(evaluation_id: str) -> EvaluationRecord:
    record = _get_or_404(evaluation_id)
    public = record.model_copy(deep=True)
    public.events = []
    return public


@router.patch("/evaluations/{evaluation_id}/requirements")
def update_requirements(evaluation_id: str, payload: EvaluationUpdateRequirements) -> EvaluationRecord:
    record = _get_or_404(evaluation_id)
    record.requirements, _notes = canonicalize_requirements(payload.requirements)
    if payload.business_request:
        record.business_request = payload.business_request
    record.report = None
    record.status = "draft"
    record.analysis = {}
    return store.save(record)


@router.post("/evaluations/{evaluation_id}/vendors", status_code=201)
def add_vendor(evaluation_id: str, payload: VendorRef) -> EvaluationRecord:
    record = _get_or_404(evaluation_id)
    if any(item.vendor_id == payload.vendor_id for item in record.vendors):
        raise HTTPException(status_code=409, detail="Vendor ID already exists.")
    record.vendors.append(payload)
    return store.save(record)


@router.delete("/evaluations/{evaluation_id}/vendors/{vendor_id}")
def remove_vendor(evaluation_id: str, vendor_id: str) -> EvaluationRecord:
    record = _get_or_404(evaluation_id)
    record.vendors = [item for item in record.vendors if item.vendor_id != vendor_id]
    remaining_docs = []
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads" / evaluation_id
    for document in record.documents:
        if document.vendor_id == vendor_id:
            path = upload_dir / document.stored_filename
            if path.exists():
                path.unlink()
        else:
            remaining_docs.append(document)
    record.documents = remaining_docs
    return store.save(record)


@router.post("/evaluations/{evaluation_id}/documents", status_code=201)
async def upload_document(
    evaluation_id: str,
    vendor_id: str = Form(...),
    vendor_name: str | None = Form(None),
    file: UploadFile = File(...),
) -> DocumentRecord:
    record = _get_or_404(evaluation_id)
    content = await file.read()
    try:
        meta = validate_upload(file.filename or "document", content, file.content_type)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    vendor = next((item for item in record.vendors if item.vendor_id == vendor_id), None)
    if vendor is None:
        vendor = VendorRef(vendor_id=vendor_id, display_name=vendor_name or vendor_id)
        record.vendors.append(vendor)

    document_id = new_id("doc")
    stored_filename = f"{document_id}{meta['extension']}"
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads" / evaluation_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / stored_filename
    path.write_bytes(content)

    extracted = extract_document(path, str(meta["extension"]))
    extracted_path = path.with_suffix(path.suffix + ".extracted.json")
    extracted_path.write_text(json.dumps(extracted, indent=2), encoding="utf-8")

    document = DocumentRecord(
        document_id=document_id,
        vendor_id=vendor_id,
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
    vendor.document_ids.append(document_id)
    store.save(record)
    return document


@router.get("/evaluations/{evaluation_id}/documents")
def list_documents(evaluation_id: str) -> list[DocumentRecord]:
    return _get_or_404(evaluation_id).documents


@router.delete("/evaluations/{evaluation_id}/documents/{document_id}")
def delete_document(evaluation_id: str, document_id: str) -> dict[str, str]:
    record = _get_or_404(evaluation_id)
    document = next((item for item in record.documents if item.document_id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    settings = get_settings()
    path = settings.data_dir / "uploads" / evaluation_id / document.stored_filename
    if path.exists():
        path.unlink()
    extracted = Path(str(path) + ".extracted.json")
    if extracted.exists():
        extracted.unlink()
    record.documents = [item for item in record.documents if item.document_id != document_id]
    for vendor in record.vendors:
        vendor.document_ids = [item for item in vendor.document_ids if item != document_id]
    store.save(record)
    return {"status": "deleted"}


@router.post("/evaluations/{evaluation_id}/run", status_code=202)
def run_evaluation(evaluation_id: str, payload: RunRequest | None = None) -> dict:
    record = _get_or_404(evaluation_id)
    if record.status == "running":
        raise HTTPException(status_code=409, detail="Evaluation is already running.")
    if not record.documents:
        raise HTTPException(status_code=400, detail="Upload at least one vendor document before running.")
    payload = payload or RunRequest()
    if payload.business_request:
        record.business_request = payload.business_request
    record.status = "queued"
    record.events = []
    record.report = None
    record.analysis = {}
    record.error = None
    store.save(record)
    engine = payload.engine
    if get_settings().mock_llm and engine == "crewai":
        engine = "mock"
    start_evaluation_job(evaluation_id, engine)
    return {"evaluation_id": evaluation_id, "status": "queued", "engine": engine}


@router.get("/evaluations/{evaluation_id}/events")
def stream_events(evaluation_id: str) -> StreamingResponse:
    _get_or_404(evaluation_id)

    def generator():
        listener: queue.Queue = queue.Queue()
        store.subscribe(evaluation_id, listener)
        try:
            record = store.get(evaluation_id)
            if record:
                for event in record.events:
                    yield f"data: {event.model_dump_json()}\n\n"
                if record.status in {"completed", "failed"}:
                    yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': record.status})}\n\n"
                    return
            while True:
                try:
                    event = listener.get(timeout=15)
                    yield f"data: {event.model_dump_json()}\n\n"
                    if event.event_type in {"run_completed", "run_failed"}:
                        yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': event.status})}\n\n"
                        break
                except queue.Empty:
                    current = store.get(evaluation_id)
                    yield f"data: {json.dumps({'event_type': 'heartbeat', 'status': current.status if current else 'unknown'})}\n\n"
                    if current and current.status in {"completed", "failed"}:
                        yield f"data: {json.dumps({'event_type': 'stream_complete', 'status': current.status})}\n\n"
                        break
        finally:
            store.unsubscribe(evaluation_id, listener)

    return StreamingResponse(generator(), media_type="text/event-stream")


@router.get("/evaluations/{evaluation_id}/events/history")
def event_history(evaluation_id: str) -> dict:
    record = _get_or_404(evaluation_id)
    return {"status": record.status, "events": [item.model_dump() for item in record.events]}


@router.post("/evaluations/{evaluation_id}/reanalyze")
def reanalyze(evaluation_id: str) -> dict:
    _get_or_404(evaluation_id)
    report = reanalyze_evaluation(evaluation_id)
    record = store.get(evaluation_id)
    return {
        "evaluation_id": evaluation_id,
        "report": report,
        "snapshot_history": ((record.analysis or {}).get("snapshot_history") if record else []),
    }


@router.get("/evaluations/{evaluation_id}/report")
def get_report(evaluation_id: str) -> dict:
    record = _get_or_404(evaluation_id)
    if record.report is None:
        raise HTTPException(status_code=404, detail="Report is not available yet.")
    return record.report.model_dump()


@router.get("/evaluations/{evaluation_id}/report/export")
def export_report(evaluation_id: str) -> Response:
    record = _get_or_404(evaluation_id)
    if record.report is None:
        raise HTTPException(status_code=404, detail="Report is not available yet.")
    pdf = export_report_pdf(record.report)
    filename = f"{record.evaluation_id}-decision-report.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/benchmark")
def benchmark(crew_evaluation_id: str, workflow_evaluation_id: str) -> dict:
    try:
        return run_benchmark(crew_evaluation_id, workflow_evaluation_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/evaluations/{evaluation_id}/documents/{document_id}/excerpt")
def document_excerpt(evaluation_id: str, document_id: str, page: int | None = None) -> dict:
    record = _get_or_404(evaluation_id)
    document = next((item for item in record.documents if item.document_id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    settings = get_settings()
    extracted_path = (
        settings.data_dir / "uploads" / evaluation_id / f"{document.stored_filename}.extracted.json"
    )
    if not extracted_path.exists():
        raise HTTPException(status_code=404, detail="Extracted text is not available.")
    extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    pages = extracted.get("pages") or []
    if page is not None:
        pages = [item for item in pages if item.get("page_number") == page]
    return {
        "document_id": document_id,
        "filename": document.original_filename,
        "pages": [
            {"page_number": item.get("page_number"), "text": (item.get("text") or "")[:1500]}
            for item in pages
        ],
    }
