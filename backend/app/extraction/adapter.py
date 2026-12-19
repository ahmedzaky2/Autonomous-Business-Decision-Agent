from __future__ import annotations

import re
from typing import Any

from app.extraction.schemas import ExtractedField, ExtractionResult
from app.schemas import EvidenceRef, ExtractedFact


STATUS_MAP = {
    "found": "extracted",
    "not_found": "missing",
    "ambiguous": "found_unverified",
    "conflicting": "conflict",
    "not_applicable": "not_applicable",
}


def extraction_result_to_vendor_facts(result: ExtractionResult) -> dict[str, Any]:
    """Map generic schema extraction into the existing vendor-evaluation fact dictionary."""
    facts = {name: _to_legacy_fact(field).model_dump() for name, field in result.fields.items()}
    sla_uptime = _legacy(facts, "sla_uptime")
    support_hours = _legacy(facts, "support_hours")
    response_time = _legacy(facts, "p1_response_time")
    timeline = _legacy(facts, "implementation_timeline")
    certifications = _legacy(facts, "certifications")
    iso = _legacy(facts, "iso27001")

    pricing_fields = {
        "annual_license_usd": _legacy(facts, "annual_license_usd"),
        "implementation_fee_usd": _legacy(facts, "implementation_fee_usd"),
        "annual_support_usd": _legacy(facts, "annual_support_usd"),
        "three_year_tco_usd": _legacy(facts, "three_year_tco_usd"),
    }
    assumptions: list[str] = []
    tco = pricing_fields["three_year_tco_usd"]
    if tco.status == "missing" and all(
        isinstance(pricing_fields[key].value, (int, float))
        for key in ("annual_license_usd", "implementation_fee_usd", "annual_support_usd")
    ):
        calculated = (
            float(pricing_fields["annual_license_usd"].value) * 3
            + float(pricing_fields["implementation_fee_usd"].value)
            + float(pricing_fields["annual_support_usd"].value) * 3
        )
        assumptions.append(
            "3-year TCO was calculated from extracted license, implementation, and support fees; it was not stated as a single figure."
        )
        pricing_fields["three_year_tco_usd"] = ExtractedFact(
            value=_whole_number(calculated),
            status="assumed",
            evidence=pricing_fields["annual_license_usd"].evidence,
            notes=assumptions[-1],
        )

    missing_pricing = [name for name, fact in pricing_fields.items() if fact.status == "missing"]
    pricing_status = "extracted"
    if any(fact.status == "conflict" for fact in pricing_fields.values()):
        pricing_status = "conflict"
    elif any(fact.status in {"found_unverified", "assumed"} for fact in pricing_fields.values()):
        pricing_status = "found_unverified"
    elif missing_pricing:
        pricing_status = "missing" if len(missing_pricing) == 4 else "extracted"

    sla_value = {
        "uptime_percent": sla_uptime.value if sla_uptime.status != "missing" else None,
        "uptime_contractual": sla_uptime.status == "extracted",
        "support_hours": support_hours.value if support_hours.status != "missing" else None,
        "priority_1_response": response_time.value if response_time.status != "missing" else None,
        "priority_1_response_hours": _parse_hours(str(response_time.value)) if response_time.value else None,
    }
    if sla_uptime.status == "conflict" or support_hours.status == "conflict":
        sla_status = "conflict"
    elif sla_uptime.status == "found_unverified":
        sla_status = "found_unverified"
    elif sla_uptime.status == "missing" and support_hours.status == "missing":
        sla_status = "missing"
    else:
        sla_status = "extracted"

    missing_information = [
        name
        for name, fact in {
            "vendor name": _legacy(facts, "vendor_name"),
            "technical capabilities": _legacy(facts, "technical_capabilities"),
            "proposed solution": _legacy(facts, "proposed_solution"),
            "SLA uptime": sla_uptime,
            "support hours": support_hours,
            "implementation timeline": timeline,
            "support model": _legacy(facts, "support_model"),
            "certifications": certifications,
            "contractual terms": _legacy(facts, "contractual_terms"),
            "P1 response": response_time,
        }.items()
        if fact.status == "missing"
    ]
    missing_information.extend(missing_pricing)

    payload = {
        "vendor_id": result.entity_id,
        "vendor_name": facts.get("vendor_name") or ExtractedFact().model_dump(),
        "technical_capabilities": facts.get("technical_capabilities") or ExtractedFact().model_dump(),
        "proposed_solution": facts.get("proposed_solution") or ExtractedFact().model_dump(),
        "pricing": ExtractedFact(
            value={key: fact.model_dump() for key, fact in pricing_fields.items()} | {"currency": "USD"},
            status=pricing_status,
            evidence=_collect_evidence(pricing_fields.values()),
            notes=("Missing pricing fields: " + ", ".join(missing_pricing)) if missing_pricing else None,
        ).model_dump(),
        "sla_commitments": ExtractedFact(
            value=sla_value,
            status=sla_status,
            evidence=sla_uptime.evidence + support_hours.evidence + response_time.evidence,
        ).model_dump(),
        "sla_uptime": sla_uptime.model_dump(),
        "support_hours": support_hours.model_dump(),
        "implementation_timeline": timeline.model_dump(),
        "support_model": _legacy(facts, "support_model").model_dump(),
        "certifications": ExtractedFact(
            value={"raw": certifications.value, "iso27001": iso.value},
            status=certifications.status if certifications.status != "missing" else iso.status,
            evidence=certifications.evidence or iso.evidence,
        ).model_dump(),
        "contractual_terms": _legacy(facts, "contractual_terms").model_dump(),
        "annual_license_usd": pricing_fields["annual_license_usd"].model_dump(),
        "implementation_fee_usd": pricing_fields["implementation_fee_usd"].model_dump(),
        "annual_support_usd": pricing_fields["annual_support_usd"].model_dump(),
        "three_year_tco_usd": pricing_fields["three_year_tco_usd"].model_dump(),
        "saml_sso": _legacy(facts, "saml_sso").model_dump(),
        "rto_hours": _legacy(facts, "rto_hours").model_dump(),
        "rpo_hours": _legacy(facts, "rpo_hours").model_dump(),
        "p1_response_time": response_time.model_dump(),
        "missing_information": missing_information,
        "assumptions": assumptions,
        "source_documents": result.source_documents,
        "injection_signals": result.injection_signals,
        "extraction_method": result.extraction_method,
        "extraction_schema": result.schema_name,
        "schema_fields": {name: field.model_dump() for name, field in result.fields.items()},
        "llm_request_count": result.llm_request_count,
        "token_usage": result.token_usage.model_dump(),
        "fallback_reason": result.fallback_reason,
        "extraction_notes": result.notes,
    }
    if "iso27001" in facts:
        payload["iso27001"] = facts["iso27001"]
    return payload


def _to_legacy_fact(field: ExtractedField) -> ExtractedFact:
    status = STATUS_MAP.get(field.status, "missing")
    if field.status == "found" and (field.inferred or not field.explicit):
        status = "found_unverified"
    value = field.value
    if field.status == "not_found":
        value = None
    evidence = [
        EvidenceRef(
            document_id=item.document_id,
            filename=item.filename or item.document_id,
            page_number=item.page_number,
            excerpt=item.excerpt,
            field=field.name,
        )
        for item in field.evidence
    ]
    notes = field.notes
    if field.status == "found" and field.inferred:
        notes = notes or "Value was inferred from document context rather than stated explicitly."
    return ExtractedFact(value=value, status=status, evidence=evidence, notes=notes)  # type: ignore[arg-type]


def _legacy(facts: dict[str, Any], name: str) -> ExtractedFact:
    payload = facts.get(name) or ExtractedFact().model_dump()
    return ExtractedFact.model_validate(payload)


def _collect_evidence(facts) -> list[EvidenceRef]:
    evidence: list[EvidenceRef] = []
    for fact in facts:
        evidence.extend(fact.evidence)
    return evidence


def _whole_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _parse_hours(value: str | None) -> float | None:
    if not value:
        return None
    lowered = value.lower()
    minute = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", lowered)
    if minute:
        return float(minute.group(1)) / 60.0
    hour = re.search(r"(\d+(?:\.\d+)?)\s*(?:business\s+)?(?:hours?|hrs?|h)\b", lowered)
    if hour:
        return float(hour.group(1))
    return None
