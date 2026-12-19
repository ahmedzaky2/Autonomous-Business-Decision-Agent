from __future__ import annotations

from typing import Any

from app.schemas import CapabilityComparison, EvidenceRef

CAPABILITY_CATALOG = [
    ("crm", "CRM / customer records", ["crm", "customer record"]),
    ("case management", "Case management", ["case management"]),
    ("analytics", "Operational analytics", ["analytics", "reporting", "dashboard"]),
    ("erp", "ERP integration", ["erp"]),
    ("api", "Documented APIs", ["api", "rest api", "integration api"]),
    ("sso", "SSO / enterprise identity", ["sso", "saml"]),
    ("audit", "Audit logging", ["audit"]),
    ("document ingestion", "Document ingestion and indexing", ["document ingestion", "ingestion", "indexing"]),
    ("metadata", "Metadata extraction", ["metadata"]),
    ("rbac", "Role-based access control", ["role-based", "rbac", "role/group"]),
    ("approvals", "Configurable approvals", ["approval", "workflow"]),
    ("search", "Search", ["search"]),
]


def _required_capabilities(requirements_summary: str) -> list[tuple[str, str, list[str]]]:
    summary = (requirements_summary or "").lower()
    required = [
        item
        for item in CAPABILITY_CATALOG
        if item[0] in summary or any(term in summary for term in item[2])
    ]
    return required or [(key, label, terms) for key, label, terms in CAPABILITY_CATALOG[:7]]


def compare_capabilities(extraction: dict[str, Any], requirements_summary: str) -> CapabilityComparison:
    capabilities_text = " ".join(
        [
            str((extraction.get("technical_capabilities") or {}).get("value") or ""),
            str((extraction.get("proposed_solution") or {}).get("value") or ""),
            str((extraction.get("saml_sso") or {}).get("value") or ""),
        ]
    ).lower()
    coverage = []
    gaps = []
    evidence: list[EvidenceRef] = []
    for key, label, terms in _required_capabilities(requirements_summary):
        present = any(term in capabilities_text for term in [key, *terms])
        status = "met" if present else "missing"
        if not present:
            gaps.append(label)
        coverage.append({"requirement": label, "status": status, "matched_term": key if present else None})
    for field in ("technical_capabilities", "proposed_solution"):
        for item in (extraction.get(field) or {}).get("evidence") or []:
            evidence.append(EvidenceRef.model_validate(item))

    met = sum(1 for item in coverage if item["status"] == "met")
    if not coverage:
        compliance = "unknown"
    elif met == len(coverage):
        compliance = "compliant"
    elif met >= max(1, len(coverage) // 2):
        compliance = "partial"
    elif met == 0:
        compliance = "unknown" if not capabilities_text.strip() else "non_compliant"
    else:
        compliance = "non_compliant"

    unverified = []
    tech_status = (extraction.get("technical_capabilities") or {}).get("status")
    if tech_status not in {"extracted", "found_unverified"}:
        unverified.append("Technical capability claims could not be fully verified from labeled proposal fields.")
    if extraction.get("injection_signals"):
        unverified.append("Document contained instruction-like text that was ignored as untrusted content.")

    return CapabilityComparison(
        vendor_id=extraction["vendor_id"],
        requirement_coverage=coverage,
        technical_compliance=compliance,  # type: ignore[arg-type]
        gaps=gaps,
        supporting_evidence=evidence,
        unverified_claims=unverified,
    )
