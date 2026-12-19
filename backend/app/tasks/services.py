from __future__ import annotations

import json
import re
from typing import Any

from app.config import get_settings
from app.documents.extractor import extract_document
from app.extraction.evidence import validate_field_evidence
from app.extraction.schemas import EvidenceSpan, ExtractedField, ExtractionResult
from app.llm.usage import record_logical_operation_if_needed
from app.schemas import utc_now
from app.services.dependencies import run_stage, wait_for_stage
from app.services.llm_extraction import extract_documents_with_llm, extraction_failure_reason, llm_extraction_enabled
from app.services.llm_mode import llm_analysis_enabled
from app.services.snapshots import archive_current_analysis, freeze_report_snapshot, persist_stage, provenance
from app.tasks.models import TaskDefinition, TaskExecutionRecord
from app.tasks.store import definition_store, execution_store
from app.tasks.templates import get_template
from app.tasks.validation import schema_to_extraction, validate_output_payload


def load_definition(record: TaskExecutionRecord) -> TaskDefinition:
    stored = definition_store.get(record.task_definition_id, record.task_definition_version)
    if stored:
        return stored
    template = get_template(record.task_definition_id) or get_template(record.template_id or "")
    if template:
        return template
    raise KeyError(record.task_definition_id)


def document_payloads(record: TaskExecutionRecord) -> list[dict[str, Any]]:
    settings = get_settings()
    payloads = []
    for document in record.documents:
        path = settings.data_dir / "uploads" / record.execution_id / document.stored_filename
        extracted_path = path.with_suffix(path.suffix + ".extracted.json")
        if extracted_path.exists():
            extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
        elif path.exists():
            extracted = extract_document(path, document.extension)
        else:
            extracted = {"status": "failed", "pages": [], "full_text": "", "error": "File missing"}
        payloads.append(
            {
                "document_id": document.document_id,
                "entity_id": document.entity_id,
                "vendor_id": document.entity_id,
                "filename": document.original_filename,
                "extraction_status": document.extraction_status,
                **extracted,
            }
        )
    return payloads


def get_task_context(record: TaskExecutionRecord) -> dict[str, Any]:
    definition = load_definition(record)
    return {
        "execution_id": record.execution_id,
        "task_id": definition.task_id,
        "name": definition.name,
        "objective": definition.objective,
        "instructions": record.instructions or definition.instructions,
        "analysis_instructions": definition.analysis_instructions,
        "extraction_schema": definition.extraction_schema,
        "output_schema": definition.output_schema,
        "available_tools": definition.available_tools,
        "validation_rules": [item.model_dump() for item in definition.validation_rules],
        "configuration": {**definition.configuration, **(record.configuration or {})},
        "documents": [
            {
                "document_id": item.document_id,
                "entity_id": item.entity_id,
                "filename": item.original_filename,
                "extraction_status": item.extraction_status,
            }
            for item in record.documents
        ],
        "previous_stage_results": {
            "extractions": list(((record.analysis or {}).get("extractions") or {}).keys()),
            "comparisons": list(((record.analysis or {}).get("comparisons") or {}).keys()),
            "risks": bool((record.analysis or {}).get("risks")),
            "evidence": bool((record.analysis or {}).get("evidence")),
        },
    }


def search_documents(record: TaskExecutionRecord, query: str) -> list[dict[str, Any]]:
    terms = [item for item in re.split(r"\W+", query.lower()) if len(item) > 2]
    hits: list[dict[str, Any]] = []
    for document in document_payloads(record):
        for page in document.get("pages") or []:
            text = page.get("text") or ""
            lowered = text.lower()
            if terms and not any(term in lowered for term in terms):
                continue
            excerpt = text.strip().replace("\n", " ")[:280]
            if not excerpt:
                continue
            hits.append(
                {
                    "document_id": document["document_id"],
                    "filename": document["filename"],
                    "page_number": page.get("page_number"),
                    "excerpt": excerpt,
                }
            )
            if len(hits) >= 12:
                return hits
    return hits


def extract_document_information(
    record: TaskExecutionRecord,
    document_id: str,
    *,
    method: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    record = execution_store.get(record.execution_id) or record
    existing = None if force else ((record.analysis or {}).get("extractions") or {}).get(document_id)
    if existing:
        return existing

    def _produce() -> dict[str, Any]:
        current = execution_store.get(record.execution_id) or record
        reused = None if force else ((current.analysis or {}).get("extractions") or {}).get(document_id)
        if reused:
            return reused
        documents = [item for item in document_payloads(current) if item["document_id"] == document_id]
        if not documents:
            raise ValueError(f"Document {document_id} was not found.")
        definition = load_definition(current)
        schema = schema_to_extraction(definition.extraction_schema, name=definition.task_id)
        started_at = utc_now()
        result = _extract(document_id, documents, schema, definition.analysis_instructions, method)
        payload = _result_to_payload(result)

        def _mutate(latest: TaskExecutionRecord) -> None:
            latest.analysis = persist_stage(
                latest.analysis or {},
                stage="extraction",
                entity_id=document_id,
                payload=payload,
                provenance_payload=provenance(
                    "extraction",
                    method=str(payload.get("extraction_method") or method or "deterministic"),
                    schema_version=definition.version,
                    started_at=started_at,
                ),
            )

        execution_store.update(current.execution_id, _mutate)
        return payload

    produced = run_stage(record.execution_id, "extract", _produce, entity_id=document_id)
    if produced is not None:
        return produced
    refreshed = execution_store.get(record.execution_id) or record
    snapshot = ((refreshed.analysis or {}).get("extractions") or {}).get(document_id)
    if snapshot is None:
        raise ValueError(f"Extraction for {document_id} did not complete.")
    return snapshot


def _extract(entity_id, documents, schema, analysis_instructions, method):
    use_llm = method == "llm" or (method is None and llm_extraction_enabled())
    if method == "deterministic":
        use_llm = False
    if use_llm:
        try:
            result = extract_documents_with_llm(
                entity_id,
                documents,
                schema,
                analysis_instructions=analysis_instructions,
            )
            return result
        except Exception as exc:
            fallback = _deterministic_extract(entity_id, documents, schema)
            fallback.extraction_method = "deterministic_fallback"
            fallback.fallback_reason = extraction_failure_reason(exc)
            return fallback
    return _deterministic_extract(entity_id, documents, schema)


def _deterministic_extract(entity_id: str, documents: list[dict[str, Any]], schema) -> ExtractionResult:
    fields: dict[str, ExtractedField] = {}
    for spec in schema.fields:
        fields[spec.name] = _extract_field(spec.name, spec.description, spec.type, documents)
        fields[spec.name] = validate_field_evidence(
            fields[spec.name],
            documents,
            allowed_document_ids={item["document_id"] for item in documents},
        )
    return ExtractionResult(
        schema_name=schema.name,
        entity_id=entity_id,
        fields=fields,
        source_documents=[str(item["document_id"]) for item in documents],
        extraction_method="deterministic",
    )


def _extract_field(name: str, description: str, field_type: str, documents: list[dict[str, Any]]) -> ExtractedField:
    name_tokens = [part for part in re.split(r"[_\s]+", name.lower()) if len(part) > 2]
    description_tokens = [part for part in re.split(r"[_\s]+", description.lower()) if len(part) > 3]
    matches: list[tuple[Any, EvidenceSpan, str]] = []
    for document in documents:
        for page in document.get("pages") or [{"page_number": 1, "text": document.get("full_text") or ""}]:
            text = page.get("text") or ""
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                lowered = sentence.lower()
                name_hit = any(re.search(rf"\b{re.escape(token)}\b", lowered) for token in name_tokens) or name.replace("_", " ") in lowered
                description_hit = bool(description_tokens) and all(
                    re.search(rf"\b{re.escape(token)}\b", lowered) for token in description_tokens[:2]
                )
                if not name_hit and not description_hit:
                    continue
                value = _coerce_value(sentence, field_type)
                if value in (None, ""):
                    continue
                excerpt = sentence.strip()[:280]
                matches.append(
                    (
                        value,
                        EvidenceSpan(
                            document_id=document["document_id"],
                            filename=document.get("filename"),
                            page_number=page.get("page_number"),
                            excerpt=excerpt,
                            field=name,
                        ),
                        excerpt,
                    )
                )
    if not matches:
        return ExtractedField(name=name, status="not_found", value=None)
    unique_values = []
    for value, _span, _excerpt in matches:
        if value not in unique_values:
            unique_values.append(value)
    if len(unique_values) > 1 and field_type in {"number", "integer"}:
        return ExtractedField(
            name=name,
            status="conflicting",
            value=unique_values[0],
            evidence=[item[1] for item in matches[:3]],
            conflicting_values=unique_values,
        )
    value, span, _excerpt = matches[0]
    return ExtractedField(name=name, status="found", value=value, evidence=[span], explicit=True)


def _coerce_value(sentence: str, field_type: str) -> Any:
    cleaned = sentence.strip()
    if field_type in {"number", "integer"}:
        match = re.search(r"(\d+(?:\.\d+)?)", cleaned.replace(",", ""))
        if not match:
            return cleaned[:180]
        number = float(match.group(1))
        return int(number) if field_type == "integer" or number.is_integer() else number
    return cleaned[:240]


def _result_to_payload(result: ExtractionResult) -> dict[str, Any]:
    fields = {name: field.model_dump() for name, field in result.fields.items()}
    missing = [name for name, field in result.fields.items() if field.status in {"not_found", "missing"}]
    conflicts = [name for name, field in result.fields.items() if field.status in {"conflicting", "conflict"}]
    return {
        "entity_id": result.entity_id,
        "schema_name": result.schema_name,
        "fields": fields,
        "missing_information": missing,
        "conflicts": conflicts,
        "source_documents": result.source_documents,
        "extraction_method": result.extraction_method,
        "fallback_reason": result.fallback_reason,
        "injection_signals": result.injection_signals,
        "notes": result.notes,
    }


def compare_against_requirements(record: TaskExecutionRecord, document_id: str | None = None) -> dict[str, Any]:
    record = execution_store.get(record.execution_id) or record
    definition = load_definition(record)
    configuration = {**definition.configuration, **(record.configuration or {})}
    requirements = configuration.get("requirements") or []
    extractions = (record.analysis or {}).get("extractions") or {}
    if document_id:
        wait_for_stage(record.execution_id, "extract", document_id)
        if document_id not in extractions:
            extract_document_information(record, document_id)
            record = execution_store.get(record.execution_id) or record
            extractions = (record.analysis or {}).get("extractions") or {}
    elif not extractions:
        for document in record.documents:
            extract_document_information(record, document.document_id)
        record = execution_store.get(record.execution_id) or record
        extractions = (record.analysis or {}).get("extractions") or {}

    combined_text = json.dumps(extractions, default=str).lower()
    rows = []
    for item in requirements:
        statement = item.get("statement") or item.get("name") or str(item)
        tokens = [token for token in re.split(r"\W+", statement.lower()) if len(token) > 3]
        hits = sum(1 for token in tokens if token in combined_text)
        if not tokens:
            status = "inconclusive"
        elif hits >= max(1, len(tokens) // 2):
            status = "supported"
        elif hits:
            status = "partially_supported"
        else:
            status = "not_found"
        rows.append({"requirement": statement, "status": status, "matched_terms": hits})
    payload = {
        "document_id": document_id,
        "requirement_coverage": rows,
        "comparison_method": "deterministic",
    }

    def _mutate(latest: TaskExecutionRecord) -> None:
        latest.analysis = persist_stage(
            latest.analysis or {},
            stage="comparison",
            entity_id=document_id or "task",
            payload=payload,
            provenance_payload=provenance("comparison", method="deterministic"),
        )

    execution_store.update(record.execution_id, _mutate)
    return payload


def analyze_task_risks(record: TaskExecutionRecord) -> list[dict[str, Any]]:
    record = execution_store.get(record.execution_id) or record
    for document in record.documents:
        wait_for_stage(record.execution_id, "extract", document.document_id)
        if document.document_id not in ((record.analysis or {}).get("extractions") or {}):
            extract_document_information(record, document.document_id)
            record = execution_store.get(record.execution_id) or record
    risks: list[dict[str, Any]] = []
    for document_id, extraction in ((record.analysis or {}).get("extractions") or {}).items():
        for field in extraction.get("missing_information") or []:
            risks.append(
                {
                    "risk_id": f"missing:{document_id}:{field}",
                    "title": f"Missing {field.replace('_', ' ')}",
                    "description": f"{field} was not found in {document_id}.",
                    "severity": "medium",
                    "category": "missing_information",
                    "risk_kind": "missing_information",
                    "evidence": [],
                    "uncertainty": "The field was not located in the uploaded document.",
                }
            )
        for field in extraction.get("conflicts") or []:
            evidence = ((extraction.get("fields") or {}).get(field) or {}).get("evidence") or []
            risks.append(
                {
                    "risk_id": f"conflict:{document_id}:{field}",
                    "title": f"Conflicting {field.replace('_', ' ')}",
                    "description": f"{field} has conflicting values in {document_id}.",
                    "severity": "high",
                    "category": "contradiction",
                    "risk_kind": "confirmed",
                    "evidence": evidence,
                    "uncertainty": None,
                }
            )
        fields = extraction.get("fields") or {}
        for name, field in fields.items():
            if (field or {}).get("status") == "ambiguous":
                risks.append(
                    {
                        "risk_id": f"ambiguous:{document_id}:{name}",
                        "title": f"Ambiguous {name.replace('_', ' ')}",
                        "description": f"{name} is present but not confirmed.",
                        "severity": "medium",
                        "category": "ambiguity",
                        "risk_kind": "potential",
                        "evidence": field.get("evidence") or [],
                        "uncertainty": field.get("notes"),
                    }
                )

    def _mutate(latest: TaskExecutionRecord) -> None:
        latest.analysis = persist_stage(
            latest.analysis or {},
            stage="risk",
            entity_id="task",
            payload=risks,
            provenance_payload=provenance("risk", method="deterministic"),
        )

    execution_store.update(record.execution_id, _mutate)
    return risks


def verify_task_evidence(record: TaskExecutionRecord, claims: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    record = execution_store.get(record.execution_id) or record
    for document in record.documents:
        wait_for_stage(record.execution_id, "extract", document.document_id)
    documents = document_payloads(record)
    from app.services.llm_evidence import verify_claims_with_llm

    if not claims:
        claims = []
        for extraction in ((record.analysis or {}).get("extractions") or {}).values():
            for name, field in (extraction.get("fields") or {}).items():
                if (field or {}).get("status") == "found" and field.get("value") not in (None, ""):
                    claims.append({"claim": f"{name}: {field.get('value')}", "field": name})
    use_llm = llm_analysis_enabled() and record.engine not in {"workflow", "mock"}
    checks, usage, request_count = verify_claims_with_llm(claims, documents, use_llm=use_llm)
    if use_llm:
        record_logical_operation_if_needed(
            record.execution_id,
            purpose="evidence_verification",
            usage=usage,
            request_count=request_count,
            method=str(checks[0].get("verification_method") if checks else "llm"),
        )

    def _mutate(latest: TaskExecutionRecord) -> None:
        latest.analysis = persist_stage(
            latest.analysis or {},
            stage="evidence",
            entity_id=None,
            payload=checks,
            provenance_payload=provenance(
                "evidence",
                method=str(checks[0].get("verification_method") if checks else "deterministic"),
            ),
        )

    execution_store.update(record.execution_id, _mutate)
    return checks


def generate_structured_report(record: TaskExecutionRecord) -> dict[str, Any]:
    record = execution_store.get(record.execution_id) or record
    definition = load_definition(record)
    for document in record.documents:
        wait_for_stage(record.execution_id, "extract", document.document_id)
        if document.document_id not in ((record.analysis or {}).get("extractions") or {}):
            extract_document_information(record, document.document_id, method="deterministic" if record.engine in {"workflow", "mock"} else None)
            record = execution_store.get(record.execution_id) or record
    if "analyze_risks" in definition.available_tools and not (record.analysis or {}).get("risks"):
        analyze_task_risks(record)
        record = execution_store.get(record.execution_id) or record
    if "verify_evidence" in definition.available_tools and (record.analysis or {}).get("evidence") is None:
        verify_task_evidence(record)
        record = execution_store.get(record.execution_id) or record

    def _freeze(current: TaskExecutionRecord) -> None:
        current.analysis = freeze_report_snapshot(current.analysis or {})

    execution_store.update(record.execution_id, _freeze)
    record = execution_store.get(record.execution_id) or record
    snapshot = (record.analysis or {}).get("report_snapshot") or {}
    extractions = snapshot.get("extractions") or (record.analysis or {}).get("extractions") or {}
    findings = []
    missing: list[str] = []
    conflicts: list[str] = []
    evidence_refs = []
    for document_id, extraction in extractions.items():
        for name, field in (extraction.get("fields") or {}).items():
            status = (field or {}).get("status")
            findings.append(
                {
                    "document_id": document_id,
                    "field": name,
                    "status": status,
                    "value": (field or {}).get("value"),
                }
            )
            if status in {"not_found", "missing"}:
                missing.append(name)
            if status in {"conflicting", "conflict"}:
                conflicts.append(name)
            for item in (field or {}).get("evidence") or []:
                evidence_refs.append(item)
    evidence_checks = snapshot.get("evidence") or (record.analysis or {}).get("evidence") or []
    if evidence_checks:
        evidence_refs = evidence_checks
    risks = snapshot.get("risks") or (record.analysis or {}).get("risks") or []
    output = {
        "executive_summary": (
            f"{definition.name} completed for {len(record.documents)} document(s). "
            f"{len(findings)} extracted fields were reviewed against the task schema."
        ),
        "findings": findings,
        "risks": risks,
        "missing_information": sorted(set(missing)),
        "conflicts": sorted(set(conflicts)),
        "evidence_references": evidence_refs,
        "confidence_limitations": [
            "This output is decision support only.",
            "Deterministic extraction in mock mode uses schema keyword matching and is not a universal document understanding claim.",
        ],
        "recommendation": "Review the extracted findings, missing information, and cited evidence before acting.",
        "task_id": definition.task_id,
        "execution_id": record.execution_id,
        "snapshot_id": snapshot.get("snapshot_id"),
    }
    documents = [{"document_id": item.document_id} for item in record.documents]
    errors = validate_output_payload(
        output,
        definition.output_schema,
        definition.validation_rules,
        documents=documents,
        analysis=record.analysis,
    )
    validated = not errors

    def _mutate(current: TaskExecutionRecord) -> None:
        current.raw_output = output
        current.output = output if validated else None
        current.output_validated = validated
        current.validation_errors = errors
        if errors:
            current.warnings = list(current.warnings or []) + ["Unvalidated model or assembled output was withheld."]

    execution_store.update(record.execution_id, _mutate)
    if errors:
        raise ValueError("Output validation failed: " + "; ".join(errors))
    return output


def reanalyze_execution(execution_id: str) -> dict[str, Any]:
    record = execution_store.get(execution_id)
    if record is None:
        raise KeyError(execution_id)

    def _archive(current: TaskExecutionRecord) -> None:
        current.analysis = archive_current_analysis(current.analysis or {})
        current.output = None
        current.output_validated = False
        current.raw_output = None

    execution_store.update(execution_id, _archive)
    record = execution_store.get(execution_id) or record
    for document in record.documents:
        extract_document_information(record, document.document_id, force=True)
        record = execution_store.get(execution_id) or record
    return generate_structured_report(record)
