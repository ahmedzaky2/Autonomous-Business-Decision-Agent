from app.schemas import DEFAULT_REQUIREMENTS
from app.services.scoring import evaluate_mandatory, normalize_weights, rank_scores, score_vendor


def _extraction(**overrides):
    base = {
        "vendor_id": "vendor_b",
        "vendor_name": {"value": "Helios Digital", "status": "extracted"},
        "technical_capabilities": {
            "value": "CRM, case management, analytics, ERP integration, API, SSO, audit logging",
            "status": "extracted",
        },
        "proposed_solution": {"value": "Helios suite", "status": "extracted"},
        "pricing": {
            "status": "extracted",
            "value": {
                "annual_license_usd": {"value": 207000, "status": "extracted"},
                "implementation_fee_usd": {"value": 46000, "status": "extracted"},
                "annual_support_usd": {"value": 25300, "status": "extracted"},
                "three_year_tco_usd": {"value": 742900, "status": "extracted"},
            },
        },
        "sla_commitments": {
            "status": "extracted",
            "value": {
                "uptime_percent": 99.9,
                "support_hours": "24x7 follow-the-sun",
                "priority_1_response": "15 minutes",
            },
        },
        "implementation_timeline": {"value": 14, "status": "extracted"},
        "support_model": {"value": "Dedicated CSM and 24x7", "status": "extracted"},
        "certifications": {"value": {"raw": "ISO 27001: Yes", "iso27001": "Yes"}, "status": "extracted"},
        "contractual_terms": {"value": "MSA with service credits", "status": "extracted"},
        "missing_information": [],
    }
    base.update(overrides)
    return base


def test_weights_are_normalized():
    criteria = DEFAULT_REQUIREMENTS.evaluation.model_copy(deep=True)
    criteria.criteria[0].weight = 40
    criteria.criteria[1].weight = 25
    criteria.criteria[2].weight = 20
    criteria.criteria[3].weight = 15
    normalized = normalize_weights(criteria)
    assert abs(sum(item.weight for item in normalized.criteria) - 1) < 1e-6


def test_mandatory_sla_failure_is_flagged():
    extraction = _extraction(
        vendor_id="vendor_a",
        sla_commitments={
            "status": "extracted",
            "value": {"uptime_percent": 99.0, "support_hours": "business hours", "priority_1_response": "8 hours"},
        },
    )
    failures = evaluate_mandatory(extraction, DEFAULT_REQUIREMENTS.evaluation)
    assert any("99.5" in item or "uptime" in item.lower() for item in failures)


def test_scores_are_deterministic_and_not_price_only():
    cheap_weak = _extraction(
        vendor_id="vendor_a",
        vendor_name={"value": "Northstar Apps", "status": "extracted"},
        technical_capabilities={"value": "CRM, case management, basic analytics, REST API", "status": "extracted"},
        pricing={
            "status": "extracted",
            "value": {
                "annual_license_usd": {"value": 180000, "status": "extracted"},
                "implementation_fee_usd": {"value": 40000, "status": "extracted"},
                "annual_support_usd": {"value": 22000, "status": "extracted"},
                "three_year_tco_usd": {"value": 646000, "status": "extracted"},
            },
        },
        sla_commitments={
            "status": "extracted",
            "value": {"uptime_percent": 99.0, "support_hours": "business hours", "priority_1_response": "8 hours"},
        },
        support_model={"value": "Business-hours mailbox", "status": "extracted"},
    )
    strong = _extraction()
    peers = [646000, 742900]
    score_a = score_vendor(cheap_weak, DEFAULT_REQUIREMENTS.evaluation, peer_tcos=peers)
    score_b = score_vendor(strong, DEFAULT_REQUIREMENTS.evaluation, peer_tcos=peers)
    ranked = rank_scores([score_a, score_b])
    assert score_a.mandatory_compliant is False
    assert score_b.mandatory_compliant is True
    assert ranked[0].vendor_id == "vendor_b"
    assert score_a.financial_score != score_a.weighted_total
