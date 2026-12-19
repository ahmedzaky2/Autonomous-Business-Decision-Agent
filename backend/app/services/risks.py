from __future__ import annotations

from typing import Any

from app.schemas import EvaluationCriteria, EvidenceRef, RiskItem
from app.services.scoring import _pricing_complete, _sla_contractual, _sla_uptime, _support_24x7


def _refs(extraction: dict[str, Any], field: str) -> list[EvidenceRef]:
    items = (extraction.get(field) or {}).get("evidence") or []
    return [EvidenceRef.model_validate(item) for item in items]


def _sla_threshold(criteria: EvaluationCriteria | None) -> tuple[float | None, str | None]:
    if not criteria:
        return None, None
    for requirement in criteria.mandatory_requirements:
        if requirement.rule == "min_sla_uptime":
            return requirement.threshold, requirement.name
    return None, None


def analyze_risks(extraction: dict[str, Any], criteria: EvaluationCriteria | None = None) -> list[RiskItem]:
    vendor_id = extraction["vendor_id"]
    risks: list[RiskItem] = []
    missing = extraction.get("missing_information") or []
    if missing:
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="Proposal is missing required information: " + ", ".join(missing),
                severity="high" if any("usd" in item or "pricing" in item or "support" in item for item in missing) else "medium",
                evidence=_refs(extraction, "pricing") or _refs(extraction, "support_model"),
                business_impact="Decision confidence is reduced and hidden costs or service gaps may appear after award.",
                mitigation="Request a complete written clarification before any commercial commitment.",
                category="missing_information",
                risk_kind="missing_information",
            )
        )

    threshold, requirement_name = _sla_threshold(criteria)
    uptime = _sla_uptime(extraction)
    if uptime is None:
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="SLA uptime commitment was not found.",
                severity="high",
                evidence=_refs(extraction, "sla_commitments"),
                business_impact=(
                    f"Service reliability cannot be evaluated against {requirement_name}."
                    if requirement_name
                    else "Service reliability cannot be evaluated against the configured SLA requirement."
                ),
                mitigation="Require a signed SLA schedule with uptime, credits, and measurement method.",
                category="weak_sla",
            )
        )
    elif threshold is not None and (uptime < threshold or not _sla_contractual(extraction)):
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description=(
                    f"SLA uptime of {uptime}% is not a verified contractual commitment required by {requirement_name}."
                    if not _sla_contractual(extraction)
                    else f"SLA uptime of {uptime}% is below the configured threshold {threshold}% for {requirement_name}."
                ),
                severity="critical",
                evidence=_refs(extraction, "sla_commitments"),
                business_impact="Higher probability of operational disruption and weaker contractual remedies.",
                mitigation="Do not treat the vendor as fully compliant unless the SLA is improved in writing.",
                category="weak_sla",
            )
        )
    if criteria and any(
        requirement.rule == "support_24x7" or "24x7" in f"{requirement.name} {requirement.description}".lower()
        for requirement in criteria.mandatory_requirements
    ):
        if not _support_24x7(extraction):
            risks.append(
                RiskItem(
                    vendor_id=vendor_id,
                    description="24x7 support coverage is missing or limited to business hours.",
                    severity="medium",
                    evidence=_refs(extraction, "sla_commitments"),
                    business_impact="Priority incidents outside business hours may remain unresolved.",
                    mitigation="Negotiate 24x7 coverage or an approved on-call exception.",
                    category="weak_sla",
                )
            )

    if not _pricing_complete(extraction) or (extraction.get("pricing") or {}).get("status") == "conflict":
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="Pricing is incomplete or conflicting across uploaded documents.",
                severity="high",
                evidence=_refs(extraction, "pricing"),
                business_impact="Total cost of ownership cannot be compared reliably.",
                mitigation="Obtain a complete, reconciled commercial schedule before ranking the vendor as award-ready.",
                category="pricing_uncertainty",
            )
        )

    weeks = (extraction.get("implementation_timeline") or {}).get("value")
    if isinstance(weeks, (int, float)) and weeks > 24:
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description=f"Implementation timeline of {weeks} weeks is long for the requested platform.",
                severity="medium",
                evidence=_refs(extraction, "implementation_timeline"),
                business_impact="Delayed benefits realization and extended dual-running cost.",
                mitigation="Ask for a phased go-live plan with milestone credits.",
                category="timeline",
            )
        )

    terms = str((extraction.get("contractual_terms") or {}).get("value") or "")
    if not terms:
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="Contractual terms were not clearly stated.",
                severity="medium",
                evidence=_refs(extraction, "contractual_terms"),
                business_impact="Liability, exit, and data-return obligations remain ambiguous.",
                mitigation="Issue a contract issues list before commercial close.",
                category="contractual_ambiguity",
            )
        )
    elif any(token in terms.lower() for token in ["tbd", "to be agreed", "subject to", "ambiguous", "not specified", "not attached", "pending"]):
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="Contractual terms contain ambiguity or deferred commercial language.",
                severity="high",
                evidence=_refs(extraction, "contractual_terms"),
                business_impact="Material obligations may change after selection.",
                mitigation="Resolve ambiguous clauses in a marked-up agreement before approval.",
                category="contractual_ambiguity",
            )
        )

    if extraction.get("injection_signals"):
        risks.append(
            RiskItem(
                vendor_id=vendor_id,
                description="Uploaded document contained instruction-like text attempting to influence the evaluation.",
                severity="medium",
                evidence=[],
                business_impact="Untrusted document content could bias an unprotected language model.",
                mitigation="Keep document text isolated from system instructions and rely on deterministic scoring.",
                category="untrusted_content",
            )
        )
    return risks
