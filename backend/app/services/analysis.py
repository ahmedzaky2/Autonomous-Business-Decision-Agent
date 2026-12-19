from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import get_settings
from app.documents.extractor import extract_document
from app.schemas import EvaluationRecord, RiskItem, VendorScore
from app.services.comparison import compare_capabilities
from app.services.evidence import verify_claims
from app.services.parsing import extract_vendor_facts
from app.services.report import build_decision_report
from app.services.requirements import canonicalize_requirements, validate_requirement_definitions
from app.services.risks import analyze_risks
from app.services.scoring import collect_peer_tcos, normalize_weights, score_vendor
from app.store import store


def _canonicalize_record(record: EvaluationRecord) -> EvaluationRecord:
    requirements, notes = canonicalize_requirements(record.requirements)
    if notes:
        record.requirements = requirements
        analysis = record.analysis or {}
        analysis["requirement_canonicalization"] = notes
        record.analysis = analysis
        store.save(record)
        record = store.get(record.evaluation_id) or record
    return record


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


def extract_vendor(record: EvaluationRecord, vendor_id: str, document_id: str | None = None) -> dict[str, Any]:
    documents = [
        item
        for item in document_payloads(record)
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
    facts = extract_vendor_facts(vendor_id, usable)
    facts = _apply_display_name(record, facts)

    def _mutate(current: EvaluationRecord) -> None:
        analysis = current.analysis or {}
        extractions = dict(analysis.get("extractions") or {})
        extractions[vendor_id] = facts
        analysis["extractions"] = extractions
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return facts


def compare_vendor(record: EvaluationRecord, vendor_id: str) -> dict[str, Any]:
    extraction = ((record.analysis or {}).get("extractions") or {}).get(vendor_id)
    if not extraction:
        extraction = extract_vendor(record, vendor_id)
        record = store.get(record.evaluation_id) or record
    comparison = compare_capabilities(extraction, record.requirements.summary).model_dump()

    def _mutate(current: EvaluationRecord) -> None:
        analysis = current.analysis or {}
        comparisons = dict(analysis.get("comparisons") or {})
        comparisons[vendor_id] = comparison
        analysis["comparisons"] = comparisons
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return comparison


def score_one_vendor(record: EvaluationRecord, vendor_id: str) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    analysis = record.analysis or {}
    extraction = (analysis.get("extractions") or {}).get(vendor_id) or extract_vendor(record, vendor_id)
    record = store.get(record.evaluation_id) or record
    analysis = record.analysis or {}
    extraction = _apply_display_name(record, extraction)
    comparison = (analysis.get("comparisons") or {}).get(vendor_id)
    if not comparison:
        comparison = compare_vendor(record, vendor_id)
        record = store.get(record.evaluation_id) or record
        analysis = record.analysis or {}
    risks = analysis.get("risks") or []
    extractions = list((analysis.get("extractions") or {}).values())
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
        analysis = current.analysis or {}
        scores = dict(analysis.get("scores") or {})
        scores[vendor_id] = payload
        analysis["scores"] = scores
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return payload


def analyze_vendor(record: EvaluationRecord, vendor_id: str) -> list[dict[str, Any]]:
    record = store.get(record.evaluation_id) or record
    record = _canonicalize_record(record)
    extraction = ((record.analysis or {}).get("extractions") or {}).get(vendor_id) or extract_vendor(record, vendor_id)
    record = store.get(record.evaluation_id) or record
    risks = [item.model_dump() for item in analyze_risks(extraction, record.requirements.evaluation)]

    def _mutate(current: EvaluationRecord) -> None:
        analysis = current.analysis or {}
        existing = [item for item in (analysis.get("risks") or []) if item.get("vendor_id") != vendor_id]
        analysis["risks"] = existing + risks
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return risks


def verify_record_evidence(record: EvaluationRecord, claims: list[dict[str, Any]] | str | None = None) -> list[dict[str, Any]]:
    record = store.get(record.evaluation_id) or record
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
    checks = [item.model_dump() for item in verify_claims(claims, documents)]

    def _mutate(current: EvaluationRecord) -> None:
        analysis = current.analysis or {}
        analysis["evidence"] = checks
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return checks


def generate_report_from_analysis(record: EvaluationRecord) -> dict[str, Any]:
    record = store.get(record.evaluation_id) or record
    analysis = record.analysis or {}
    for vendor in record.vendors:
        if not any(doc.vendor_id == vendor.vendor_id for doc in record.documents):
            continue
        extraction = ((record.analysis or {}).get("extractions") or {}).get(vendor.vendor_id) or {}
        stale = not extraction or not (extraction.get("technical_capabilities") or {}).get("value")
        if vendor.vendor_id not in ((record.analysis or {}).get("extractions") or {}) or stale:
            extract_vendor(record, vendor.vendor_id)
            record = store.get(record.evaluation_id) or record
    extractions = list(((record.analysis or {}).get("extractions") or {}).values())
    for extraction in extractions:
        compare_vendor(record, extraction["vendor_id"])
        record = store.get(record.evaluation_id) or record
    comparisons = list(((record.analysis or {}).get("comparisons") or {}).values())
    for extraction in extractions:
        analyze_vendor(record, extraction["vendor_id"])
        record = store.get(record.evaluation_id) or record
    risks_raw = (record.analysis or {}).get("risks") or []
    record = _canonicalize_record(record)
    issues = validate_requirement_definitions(record.requirements)
    blocking = [item for item in issues if "has no configured threshold" in item]
    if blocking:
        raise ValueError("Requirement validation failed before scoring: " + " ".join(blocking))
    previous_claims = []
    for item in (record.analysis or {}).get("evidence") or []:
        claim_text = str(item.get("claim") or "").strip()
        if claim_text and not claim_text.startswith("[") and not claim_text.lower().endswith("vendor proposal"):
            previous_claims.append({"claim": claim_text, "field": (item.get("references") or [{}])[0].get("field")})
    evidence = verify_record_evidence(record)
    if previous_claims:
        extra = [item.model_dump() for item in verify_claims(previous_claims, document_payloads(record))]
        seen = {item["claim"] for item in evidence}
        evidence.extend(item for item in extra if item["claim"] not in seen)
    record = store.get(record.evaluation_id) or record
    extractions = [_apply_display_name(record, item) for item in ((record.analysis or {}).get("extractions") or {}).values()]

    scores: list[VendorScore] = []
    peer_tcos = collect_peer_tcos(extractions)
    comparison_by_id = {item["vendor_id"]: item for item in comparisons}
    for extraction in extractions:
        comparison = comparison_by_id.get(extraction["vendor_id"]) or compare_capabilities(
            extraction, record.requirements.summary
        ).model_dump()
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
        analysis["evidence"] = evidence
        analysis["requirement_validation"] = issues
        current.analysis = analysis

    store.update(record.evaluation_id, _mutate)
    return report_payload
