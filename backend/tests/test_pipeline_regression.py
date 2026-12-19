from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.documents.extractor import extract_document
from app.main import app
from app.schemas import (
    BusinessRequirements,
    Criterion,
    EvaluationCriteria,
    MandatoryRequirement,
)
from app.services.evidence import verify_claims
from app.services.parsing import extract_vendor_facts
from app.services.requirements import canonicalize_requirements, validate_requirement_definitions
from app.services.scoring import evaluate_mandatory, score_vendor
from app.store import store

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
client = TestClient(app)

SYNTHETIC_REQUIREMENTS = BusinessRequirements(
    summary=(
        "The platform must support document ingestion and indexing, metadata extraction, role-based access control, "
        "configurable approvals, audit history, search, reporting and integration APIs. Mandatory: SAML 2.0 SSO included "
        "in base offer; contractual monthly availability >=99.9%; P1 response <=1 hour with 24x7 coverage; "
        "RTO <=8 hours and RPO <=1 hour."
    ),
    business_goals=["Meet mandatory requirements", "Compare technical and commercial proposals"],
    evaluation=EvaluationCriteria(
        criteria=[
            Criterion(id="technical", name="Technical capabilities", description="Coverage of required platform capabilities.", weight=0.40, category="technical"),
            Criterion(id="financial", name="Financial proposal", description="Three-year TCO completeness.", weight=0.25, category="financial"),
            Criterion(id="sla", name="SLA commitments", description="Uptime, support, and response times.", weight=0.20, category="sla"),
            Criterion(id="risk", name="Implementation and business risk", description="Timeline and contractual clarity.", weight=0.15, category="risk"),
        ],
        mandatory_requirements=[
            MandatoryRequirement(
                id="saml",
                name="SAML 2.0 SSO included",
                description="SAML 2.0 SSO must be included in the base offer, not priced as an optional add-on.",
                rule="custom",
            ),
            MandatoryRequirement(
                id="sla_uptime",
                name="Minimum 99.9% contractual uptime",
                description="Contractual monthly availability must be at least 99.9%.",
                rule="min_sla_uptime",
                threshold=99.9,
            ),
            MandatoryRequirement(
                id="p1_response",
                name="P1 response within one hour, 24x7",
                description="P1 incidents must receive an initial response within 60 minutes, with 24x7 coverage.",
                rule="custom",
            ),
            MandatoryRequirement(
                id="dr",
                name="Disaster recovery objectives",
                description="Contractual RTO must be <=8 hours and RPO <=1 hour.",
                rule="custom",
            ),
        ],
        constraints=["A vendor that fails a mandatory requirement cannot be treated as fully compliant."],
        weights_normalized=True,
    ),
)


def _facts(filename: str, vendor_id: str) -> dict:
    path = SAMPLES / filename
    extracted = extract_document(path, path.suffix)
    return extract_vendor_facts(
        vendor_id,
        [
            {
                "document_id": f"doc_{vendor_id}",
                "vendor_id": vendor_id,
                "filename": filename,
                "pages": extracted["pages"],
                "full_text": extracted["full_text"],
            }
        ],
    )


def test_synthetic_extraction_preserves_found_and_missing_fields():
    northstar = _facts("Vendor_A_Northstar_Digital_Solutions.pdf", "vendor_a")
    bluepeak = _facts("Vendor_B_BluePeak_Enterprise_Technologies.pdf", "vendor_b")
    crestline = _facts("Vendor_C_Crestline_Systems_Group.pdf", "vendor_c")

    assert northstar["vendor_name"]["value"] == "Northstar Digital Solutions"
    assert "optional" in str(northstar["saml_sso"]["value"]).lower()
    assert northstar["sla_uptime"]["value"] == 99.0
    assert northstar["p1_response_time"]["value"]
    assert "4" in str(northstar["p1_response_time"]["value"])
    assert northstar["rto_hours"]["status"] == "missing"
    assert northstar["rpo_hours"]["status"] == "missing"
    assert northstar["three_year_tco_usd"]["value"] == 259000
    assert northstar["technical_capabilities"]["status"] == "extracted"
    assert "27001" in str(northstar["certifications"]["value"])
    assert northstar["implementation_fee_usd"]["value"] == 25000
    assert northstar["annual_license_usd"]["value"] != 0

    assert bluepeak["vendor_name"]["value"] == "BluePeak Enterprise Technologies"
    assert "included" in str(bluepeak["saml_sso"]["value"]).lower()
    assert bluepeak["sla_uptime"]["value"] == 99.9
    assert bluepeak["sla_commitments"]["value"]["priority_1_response_hours"] == 0.5
    assert "24x7" in str(bluepeak["support_hours"]["value"]).lower()
    assert bluepeak["rto_hours"]["value"] == 8
    assert bluepeak["rpo_hours"]["value"] == 1
    assert bluepeak["three_year_tco_usd"]["value"] == 300400
    assert bluepeak["implementation_fee_usd"]["value"] == 28000

    assert crestline["technical_capabilities"]["status"] == "extracted"
    assert crestline["sla_uptime"]["status"] == "found_unverified"
    assert crestline["p1_response_time"]["status"] == "missing"
    assert crestline["rto_hours"]["status"] == "found_unverified"
    assert crestline["implementation_fee_usd"]["status"] == "missing"
    assert crestline["annual_support_usd"]["status"] == "missing"
    assert crestline["three_year_tco_usd"]["status"] == "missing"
    assert crestline["three_year_tco_usd"]["value"] is None
    assert crestline["certifications"]["status"] == "found_unverified"
    assert crestline["implementation_fee_usd"]["value"] is None


def test_negative_saml_claim_is_not_verified_from_title_page():
    path = SAMPLES / "Vendor_B_BluePeak_Enterprise_Technologies.pdf"
    extracted = extract_document(path, ".pdf")
    documents = [
        {
            "document_id": "doc_b",
            "vendor_id": "vendor_b",
            "filename": path.name,
            "pages": extracted["pages"],
            "full_text": extracted["full_text"],
        }
    ]
    results = verify_claims(
        [
            {
                "claim": "BluePeak Enterprise Technologies does not provide SAML evidence",
                "field": "saml",
            }
        ],
        documents,
    )
    assert results[0].status == "contradicted"
    assert results[0].verified is False
    assert results[0].references
    excerpt = results[0].references[0].excerpt.lower()
    assert "saml" in excerpt or "sso" in excerpt
    assert "vendor proposal" not in excerpt
    assert results[0].references[0].document_id == "doc_b"
    assert results[0].explanation


def test_requirement_threshold_mismatch_is_detected():
    mismatched = SYNTHETIC_REQUIREMENTS.model_copy(deep=True)
    mismatched.evaluation.mandatory_requirements[1].name = "Minimum 90% contractual uptime"
    mismatched.evaluation.mandatory_requirements[1].threshold = 90.0
    issues = validate_requirement_definitions(mismatched)
    assert any("99.9" in item and "90" in item for item in issues)


def test_stale_sla_threshold_is_aligned_when_name_and_description_agree():
    stale = SYNTHETIC_REQUIREMENTS.model_copy(deep=True)
    stale.evaluation.mandatory_requirements[1].threshold = 99.5
    aligned, notes = canonicalize_requirements(stale)
    assert aligned.evaluation.mandatory_requirements[1].threshold == 99.9
    assert notes
    extraction = _facts("Vendor_B_BluePeak_Enterprise_Technologies.pdf", "vendor_b")
    score = score_vendor(extraction, stale.evaluation)
    assert score.mandatory_compliant is True


def test_mandatory_and_rank_eligibility_follow_configured_rules():
    northstar = _facts("Vendor_A_Northstar_Digital_Solutions.pdf", "vendor_a")
    bluepeak = _facts("Vendor_B_BluePeak_Enterprise_Technologies.pdf", "vendor_b")
    crestline = _facts("Vendor_C_Crestline_Systems_Group.pdf", "vendor_c")
    criteria = SYNTHETIC_REQUIREMENTS.evaluation

    northstar_failures = evaluate_mandatory(northstar, criteria)
    bluepeak_failures = evaluate_mandatory(bluepeak, criteria)
    crestline_failures = evaluate_mandatory(crestline, criteria)
    assert northstar_failures
    assert bluepeak_failures == []
    assert crestline_failures

    northstar_score = score_vendor(northstar, criteria)
    bluepeak_score = score_vendor(bluepeak, criteria)
    crestline_score = score_vendor(crestline, criteria)
    assert northstar_score.mandatory_compliant is False
    assert northstar_score.rank_eligible is False
    assert northstar_score.technical_score > 0
    assert bluepeak_score.mandatory_compliant is True
    assert bluepeak_score.rank_eligible is True
    assert crestline_score.mandatory_compliant is False
    assert crestline_score.rank_eligible is False
    assert crestline_score.technical_score > 0


def test_synthetic_workflow_recommends_bluepeak():
    created = client.post(
        "/api/v1/evaluations",
        json={
            "name": "Synthetic document platform evaluation",
            "project_description": "Select a secure enterprise document and workflow platform.",
            "requirements": SYNTHETIC_REQUIREMENTS.model_dump(),
        },
    ).json()
    evaluation_id = created["evaluation_id"]
    uploads = [
        ("vendor_a", "Northstar Digital Solutions", "Vendor_A_Northstar_Digital_Solutions.pdf"),
        ("vendor_b", "BluePeak Enterprise Technologies", "Vendor_B_BluePeak_Enterprise_Technologies.pdf"),
        ("vendor_c", "Crestline Systems Group", "Vendor_C_Crestline_Systems_Group.pdf"),
    ]
    for vendor_id, vendor_name, filename in uploads:
        with (SAMPLES / filename).open("rb") as handle:
            response = client.post(
                f"/api/v1/evaluations/{evaluation_id}/documents",
                data={"vendor_id": vendor_id, "vendor_name": vendor_name},
                files={"file": (filename, handle, "application/pdf")},
            )
            assert response.status_code == 201, response.text

    started = client.post(f"/api/v1/evaluations/{evaluation_id}/run", json={"engine": "workflow"})
    assert started.status_code == 202
    report = None
    for _ in range(50):
        current = client.get(f"/api/v1/evaluations/{evaluation_id}").json()
        if current["status"] == "completed":
            report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
            break
        if current["status"] == "failed":
            raise AssertionError(current.get("error"))
        import time

        time.sleep(0.2)
    assert report is not None
    assert report["recommended_vendor_name"] == "BluePeak Enterprise Technologies"
    names = {row["vendor"] for row in report["ranking"]}
    assert names == {
        "Northstar Digital Solutions",
        "BluePeak Enterprise Technologies",
        "Crestline Systems Group",
    }
    compliance = {item["vendor"]: item for item in report["mandatory_compliance"]}
    assert compliance["BluePeak Enterprise Technologies"]["compliant"] is True
    assert compliance["Northstar Digital Solutions"]["compliant"] is False
    assert compliance["Crestline Systems Group"]["compliant"] is False
    bluepeak_missing = [item for item in report["missing_information"] if item.startswith("BluePeak")]
    assert not any("technical capabilities" in item or "vendor name" in item or "SLA uptime" in item for item in bluepeak_missing)
    record = store.get(evaluation_id)
    assert record is not None
    extraction = record.analysis["extractions"]["vendor_b"]
    assert extraction["vendor_name"]["value"] == "BluePeak Enterprise Technologies"
    assert extraction["three_year_tco_usd"]["value"] == 300400
    scores = record.analysis["scores"]
    assert scores["vendor_b"]["rank_eligible"] is True
    assert scores["vendor_a"]["rank_eligible"] is False
    assert all(item.get("status") for item in report["evidence_references"])
    assert all(item.get("references") for item in report["evidence_references"] if item.get("status") == "supported")
