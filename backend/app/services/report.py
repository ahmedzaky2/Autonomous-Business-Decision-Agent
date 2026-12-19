from __future__ import annotations

from typing import Any

from app.schemas import DecisionReport, EvidenceCheck, RiskItem, VendorScore
from app.services.scoring import rank_compliant_scores, rank_scores


def _tco(extraction: dict[str, Any]) -> Any:
    pricing = (extraction.get("pricing") or {}).get("value") or {}
    return (pricing.get("three_year_tco_usd") or {}).get("value")


def _vendor_name(score: VendorScore, extraction: dict[str, Any]) -> str:
    extracted = (extraction.get("vendor_name") or {}).get("value")
    return str(extracted or score.vendor_name or score.vendor_id)


def build_decision_report(
    evaluation_id: str,
    extractions: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    scores: list[VendorScore],
    risks: list[RiskItem],
    evidence_checks: list[EvidenceCheck],
    requirement_issues: list[str] | None = None,
) -> DecisionReport:
    extraction_by_id = {item["vendor_id"]: item for item in extractions}
    for score in scores:
        score.vendor_name = _vendor_name(score, extraction_by_id.get(score.vendor_id, {}))

    score_ranked = rank_scores(scores)
    compliant_ranked = rank_compliant_scores(scores)
    recommended = compliant_ranked[0] if compliant_ranked else None
    alternative = compliant_ranked[1] if len(compliant_ranked) > 1 else None

    ranking_rows = []
    for index, score in enumerate(score_ranked, start=1):
        vendor_risks = [item for item in risks if item.vendor_id == score.vendor_id]
        highest = "low"
        for item in vendor_risks:
            if item.severity == "critical":
                highest = "critical"
                break
            if item.severity == "high":
                highest = "high"
            elif item.severity == "medium" and highest == "low":
                highest = "medium"
        ranking_rows.append(
            {
                "rank": index,
                "ranking_type": "score",
                "vendor_id": score.vendor_id,
                "vendor": score.vendor_name,
                "overall_score": score.weighted_total,
                "technical_score": score.technical_score,
                "financial_score": score.financial_score,
                "sla_score": score.sla_score,
                "risk_level": highest,
                "mandatory_compliance": "pass" if score.mandatory_compliant else "fail",
                "mandatory_failures": score.mandatory_failures,
                "rank_eligible": score.rank_eligible,
                "award_eligible": score.mandatory_compliant,
            }
        )

    comparison_by_id = {item["vendor_id"]: item for item in comparisons}

    technical_comparison = []
    financial_comparison = []
    sla_comparison = []
    mandatory_compliance = []
    missing_information: list[str] = []
    for score in score_ranked:
        extraction = extraction_by_id.get(score.vendor_id, {})
        comparison = comparison_by_id.get(score.vendor_id, {})
        display = score.vendor_name
        technical_comparison.append(
            {
                "vendor": display,
                "compliance": comparison.get("technical_compliance"),
                "gaps": comparison.get("gaps", []),
                "capabilities": (extraction.get("technical_capabilities") or {}).get("value"),
            }
        )
        financial_comparison.append(
            {
                "vendor": display,
                "three_year_tco_usd": _tco(extraction),
                "pricing_status": (extraction.get("pricing") or {}).get("status"),
                "financial_score": score.financial_score,
            }
        )
        sla = (extraction.get("sla_commitments") or {}).get("value") or {}
        sla_comparison.append(
            {
                "vendor": display,
                "uptime_percent": sla.get("uptime_percent"),
                "support_hours": sla.get("support_hours"),
                "priority_1_response": sla.get("priority_1_response"),
                "sla_score": score.sla_score,
            }
        )
        mandatory_compliance.append(
            {
                "vendor": display,
                "compliant": score.mandatory_compliant,
                "failures": score.mandatory_failures,
                "award_eligible": score.rank_eligible,
            }
        )
        for item in extraction.get("missing_information") or []:
            missing_information.append(f"{display}: {item}")

    rationale: list[str] = []
    why_not: list[str] = []
    trade_offs: list[str] = []
    conditions: list[str] = [
        "Human procurement, security, and legal review are required before any award.",
        "Confirm commercial figures and SLA schedules in a final negotiated contract.",
    ]
    limitations = [
        "Scores are produced by deterministic rules from extracted document fields.",
        "Missing or conflicting source data lowers confidence.",
        "This system does not perform OCR on scanned PDFs.",
        "The recommendation is not automatic procurement approval.",
        "Score ranking lists every vendor by weighted score. Award eligibility is limited to vendors that pass mandatory requirements.",
    ]
    if requirement_issues:
        limitations.extend(requirement_issues)

    if recommended:
        rec_extraction = extraction_by_id.get(recommended.vendor_id, {})
        rationale.append(
            f"{recommended.vendor_name} is the highest-ranked vendor that satisfies mandatory requirements, "
            f"with a weighted score of {recommended.weighted_total}."
        )
        rationale.append(
            "Selection is based on technical coverage, commercial completeness, SLA strength, and residual risk, not lowest price alone."
        )
        if alternative:
            rationale.append(
                f"{alternative.vendor_name} is the alternative award-eligible vendor, with a weighted score of {alternative.weighted_total}."
            )
        else:
            rationale.append(
                "No alternative award-eligible vendor is available; remaining vendors failed one or more mandatory requirements."
            )
        cheapest = min(
            (row for row in financial_comparison if isinstance(row.get("three_year_tco_usd"), (int, float))),
            key=lambda row: row["three_year_tco_usd"],
            default=None,
        )
        if cheapest and cheapest["vendor"] != recommended.vendor_name:
            trade_offs.append(
                f"{cheapest['vendor']} has a lower extracted 3-year TCO, but price was not used as the sole decision criterion."
            )
        if rec_extraction.get("assumptions"):
            limitations.extend(rec_extraction["assumptions"])
        for score in score_ranked:
            if score.vendor_id == recommended.vendor_id:
                continue
            reasons = []
            if not score.mandatory_compliant:
                reasons.append("failed mandatory requirements: " + ", ".join(score.mandatory_failures))
            if score.weighted_total < recommended.weighted_total:
                reasons.append(f"lower weighted score ({score.weighted_total})")
            extraction = extraction_by_id.get(score.vendor_id, {})
            if extraction.get("missing_information"):
                reasons.append("incomplete proposal information")
            if not reasons:
                reasons.append("it was not the highest-ranked compliant vendor")
            why_not.append(f"{score.vendor_name} was not selected because it " + "; ".join(reasons) + ".")
        summary = (
            f"Recommended vendor for decision support: {recommended.vendor_name}. "
            f"{len(compliant_ranked)} of {len(score_ranked)} vendors passed mandatory requirements. "
            "Review evidence, trade-offs, and conditions before approval."
        )
    else:
        summary = (
            "No vendor currently satisfies all mandatory requirements. "
            "Do not award based on this evaluation until gaps are closed."
        )
        rationale.append("Every evaluated vendor failed at least one mandatory requirement or lacked sufficient evidence.")
        if score_ranked:
            rationale.append(
                f"Highest score ranking is {score_ranked[0].vendor_name} at {score_ranked[0].weighted_total}, "
                "but score rank is not award eligibility."
            )
        conditions.append("Obtain remediated proposals before reconsidering an award recommendation.")

    return DecisionReport(
        evaluation_id=evaluation_id,
        executive_summary=summary,
        recommended_vendor_id=recommended.vendor_id if recommended else None,
        recommended_vendor_name=recommended.vendor_name if recommended else None,
        alternative_vendor_id=alternative.vendor_id if alternative else None,
        alternative_vendor_name=alternative.vendor_name if alternative else None,
        ranking=ranking_rows,
        technical_comparison=technical_comparison,
        financial_comparison=financial_comparison,
        sla_comparison=sla_comparison,
        risk_assessment=risks,
        mandatory_compliance=mandatory_compliance,
        evidence_references=evidence_checks,
        recommendation_rationale=rationale,
        why_alternatives_not_selected=why_not,
        trade_offs=trade_offs,
        missing_information=missing_information,
        confidence_limitations=limitations,
        conditions_before_approval=conditions,
        scores=score_ranked,
    )
