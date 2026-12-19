from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import get_settings
from app.documents.extractor import extract_document
from app.extraction.adapter import extraction_result_to_vendor_facts
from app.extraction.defaults import default_extraction_schema
from app.schemas import EvaluationRecord, RiskItem, VendorScore
from app.llm.usage import record_logical_operation_if_needed
from app.schemas import utc_now
from app.services.dependencies import begin_stage, end_stage, run_stage, wait_for_stage
from app.services.llm_evidence import verify_claims_with_llm
from app.services.llm_extraction import (
    extract_documents_with_llm,
    extraction_failure_reason,
    llm_extraction_enabled,
)
from app.services.llm_mode import llm_analysis_enabled
from app.services.llm_risks import analyze_vendor_risks_llm
from app.services.semantic_comparison import compare_vendor_semantics
from app.services.parsing import extract_vendor_facts
from app.services.report import build_decision_report
from app.services.requirements import canonicalize_requirements, validate_requirement_definitions
from app.services.scoring import collect_peer_tcos, normalize_weights, score_vendor
from app.services.snapshots import (
    archive_current_analysis,
    completed_comparison,
    completed_evidence,
    completed_extraction,
    completed_risks,
    freeze_report_snapshot,
    persist_stage,
    provenance,
    scoring_snapshot,
)
from app.store import store


def _canonicalize_record(record: EvaluationRecord) -> EvaluationRecord:
    requirements, notes = canonicalize_requirements(record.requirements)
    if notes:
        def _mutate(current: EvaluationRecord) -> None:
            current.requirements = requirements
            analysis = current.analysis or {}
            analysis["requirement_canonicalization"] = notes
            current.analysis = analysis

        return store.update(record.evaluation_id, _mutate)
    return store.get(record.evaluation_id) or record


def _display_name(record: EvaluationRecord, vendor_id: str, extraction: dict[str, Any] | None = None) -> str:
    extracted = ((extraction or {}).get("vendor_name") or {}).get("value")
    if extracted:
        return str(extracted)
    for vendor in record.vendors:
        if vendor.vendor_id == vendor_id:
            return vendor.display_name
    return vendor_id


def _apply_display_name(record: EvaluationRecord, extraction: dict[str, Any]) -> dict[str, Any]:
    payload = dict(extraction)
    name_fact = dict(payload.get("vendor_name") or {})
    if not name_fact.get("value"):
        name_fact["value"] = _display_name(record, payload.get("vendor_id", ""), payload)
        name_fact.setdefault("status", "extracted")
        payload["vendor_name"] = name_fact
    return payload


def document_payloads(record: EvaluationRecord) -> list[dict[str, Any]]:
    settings = get_settings()
    payloads = []
    for document in record.documents:
        path = settings.data_dir / "uploads" / record.evaluation_id / document.stored_filename
        extracted_path = path.with_suffix(path.suffix + ".extracted.json")
        if extracted_path.exists():
            import json

            extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
        elif path.exists():
            extracted = extract_document(path, document.extension)
        else:
            extracted = {"status": "failed", "pages": [], "full_text": "", "error": "File missing"}
        payloads.append(
            {
                "document_id": document.document_id,
                "vendor_id": document.vendor_id,
                "filename": document.original_filename,
                "extraction_status": document.extraction_status,
                **extracted,
            }
        )
    return payloads


def get_requirements_payload(record: EvaluationRecord) -> dict[str, Any]:
    record = _canonicalize_record(record)
    criteria = normalize_weights(record.requirements.evaluation.model_copy(deep=True))
    return {
        "evaluation_id": record.evaluation_id,
        "summary": record.requirements.summary,
        "business_goals": record.requirements.business_goals,
        "mandatory_requirements": [item.model_dump() for item in criteria.mandatory_requirements],
        "evaluation_criteria": [item.model_dump() for item in criteria.criteria],
        "weights": {item.id: item.weight for item in criteria.criteria},
        "constraints": criteria.constraints,
        "requirement_validation": validate_requirement_definitions(record.requirements),
        "extraction_schema": default_extraction_schema().model_dump(),
        "vendors": [item.model_dump() for item in record.vendors],
        "documents": [
            {
                "document_id": item.document_id,
                "vendor_id": item.vendor_id,
                "filename": item.original_filename,
                "extraction_status": item.extraction_status,
            }
            for item in record.documents
        ],
    }


def extract_vendor(
    record: EvaluationRecord,
    vendor_id: str,
    document_id: str | None = None,
    method: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    existing = None if force else completed_extraction(record, vendor_id)
    if existing and _method_compatible(existing.get("extraction_method"), method):
        return existing

    def _produce() -> dict[str, Any]:
        current = store.get(record.evaluation_id) or record
        reused = None if force else completed_extraction(current, vendor_id)
        if reused and _method_compatible(reused.get("extraction_method"), method):
            return reused
        documents = [
            item
            for item in document_payloads(current)
            if item["vendor_id"] == vendor_id and (document_id is None or item["document_id"] == document_id)
        ]
        if not documents:
            raise ValueError(f"No documents found for vendor {vendor_id}")
        usable = [item for item in documents if item.get("status") == "extracted" or item.get("full_text")]
        if not usable:
            raise ValueError(
                f"Vendor {vendor_id} documents could not be extracted. "
                + "; ".join(item.get("error") or item.get("status", "unknown") for item in documents)
            )
        started_at = utc_now()
        facts = _extract_facts(vendor_id, usable, method=method)
        facts = _apply_display_name(current, facts)
        if facts.get("extraction_method") in {"llm", "deterministic_fallback"}:
            record_logical_operation_if_needed(
                current.evaluation_id,
                purpose="document_extraction",
                usage=facts.get("token_usage"),
                entity_id=vendor_id,
                request_count=int(facts.get("llm_request_count") or 0),
                method=str(facts.get("extraction_method")),
            )

        def _mutate(latest: EvaluationRecord) -> None:
            latest.analysis = persist_stage(
                latest.analysis or {},
                stage="extraction",
                entity_id=vendor_id,
                payload=facts,
                provenance_payload=provenance(
                    "extraction",
                    method=str(facts.get("extraction_method") or method or "deterministic"),
                    started_at=started_at,
                ),
            )

        store.update(current.evaluation_id, _mutate)
        return facts

    produced = run_stage(record.evaluation_id, "extract", _produce, entity_id=vendor_id)
    if produced is not None:
        return produced
    refreshed = store.get(record.evaluation_id) or record
    snapshot = completed_extraction(refreshed, vendor_id)
    if snapshot is None:
        raise ValueError(f"Extraction for {vendor_id} did not complete.")
    return snapshot


def _method_compatible(existing_method: str | None, requested: str | None) -> bool:
    if requested is None:
        return True
    if requested == existing_method:
        return True
    if requested == "llm" and existing_method in {"llm", "deterministic_fallback"}:
        return True
    return False


def _extract_facts(vendor_id: str, documents: list[dict[str, Any]], method: str | None = None) -> dict[str, Any]:
    use_llm = method == "llm" or (method is None and llm_extraction_enabled())
    if method == "deterministic":
        use_llm = False
    if use_llm:
        try:
            result = extract_documents_with_llm(vendor_id, documents, default_extraction_schema())
            facts = extraction_result_to_vendor_facts(result)
            facts = _supplement_missing_llm_fields(facts, extract_vendor_facts(vendor_id, documents))
            facts["pages"] = [
                {**page, "document_id": document["document_id"], "filename": document["filename"]}
                for document in documents
                for page in document.get("pages", [])
            ]
            return facts
        except Exception as exc:
            logger_reason = extraction_failure_reason(exc)
            facts = extract_vendor_facts(vendor_id, documents)
            facts["extraction_method"] = "deterministic_fallback"
            facts["fallback_reason"] = logger_reason
            return facts
    facts = extract_vendor_facts(vendor_id, documents)
    facts["extraction_method"] = "deterministic"
    return facts


SUPPLEMENTABLE_FIELDS = (
    "vendor_name",
    "proposed_solution",
    "technical_capabilities",
    "sla_uptime",
    "support_hours",
    "p1_response_time",
    "implementation_timeline",
    "support_model",
    "certifications",
    "iso27001",
    "contractual_terms",
    "saml_sso",
    "rto_hours",
    "rpo_hours",
    "annual_license_usd",
    "implementation_fee_usd",
    "annual_support_usd",
    "three_year_tco_usd",
)


def _supplement_missing_llm_fields(llm_facts: dict[str, Any], regex_facts: dict[str, Any]) -> dict[str, Any]:
    supplemented: list[str] = []
    schema_fields = dict(llm_facts.get("schema_fields") or {})
    for field_name in SUPPLEMENTABLE_FIELDS:
        current = llm_facts.get(field_name)
        incoming = regex_facts.get(field_name)
        if not isinstance(current, dict) or not isinstance(incoming, dict):
            continue
        if current.get("status") not in {None, "missing"}:
            continue
        if incoming.get("status") not in {"extracted", "found_unverified", "conflict", "assumed"}:
            continue
        if incoming.get("value") in (None, "", []):
            continue
        note = "Supplemented from the deterministic parser because LLM extraction did not find this field."
        llm_facts[field_name] = {
            **incoming,
            "notes": f"{incoming.get('notes') + ' ' if incoming.get('notes') else ''}{note}".strip(),
        }
        if field_name in schema_fields:
            schema_status = {
                "extracted": "found",
                "found_unverified": "ambiguous",
                "conflict": "conflicting",
                "assumed": "ambiguous",
            }.get(str(incoming.get("status")), "found")
            schema_fields[field_name] = {
                **schema_fields[field_name],
                "status": schema_status,
                "value": incoming.get("value"),
                "evidence": incoming.get("evidence") or [],
                "notes": note,
            }
        supplemented.append(field_name)
    if supplemented:
        llm_facts["schema_fields"] = schema_fields
        missing = [item for item in (llm_facts.get("missing_information") or []) if item not in supplemented]
        notes = list(llm_facts.get("extraction_notes") or [])
        notes.append("Deterministic parser supplemented missing LLM fields: " + ", ".join(supplemented) + ".")
        llm_facts["extraction_notes"] = notes
        llm_facts["supplemented_fields"] = supplemented
        _refresh_composite_fields(llm_facts)
        llm_facts["missing_information"] = _missing_information_labels(llm_facts)
    return llm_facts


def _refresh_composite_fields(facts: dict[str, Any]) -> None:
    pricing = facts.get("pricing")
    if isinstance(pricing, dict):
        value = dict(pricing.get("value") or {})
        statuses = []
        for field_name in ("annual_license_usd", "implementation_fee_usd", "annual_support_usd", "three_year_tco_usd"):
            fact = facts.get(field_name)
            if isinstance(fact, dict):
                value[field_name] = fact
                statuses.append(fact.get("status"))
        pricing_status = "extracted"
        if any(status == "conflict" for status in statuses):
            pricing_status = "conflict"
        elif any(status in {"found_unverified", "assumed"} for status in statuses):
            pricing_status = "found_unverified"
        elif statuses and all(status == "missing" for status in statuses):
            pricing_status = "missing"
        facts["pricing"] = {**pricing, "value": value, "status": pricing_status}

    sla = facts.get("sla_commitments")
    sla_uptime = facts.get("sla_uptime") if isinstance(facts.get("sla_uptime"), dict) else {}
    if isinstance(sla, dict) and sla_uptime:
        sla_value = dict(sla.get("value") or {})
        sla_value["uptime_percent"] = sla_uptime.get("value") if sla_uptime.get("status") != "missing" else None
        sla_value["uptime_contractual"] = sla_uptime.get("status") == "extracted"
        facts["sla_commitments"] = {**sla, "value": sla_value, "status": sla_uptime.get("status") or sla.get("status")}


def _missing_information_labels(facts: dict[str, Any]) -> list[str]:
    labels = {
        "vendor_name": "vendor name",
        "technical_capabilities": "technical capabilities",
        "proposed_solution": "proposed solution",
        "sla_uptime": "SLA uptime",
        "support_hours": "support hours",
        "implementation_timeline": "implementation timeline",
        "support_model": "support model",
        "certifications": "certifications",
        "contractual_terms": "contractual terms",
        "p1_response_time": "P1 response",
    }
    missing = [
        label
        for field_name, label in labels.items()
        if (facts.get(field_name) or {}).get("status") == "missing"
    ]
    missing.extend(
        field_name
        for field_name in ("annual_license_usd", "implementation_fee_usd", "annual_support_usd", "three_year_tco_usd")
        if (facts.get(field_name) or {}).get("status") == "missing"
    )
    return missing


def _resolved_analysis_method(record: EvaluationRecord, method: str | None = None) -> str:
    if method in {"llm", "deterministic"}:
        return method
    if record.engine in {"workflow", "mock"}:
        return "deterministic"
    return "llm" if llm_analysis_enabled() else "deterministic"


def compare_vendor(
    record: EvaluationRecord,
    vendor_id: str,
    method: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    existing = None if force else completed_comparison(record, vendor_id)
    if existing and _method_compatible(existing.get("comparison_method"), method):
        return existing

    def _produce() -> dict[str, Any]:
        current = store.get(record.evaluation_id) or record
        reused = None if force else completed_comparison(current, vendor_id)
        if reused and _method_compatible(reused.get("comparison_method"), method):
            return reused
        extraction = completed_extraction(current, vendor_id) or extract_vendor(current, vendor_id, method=method)
        current = store.get(record.evaluation_id) or current
        requirements = get_requirements_payload(current)
        documents = [item for item in document_payloads(current) if item.get("vendor_id") == vendor_id]
        started_at = utc_now()
        comparison, usage, request_count = compare_vendor_semantics(
            extraction,
            requirements,
            documents,
            use_llm=_resolved_analysis_method(current, method) == "llm",
        )
        if comparison.get("comparison_method") in {"llm", "deterministic_fallback"}:
            record_logical_operation_if_needed(
                current.evaluation_id,
                purpose="semantic_comparison",
                usage=usage,
                entity_id=vendor_id,
                request_count=request_count,
                method=str(comparison.get("comparison_method")),
            )

        def _mutate(latest: EvaluationRecord) -> None:
            latest.analysis = persist_stage(
                latest.analysis or {},
                stage="comparison",
                entity_id=vendor_id,
                payload=comparison,
                provenance_payload=provenance(
                    "comparison",
                    method=str(comparison.get("comparison_method") or method or "deterministic"),
                    started_at=started_at,
                ),
            )

        store.update(current.evaluation_id, _mutate)
        return comparison

    produced = run_stage(
        record.evaluation_id,
        "compare",
        _produce,
        entity_id=vendor_id,
        wait_for=[("extract", vendor_id)],
    )
    if produced is not None:
        return produced
    refreshed = store.get(record.evaluation_id) or record
    snapshot = completed_comparison(refreshed, vendor_id)
    if snapshot is None:
        raise ValueError(f"Comparison for {vendor_id} did not complete.")
    return snapshot


def score_one_vendor(record: EvaluationRecord, vendor_id: str) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    wait_for_stage(record.evaluation_id, "extract", vendor_id)
    wait_for_stage(record.evaluation_id, "compare", vendor_id)
    wait_for_stage(record.evaluation_id, "risks", vendor_id)
    extraction = completed_extraction(record, vendor_id) or extract_vendor(record, vendor_id)
    record = store.get(record.evaluation_id) or record
    comparison = completed_comparison(record, vendor_id) or compare_vendor(record, vendor_id)
    record = store.get(record.evaluation_id) or record
    if completed_risks(record, vendor_id) is None:
        analyze_vendor(record, vendor_id)
        record = store.get(record.evaluation_id) or record
    snapshot = scoring_snapshot(record)
    extraction = _apply_display_name(record, snapshot["extractions"].get(vendor_id) or extraction)
    comparison = snapshot["comparisons"].get(vendor_id) or comparison
    risks = snapshot["risks"]
    extractions = list(snapshot["extractions"].values()) or [extraction]
    record = _canonicalize_record(record)
    issues = validate_requirement_definitions(record.requirements)
    blocking = [item for item in issues if "has no configured threshold" in item]
    if blocking:
        raise ValueError("Requirement validation failed before scoring: " + " ".join(blocking))
    score = score_vendor(
        extraction,
        record.requirements.evaluation,
        comparison=comparison,
        risks=risks,
        peer_tcos=collect_peer_tcos(extractions),
    )
    payload = score.model_dump()

    def _mutate(current: EvaluationRecord) -> None:
        current.analysis = persist_stage(
            current.analysis or {},
            stage="score",
            entity_id=vendor_id,
            payload=payload,
            provenance_payload=provenance("score", method="deterministic"),
        )

    store.update(record.evaluation_id, _mutate)
    return payload


def analyze_vendor(
    record: EvaluationRecord,
    vendor_id: str,
    method: str | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    record = store.get(record.evaluation_id) or record
    existing = None if force else completed_risks(record, vendor_id)
    if existing is not None:
        return existing

    def _produce() -> list[dict[str, Any]]:
        current = store.get(record.evaluation_id) or record
        current = _canonicalize_record(current)
        reused = None if force else completed_risks(current, vendor_id)
        if reused is not None:
            return reused
        extraction = completed_extraction(current, vendor_id) or extract_vendor(current, vendor_id, method=method)
        current = store.get(record.evaluation_id) or current
        comparison = completed_comparison(current, vendor_id)
        documents = [item for item in document_payloads(current) if item.get("vendor_id") == vendor_id]
        started_at = utc_now()
        risks, usage, request_count = analyze_vendor_risks_llm(
            extraction,
            current.requirements.evaluation,
            comparison,
            documents,
            use_llm=_resolved_analysis_method(current, method) == "llm",
        )
        if any(item.get("analysis_method") in {"llm", "deterministic_fallback"} for item in risks) or (
            _resolved_analysis_method(current, method) == "llm"
        ):
            record_logical_operation_if_needed(
                current.evaluation_id,
                purpose="risk_analysis",
                usage=usage,
                entity_id=vendor_id,
                request_count=request_count,
                method=str((risks[0] or {}).get("analysis_method") if risks else "llm"),
            )

        def _mutate(latest: EvaluationRecord) -> None:
            latest.analysis = persist_stage(
                latest.analysis or {},
                stage="risk",
                entity_id=vendor_id,
                payload=risks,
                provenance_payload=provenance(
                    "risk",
                    method=str((risks[0] or {}).get("analysis_method") if risks else method or "deterministic"),
                    started_at=started_at,
                ),
            )

        store.update(current.evaluation_id, _mutate)
        return risks

    produced = run_stage(
        record.evaluation_id,
        "risks",
        _produce,
        entity_id=vendor_id,
        wait_for=[("extract", vendor_id)],
    )
    if produced is not None:
        return produced
    refreshed = store.get(record.evaluation_id) or record
    snapshot = completed_risks(refreshed, vendor_id)
    if snapshot is None:
        raise ValueError(f"Risk analysis for {vendor_id} did not complete.")
    return snapshot


def verify_record_evidence(
    record: EvaluationRecord,
    claims: list[dict[str, Any]] | str | None = None,
    method: str | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    record = store.get(record.evaluation_id) or record
    if not force and claims in (None, [], "") and completed_evidence(record) is not None:
        return completed_evidence(record) or []
    for vendor in record.vendors:
        wait_for_stage(record.evaluation_id, "extract", vendor.vendor_id)
    owner = begin_stage(record.evaluation_id, "evidence")
    if not owner:
        wait_for_stage(record.evaluation_id, "evidence")
        refreshed = store.get(record.evaluation_id) or record
        snapshot = completed_evidence(refreshed)
        if snapshot is not None and claims in (None, [], ""):
            return snapshot
        owner = begin_stage(record.evaluation_id, "evidence")
    record = store.get(record.evaluation_id) or record
    documents = document_payloads(record)
    try:
        return _verify_record_evidence_unlocked(record, claims, method)
    except Exception as exc:
        if owner:
            end_stage(record.evaluation_id, "evidence", error=exc)
            owner = False
        raise
    finally:
        if owner:
            end_stage(record.evaluation_id, "evidence")


def _verify_record_evidence_unlocked(
    record: EvaluationRecord,
    claims: list[dict[str, Any]] | str | None,
    method: str | None,
) -> list[dict[str, Any]]:
    documents = document_payloads(record)
    if isinstance(claims, str):
        from app.services.evidence import parse_claims_payload

        claims = parse_claims_payload(claims)
    if not claims:
        claims = []
        for extraction in ((record.analysis or {}).get("extractions") or {}).values():
            vendor = (extraction.get("vendor_name") or {}).get("value") or extraction.get("vendor_id")
            sla_fact = extraction.get("sla_uptime") or {}
            sla = ((extraction.get("sla_commitments") or {}).get("value") or {}).get("uptime_percent")
            if sla is None:
                sla = sla_fact.get("value")
            tco = (((extraction.get("pricing") or {}).get("value") or {}).get("three_year_tco_usd") or {}).get("value")
            saml = (extraction.get("saml_sso") or {}).get("value")
            p1 = (extraction.get("p1_response_time") or {}).get("value")
            rto_fact = extraction.get("rto_hours") or {}
            rpo_fact = extraction.get("rpo_hours") or {}
            rto = rto_fact.get("value")
            rpo = rpo_fact.get("value")
            sla_unverified = sla_fact.get("status") == "found_unverified" or (
                ((extraction.get("sla_commitments") or {}).get("value") or {}).get("uptime_contractual") is False
            )
            if sla is not None and sla_unverified:
                claims.append(
                    {
                        "claim": f"{vendor} availability {sla}% is a nonbinding target without a binding SLA schedule",
                        "field": "sla_uptime",
                    }
                )
            elif sla is not None:
                claims.append({"claim": f"{vendor} contractual uptime {sla}%", "field": "sla_uptime"})
            if tco is not None:
                claims.append({"claim": f"{vendor} three-year TCO {int(tco) if isinstance(tco, float) and tco.is_integer() else tco}", "field": "pricing"})
            if saml:
                claims.append({"claim": f"{vendor} SAML 2.0 SSO: {saml}", "field": "saml"})
            if p1:
                claims.append({"claim": f"{vendor} P1 response {p1}", "field": "p1"})
            if rto is not None and rto_fact.get("status") == "found_unverified":
                claims.append({"claim": f"{vendor} RTO {rto} hours is a target pending contractual confirmation", "field": "rto"})
            elif rto is not None:
                claims.append({"claim": f"{vendor} RTO {rto} hours", "field": "rto"})
            if rpo is not None and rpo_fact.get("status") == "found_unverified":
                claims.append({"claim": f"{vendor} RPO {rpo} hours is a target pending contractual confirmation", "field": "rpo"})
            elif rpo is not None:
                claims.append({"claim": f"{vendor} RPO {rpo} hours", "field": "rpo"})
    checks, usage, request_count = verify_claims_with_llm(
        claims,
        documents,
        use_llm=_resolved_analysis_method(record, method) == "llm",
    )
    if any(item.get("verification_method") in {"llm", "deterministic_fallback"} for item in checks):
        record_logical_operation_if_needed(
            record.evaluation_id,
            purpose="evidence_verification",
            usage=usage,
            entity_id=None,
            request_count=request_count,
            method=str(checks[0].get("verification_method") if checks else "llm"),
        )

    started_at = utc_now()

    def _mutate(current: EvaluationRecord) -> None:
        current.analysis = persist_stage(
            current.analysis or {},
            stage="evidence",
            entity_id=None,
            payload=checks,
            provenance_payload=provenance(
                "evidence",
                method=str(checks[0].get("verification_method") if checks else method or "deterministic"),
                started_at=started_at,
            ),
        )

    store.update(record.evaluation_id, _mutate)
    return checks


def generate_report_from_analysis(record: EvaluationRecord) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    for vendor in record.vendors:
        wait_for_stage(record.evaluation_id, "extract", vendor.vendor_id)
        wait_for_stage(record.evaluation_id, "compare", vendor.vendor_id)
        wait_for_stage(record.evaluation_id, "risks", vendor.vendor_id)
    wait_for_stage(record.evaluation_id, "evidence")
    record = store.get(record.evaluation_id) or record

    frozen = (record.analysis or {}).get("report_snapshot")
    if not (isinstance(frozen, dict) and frozen.get("immutable") and frozen.get("complete")):
        for vendor in record.vendors:
            if not any(doc.vendor_id == vendor.vendor_id for doc in record.documents):
                continue
            if completed_extraction(record, vendor.vendor_id) is None:
                extract_vendor(record, vendor.vendor_id)
                record = store.get(record.evaluation_id) or record
        snapshot = scoring_snapshot(record)
        for vendor_id, extraction in snapshot["extractions"].items():
            if completed_comparison(record, vendor_id) is None:
                compare_vendor(record, vendor_id)
                record = store.get(record.evaluation_id) or record
            if completed_risks(record, vendor_id) is None:
                analyze_vendor(record, vendor_id)
                record = store.get(record.evaluation_id) or record
        if completed_evidence(record) is None:
            verify_record_evidence(record)
            record = store.get(record.evaluation_id) or record

        def _freeze(current: EvaluationRecord) -> None:
            current.analysis = freeze_report_snapshot(current.analysis or {})

        store.update(record.evaluation_id, _freeze)
        record = store.get(record.evaluation_id) or record

    snapshot = scoring_snapshot(record)
    record = _canonicalize_record(record)
    issues = validate_requirement_definitions(record.requirements)
    blocking = [item for item in issues if "has no configured threshold" in item]
    if blocking:
        raise ValueError("Requirement validation failed before scoring: " + " ".join(blocking))
    extractions = [_apply_display_name(record, item) for item in snapshot["extractions"].values()]
    comparisons = list(snapshot["comparisons"].values())
    risks_raw = snapshot["risks"]
    evidence = snapshot["evidence"]

    scores: list[VendorScore] = []
    peer_tcos = collect_peer_tcos(extractions)
    comparison_by_id = {item["vendor_id"]: item for item in comparisons}
    for extraction in extractions:
        comparison = comparison_by_id.get(extraction["vendor_id"])
        scores.append(
            score_vendor(
                extraction,
                record.requirements.evaluation,
                comparison=comparison,
                risks=risks_raw,
                peer_tcos=peer_tcos,
            )
        )
    from app.schemas import EvidenceCheck

    report = build_decision_report(
        record.evaluation_id,
        extractions,
        comparisons,
        scores,
        [RiskItem.model_validate(item) for item in risks_raw],
        [EvidenceCheck.model_validate(item) for item in evidence],
        requirement_issues=issues,
    )
    report_payload = report.model_dump()
    scores_payload = {item.vendor_id: item.model_dump() for item in scores}

    def _mutate(current: EvaluationRecord) -> None:
        current.report = report
        analysis = current.analysis or {}
        analysis["scores"] = scores_payload
        analysis["requirement_validation"] = issues
        analysis["scoring_snapshot_id"] = snapshot.get("snapshot_id")
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return report_payload


def reanalyze_evaluation(
    evaluation_id: str,
    *,
    stages: list[str] | None = None,
    vendor_id: str | None = None,
    method: str | None = None,
) -> dict[str, Any]:
    """Archive the current immutable analysis and run a fresh analysis without destroying history."""
    record = store.get(evaluation_id)
    if record is None:
        raise KeyError(evaluation_id)
    requested = stages or ["extraction", "comparison", "risk", "evidence"]

    def _archive(current: EvaluationRecord) -> None:
        current.analysis = archive_current_analysis(current.analysis or {})
        current.report = None

    store.update(evaluation_id, _archive)
    record = store.get(evaluation_id) or record
    vendors = [item for item in record.vendors if vendor_id is None or item.vendor_id == vendor_id]
    if "extraction" in requested:
        for vendor in vendors:
            if any(doc.vendor_id == vendor.vendor_id for doc in record.documents):
                extract_vendor(record, vendor.vendor_id, method=method, force=True)
                record = store.get(evaluation_id) or record
    if "comparison" in requested:
        for vendor in vendors:
            if completed_extraction(record, vendor.vendor_id):
                compare_vendor(record, vendor.vendor_id, method=method, force=True)
                record = store.get(evaluation_id) or record
    if "risk" in requested:
        for vendor in vendors:
            if completed_extraction(record, vendor.vendor_id):
                analyze_vendor(record, vendor.vendor_id, method=method, force=True)
                record = store.get(evaluation_id) or record
    if "evidence" in requested:
        verify_record_evidence(record, method=method, force=True)
        record = store.get(evaluation_id) or record
    return generate_report_from_analysis(record)
