from __future__ import annotations

import re
from typing import Any

from app.schemas import CriterionScore, EvaluationCriteria, MandatoryRequirement, VendorScore
from app.services.requirements import canonicalize_evaluation, validate_requirement_definitions


def normalize_weights(criteria: EvaluationCriteria) -> EvaluationCriteria:
    total = sum(item.weight for item in criteria.criteria)
    if total <= 0:
        raise ValueError("Scoring weights must sum to a positive number.")
    if abs(total - 1.0) > 1e-6:
        for item in criteria.criteria:
            item.weight = round(item.weight / total, 6)
        criteria.weights_normalized = True
    else:
        criteria.weights_normalized = True
    return criteria


def _fact(extraction: dict[str, Any], field: str) -> dict[str, Any]:
    value = extraction.get(field)
    return value if isinstance(value, dict) else {}


def _pricing_complete(extraction: dict[str, Any]) -> bool:
    pricing = (extraction.get("pricing") or {}).get("value") or {}
    required = ["annual_license_usd", "implementation_fee_usd", "annual_support_usd"]
    for key in required:
        fact = pricing.get(key) or extraction.get(key) or {}
        if fact.get("status") in {None, "missing"} or fact.get("value") in (None, ""):
            return False
    return True


def _iso27001(extraction: dict[str, Any]) -> bool:
    certs_fact = extraction.get("certifications") or {}
    certs = certs_fact.get("value") or {}
    raw = str(certs.get("iso27001") or certs.get("raw") or "").lower()
    status = certs_fact.get("status")
    if status in {"missing", "found_unverified"}:
        return False
    if any(marker in raw for marker in ["pending", "not supplied", "unverified", "not provided"]):
        return False
    return "yes" in raw or "certified" in raw or "27001" in raw or raw.strip() == "iso 27001 mentioned"


def _sla_uptime(extraction: dict[str, Any]) -> float | None:
    sla = (extraction.get("sla_commitments") or {}).get("value") or {}
    value = sla.get("uptime_percent")
    if value is None:
        value = _fact(extraction, "sla_uptime").get("value")
    if isinstance(value, list) and value:
        numeric = [item for item in value if isinstance(item, (int, float))]
        return min(numeric) if numeric else None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _sla_contractual(extraction: dict[str, Any]) -> bool:
    sla_fact = extraction.get("sla_commitments") or {}
    sla = sla_fact.get("value") or {}
    if sla_fact.get("status") == "found_unverified":
        return False
    if sla.get("uptime_contractual") is False:
        return False
    return sla_fact.get("status") == "extracted" or sla.get("uptime_contractual") is True


def _support_24x7(extraction: dict[str, Any]) -> bool:
    sla = (extraction.get("sla_commitments") or {}).get("value") or {}
    hours = str(sla.get("support_hours") or "").lower()
    model = str((extraction.get("support_model") or {}).get("value") or "").lower()
    p1 = str(sla.get("priority_1_response") or _fact(extraction, "p1_response_time").get("value") or "").lower()
    blob = f"{hours} {model} {p1}"
    return "24x7" in blob or "24/7" in blob or "24 x 7" in blob


def _p1_hours(extraction: dict[str, Any]) -> float | None:
    sla = (extraction.get("sla_commitments") or {}).get("value") or {}
    value = sla.get("priority_1_response_hours")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(sla.get("priority_1_response") or _fact(extraction, "p1_response_time").get("value") or "")
    minute = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", text.lower())
    if minute:
        return float(minute.group(1)) / 60.0
    hour = re.search(r"(\d+(?:\.\d+)?)\s*(?:business\s+)?(?:hours?|hrs?)\b", text.lower())
    if hour:
        return float(hour.group(1))
    return None


def _saml_included(extraction: dict[str, Any]) -> bool:
    fact = _fact(extraction, "saml_sso")
    value = str(fact.get("value") or "").lower()
    capabilities = str((extraction.get("technical_capabilities") or {}).get("value") or "").lower()
    blob = f"{value} {capabilities}"
    if fact.get("status") in {None, "missing", "found_unverified"}:
        if "saml" not in blob and "sso" not in blob:
            return False
        if fact.get("status") == "found_unverified":
            return False
    if any(marker in blob for marker in ["optional", "add-on", "add on", "excluded", "not included", "pending"]):
        return False
    return "included" in blob or "base subscription" in blob or "sso" in blob


def _numeric_fact(extraction: dict[str, Any], field: str) -> tuple[float | None, str]:
    fact = _fact(extraction, field)
    value = fact.get("value")
    status = str(fact.get("status") or "missing")
    if isinstance(value, (int, float)):
        return float(value), status
    return None, status


def _hours_limit(text: str, label: str) -> float | None:
    match = re.search(rf"{label}[^0-9]{{0,12}}(?:<=|≤|max(?:imum)?|within)?\s*(\d+(?:\.\d+)?)\s*h", text, re.I)
    if match:
        return float(match.group(1))
    match = re.search(rf"{label}.*?(\d+(?:\.\d+)?)\s*hour", text, re.I)
    if match:
        return float(match.group(1))
    return None


def _requirement_blob(requirement: MandatoryRequirement) -> str:
    return f"{requirement.name} {requirement.description}".lower()


def _evaluate_saml(extraction: dict[str, Any]) -> bool:
    return _saml_included(extraction)


def _evaluate_dr(extraction: dict[str, Any], requirement: MandatoryRequirement) -> bool:
    blob = _requirement_blob(requirement)
    rto, rto_status = _numeric_fact(extraction, "rto_hours")
    rpo, rpo_status = _numeric_fact(extraction, "rpo_hours")
    rto_limit = requirement.threshold if "rpo" not in blob and requirement.threshold is not None else _hours_limit(blob, "rto")
    rpo_limit = _hours_limit(blob, "rpo")
    if rto_limit is None:
        rto_limit = 8.0 if "8" in blob else None
    if rpo_limit is None:
        rpo_limit = 1.0 if "rpo" in blob else None
    if rto_status != "extracted" or rpo_status != "extracted":
        return False
    if rto is None or rpo is None:
        return False
    if rto_limit is not None and rto > rto_limit:
        return False
    if rpo_limit is not None and rpo > rpo_limit:
        return False
    return True


def _evaluate_p1(extraction: dict[str, Any], requirement: MandatoryRequirement) -> bool:
    hours = _p1_hours(extraction)
    p1_fact = _fact(extraction, "p1_response_time")
    if p1_fact.get("status") in {"missing", "found_unverified"} or hours is None:
        return False
    limit = 1.0
    blob = _requirement_blob(requirement)
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:hour|hr)", blob)
    if match:
        limit = float(match.group(1))
    minute = re.search(r"(\d+(?:\.\d+)?)\s*minute", blob)
    if minute:
        limit = float(minute.group(1)) / 60.0
    if hours > limit:
        return False
    if "24x7" in blob or "24/7" in blob or "24 x 7" in blob:
        return _support_24x7(extraction)
    return True


def evaluate_mandatory(extraction: dict[str, Any], criteria: EvaluationCriteria) -> list[str]:
    failures: list[str] = []
    for requirement in criteria.mandatory_requirements:
        blob = _requirement_blob(requirement)
        if requirement.rule == "iso27001" and not _iso27001(extraction):
            failures.append(requirement.name)
        elif requirement.rule == "min_sla_uptime":
            if requirement.threshold is None:
                failures.append(requirement.name)
                continue
            uptime = _sla_uptime(extraction)
            contractual_required = "contractual" in blob
            if uptime is None or uptime < requirement.threshold:
                failures.append(requirement.name)
            elif contractual_required and not _sla_contractual(extraction):
                failures.append(requirement.name)
        elif requirement.rule == "pricing_complete" and not _pricing_complete(extraction):
            failures.append(requirement.name)
        elif requirement.rule == "max_implementation_weeks":
            weeks = (extraction.get("implementation_timeline") or {}).get("value")
            if not isinstance(weeks, (int, float)) or (
                requirement.threshold is not None and weeks > requirement.threshold
            ):
                failures.append(requirement.name)
        elif requirement.rule == "support_24x7":
            if "p1" in blob or "response" in blob:
                if not _evaluate_p1(extraction, requirement):
                    failures.append(requirement.name)
            elif not _support_24x7(extraction):
                failures.append(requirement.name)
        elif requirement.rule == "custom":
            passed = False
            if "saml" in blob or "sso" in blob:
                passed = _evaluate_saml(extraction)
            elif "rto" in blob or "rpo" in blob or "disaster" in blob:
                passed = _evaluate_dr(extraction, requirement)
            elif "p1" in blob or "response" in blob:
                passed = _evaluate_p1(extraction, requirement)
            elif "iso" in blob:
                passed = _iso27001(extraction)
            else:
                structured = " ".join(
                    [
                        str((extraction.get("technical_capabilities") or {}).get("value") or ""),
                        str((extraction.get("saml_sso") or {}).get("value") or ""),
                        str((extraction.get("support_model") or {}).get("value") or ""),
                    ]
                ).lower()
                tokens = [token for token in re.findall(r"[a-z0-9]+", blob) if len(token) > 3]
                passed = bool(tokens) and sum(1 for token in tokens if token in structured) >= max(1, len(tokens) // 3)
            if not passed:
                failures.append(requirement.name)
    return failures


def _technical_score(extraction: dict[str, Any], comparison: dict[str, Any] | None) -> tuple[float, str, bool]:
    coverage = (comparison or {}).get("requirement_coverage") or []
    text = str((extraction.get("technical_capabilities") or {}).get("value") or "").lower()
    if coverage:
        met = sum(1 for item in coverage if item.get("status") in {"met", "supported"})
        partial = sum(1 for item in coverage if item.get("status") in {"partial", "partially_supported"})
        score = ((met + 0.5 * partial) / len(coverage)) * 100
        if score == 0 and text:
            keywords = [
                "crm",
                "case management",
                "analytics",
                "erp",
                "api",
                "sso",
                "saml",
                "audit",
                "ingestion",
                "metadata",
                "workflow",
                "rbac",
                "search",
            ]
            hits = sum(1 for word in keywords if word in text)
            score = min(100.0, 35 + hits * 7)
            return round(score, 2), "Score derived from extracted capability evidence after coverage mapping.", False
        return round(score, 2), "Score derived from deterministic requirement coverage.", False
    if not text:
        return 20.0, "Technical capabilities were missing.", True
    keywords = ["crm", "case management", "analytics", "erp", "api", "sso", "saml", "audit", "ingestion", "metadata"]
    hits = sum(1 for word in keywords if word in text)
    return round(min(100.0, 35 + hits * 9), 2), "Score derived from extracted capability keywords.", False


def _financial_score(extraction: dict[str, Any], peer_tcos: list[float]) -> tuple[float, str, bool]:
    pricing = (extraction.get("pricing") or {}).get("value") or {}
    tco_fact = pricing.get("three_year_tco_usd") or extraction.get("three_year_tco_usd") or {}
    tco = tco_fact.get("value")
    if isinstance(tco, list):
        return 25.0, "Conflicting TCO values reduced financial confidence.", True
    if not isinstance(tco, (int, float)):
        return 15.0, "Financial proposal is incomplete; missing-data penalty applied.", True
    if not peer_tcos:
        return 70.0, "TCO extracted; no peer comparison available.", False
    lowest = min(peer_tcos)
    highest = max(peer_tcos)
    if highest == lowest:
        competitiveness = 80.0
    else:
        competitiveness = 100 - ((float(tco) - lowest) / (highest - lowest) * 40)
    completeness = 100.0 if _pricing_complete(extraction) else 55.0
    score = 0.65 * competitiveness + 0.35 * completeness
    return round(max(0.0, min(100.0, score)), 2), "Score uses TCO relative to peers and proposal completeness. Lowest price is not an automatic win.", False


def _sla_score(extraction: dict[str, Any], criteria: EvaluationCriteria | None = None) -> tuple[float, str, bool]:
    uptime = _sla_uptime(extraction)
    missing = uptime is None
    score = 20.0
    notes = []
    threshold = None
    if criteria:
        for requirement in criteria.mandatory_requirements:
            if requirement.rule == "min_sla_uptime" and requirement.threshold is not None:
                threshold = requirement.threshold
                break
    if uptime is None:
        notes.append("SLA uptime missing")
    elif threshold is not None:
        notes.append(f"Configured uptime threshold {threshold}%")
        if uptime >= threshold:
            score = 95.0
        elif uptime >= threshold - 0.4:
            score = 82.0
        elif uptime >= threshold - 0.9:
            score = 58.0
        else:
            score = 35.0
    elif uptime >= 99.9:
        score = 95.0
    elif uptime >= 99.5:
        score = 82.0
    elif uptime >= 99.0:
        score = 58.0
    else:
        score = 35.0
    if not _sla_contractual(extraction) and uptime is not None:
        score = min(score, 60.0)
        notes.append("Uptime is not a verified contractual commitment")
        missing = True
    if _support_24x7(extraction):
        score = min(100.0, score + 8)
        notes.append("24x7 support present")
    else:
        notes.append("24x7 support not confirmed")
    sla = (extraction.get("sla_commitments") or {}).get("value") or {}
    if not sla.get("priority_1_response"):
        score -= 8
        missing = True
        notes.append("P1 response time missing")
    return round(max(0.0, score), 2), "; ".join(notes), missing


def _risk_score(extraction: dict[str, Any], risks: list[dict[str, Any]] | None) -> tuple[float, str, bool]:
    vendor_risks = [item for item in (risks or []) if item.get("vendor_id") == extraction.get("vendor_id")]
    severity_weight = {"low": 5, "medium": 12, "high": 22, "critical": 35}
    penalty = sum(severity_weight.get(item.get("severity", "medium"), 12) for item in vendor_risks)
    missing = bool(extraction.get("missing_information"))
    score = max(0.0, 100.0 - penalty - (8 if missing else 0))
    return round(score, 2), f"{len(vendor_risks)} risks identified; missing information={missing}.", missing


def score_vendor(
    extraction: dict[str, Any],
    criteria: EvaluationCriteria,
    comparison: dict[str, Any] | None = None,
    risks: list[dict[str, Any]] | None = None,
    peer_tcos: list[float] | None = None,
) -> VendorScore:
    criteria, _notes = canonicalize_evaluation(criteria)
    issues = validate_requirement_definitions(criteria)
    missing_threshold = [item for item in issues if "has no configured threshold" in item]
    if missing_threshold:
        raise ValueError("Requirement validation failed before scoring: " + " ".join(missing_threshold))
    criteria = normalize_weights(criteria.model_copy(deep=True))
    technical, technical_note, technical_missing = _technical_score(extraction, comparison)
    financial, financial_note, financial_missing = _financial_score(extraction, peer_tcos or [])
    sla, sla_note, sla_missing = _sla_score(extraction, criteria)
    risk, risk_note, risk_missing = _risk_score(extraction, risks)

    category_scores = {
        "technical": (technical, technical_note, technical_missing),
        "financial": (financial, financial_note, financial_missing),
        "sla": (sla, sla_note, sla_missing),
        "risk": (risk, risk_note, risk_missing),
        "support": (sla, sla_note, sla_missing),
        "other": (technical, technical_note, technical_missing),
    }

    criterion_scores: list[CriterionScore] = []
    weighted_total = 0.0
    uncertainty: list[str] = []
    missing_penalty = 0.0
    for criterion in criteria.criteria:
        category = criterion.category
        if category == "other" and "risk" in criterion.name.lower():
            category = "risk"
        raw, rationale, missing = category_scores.get(category, category_scores["other"])
        if missing:
            missing_penalty += 3.0
            uncertainty.append(f"{criterion.name}: source data incomplete")
        weighted = raw * criterion.weight
        weighted_total += weighted
        criterion_scores.append(
            CriterionScore(
                criterion_id=criterion.id,
                criterion_name=criterion.name,
                category=criterion.category,
                raw_score=raw,
                weight=criterion.weight,
                weighted_score=round(weighted, 2),
                rationale=rationale,
                missing_data=missing,
            )
        )

    weighted_total = max(0.0, weighted_total - missing_penalty)
    failures = evaluate_mandatory(extraction, criteria)
    vendor_name = (extraction.get("vendor_name") or {}).get("value") or extraction.get("vendor_id")
    if isinstance(vendor_name, list):
        vendor_name = vendor_name[0]
    compliant = not failures
    return VendorScore(
        vendor_id=extraction["vendor_id"],
        vendor_name=str(vendor_name),
        criterion_scores=criterion_scores,
        technical_score=technical,
        financial_score=financial,
        sla_score=sla,
        weighted_total=round(weighted_total, 2),
        mandatory_failures=failures,
        mandatory_compliant=compliant,
        missing_data_penalty=missing_penalty,
        uncertainty=uncertainty,
        rank_eligible=compliant,
    )


def rank_scores(scores: list[VendorScore]) -> list[VendorScore]:
    return sorted(
        scores,
        key=lambda item: (item.weighted_total, item.mandatory_compliant),
        reverse=True,
    )


def rank_compliant_scores(scores: list[VendorScore]) -> list[VendorScore]:
    return sorted(
        [item for item in scores if item.mandatory_compliant],
        key=lambda item: item.weighted_total,
        reverse=True,
    )


def collect_peer_tcos(extractions: list[dict[str, Any]]) -> list[float]:
    values: list[float] = []
    for extraction in extractions:
        pricing = (extraction.get("pricing") or {}).get("value") or {}
        tco = (pricing.get("three_year_tco_usd") or extraction.get("three_year_tco_usd") or {}).get("value")
        if isinstance(tco, (int, float)):
            values.append(float(tco))
    return values
