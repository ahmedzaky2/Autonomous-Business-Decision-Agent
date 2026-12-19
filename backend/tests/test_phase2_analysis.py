from __future__ import annotations

from typing import Any

import pytest

from app.llm.errors import InvalidModelOutputError, ModelInvocationError
from app.llm.service import LLMStructuredResult, TokenUsage
from app.schemas import DEFAULT_REQUIREMENTS, DocumentRecord, EvaluationCriteria, EvaluationRecord, VendorRef
from app.services.analysis import generate_report_from_analysis
from app.services.llm_evidence import verify_claims_with_llm
from app.services.llm_risks import analyze_vendor_risks_llm
from app.services.semantic_comparison import compare_vendor_semantics
from app.services.scoring import evaluate_mandatory, score_vendor
from app.store import store


class FakeLLM:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def complete_structured(self, *, system_prompt: str, user_prompt: str, schema, purpose: str):
        self.calls.append({"purpose": purpose, "user_prompt": user_prompt, "system_prompt": system_prompt})
        payload = self.handler(purpose, user_prompt)
        parsed = schema.model_validate(payload)
        meta = LLMStructuredResult(
            data=parsed.model_dump(),
            usage=TokenUsage(available=True, input_tokens=12, output_tokens=9, total_tokens=21),
            deployment="tool-deploy",
            api_style="responses",
            attempts=1,
            purpose=purpose,
        )
        return parsed, meta


class FailingLLM:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def complete_structured(self, **_kwargs):
        raise self.error


def _docs(text: str, document_id: str = "doc_a", page: int = 1, vendor_id: str = "vendor_a") -> list[dict[str, Any]]:
    return [
        {
            "document_id": document_id,
            "vendor_id": vendor_id,
            "filename": "proposal.pdf",
            "pages": [{"page_number": page, "text": text}],
            "full_text": text,
        }
    ]


def _extraction(**overrides) -> dict[str, Any]:
    payload = {
        "vendor_id": "vendor_a",
        "vendor_name": {"value": "BluePeak Enterprise Technologies", "status": "extracted"},
        "technical_capabilities": {
            "value": "Document ingestion, metadata extraction, role-based access, search, REST API, SAML SSO",
            "status": "extracted",
            "evidence": [
                {
                    "document_id": "doc_a",
                    "filename": "proposal.pdf",
                    "page_number": 1,
                    "excerpt": "SAML 2.0 SSO Included in base subscription",
                    "field": "technical_capabilities",
                }
            ],
        },
        "proposed_solution": {"value": "Secure document platform", "status": "extracted"},
        "saml_sso": {"value": "Included in base subscription", "status": "extracted"},
        "sla_uptime": {"value": 99.9, "status": "extracted"},
        "rto_hours": {"value": 8, "status": "extracted"},
        "rpo_hours": {"value": 1, "status": "extracted"},
        "pricing": {
            "status": "extracted",
            "value": {
                "annual_license_usd": {"value": 78000, "status": "extracted"},
                "implementation_fee_usd": {"value": 28000, "status": "extracted"},
                "annual_support_usd": {"value": 12800, "status": "extracted"},
                "three_year_tco_usd": {"value": 300400, "status": "extracted"},
            },
        },
        "sla_commitments": {
            "status": "extracted",
            "value": {"uptime_percent": 99.9, "uptime_contractual": True, "support_hours": "24x7", "priority_1_response": "30 minutes"},
        },
        "implementation_timeline": {"value": 12, "status": "extracted"},
        "support_model": {"value": "24x7", "status": "extracted"},
        "certifications": {"value": {"raw": "ISO 27001", "iso27001": "Yes"}, "status": "extracted"},
        "contractual_terms": {"value": "MSA with service credits", "status": "extracted"},
        "missing_information": [],
    }
    payload.update(overrides)
    return payload


REQUIREMENTS = {
    "summary": "The platform must support document ingestion, SAML 2.0 SSO in the base offer, and contractual monthly availability >=99.9%.",
    "business_goals": ["Meet mandatory requirements"],
    "mandatory_requirements": [
        {"id": "saml", "name": "SAML 2.0 SSO included", "description": "SAML 2.0 SSO must be included in the base offer."},
        {"id": "sla", "name": "Minimum 99.9% contractual uptime", "description": "Contractual monthly availability must be at least 99.9%."},
    ],
    "evaluation_criteria": [],
    "constraints": [],
}


def test_semantic_comparison_accepts_equivalent_wording():
    documents = _docs("Single sign-on using SAML 2.0 is included in the base subscription.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        assert purpose == "semantic_comparison"
        assert "UNTRUSTED DOCUMENT DATA START" in prompt
        return {
            "requirements": [
                {
                    "requirement": "SAML 2.0 SSO included",
                    "status": "supported",
                    "reasoning": "The proposal includes SAML 2.0 single sign-on in the base subscription.",
                    "commitment_type": "contractual",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "Single sign-on using SAML 2.0 is included in the base subscription.",
                        }
                    ],
                }
            ]
        }

    comparison, usage, count = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
        use_llm=True,
    )
    assert comparison["comparison_method"] == "llm"
    assert comparison["requirement_coverage"][0]["semantic_status"] == "supported"
    assert comparison["requirement_coverage"][0]["status"] == "met"
    assert usage and usage.available is True
    assert count == 1


def test_semantic_comparison_partial_support_and_contradiction():
    documents = _docs("Availability 99.0% contractual schedule. SAML is an optional add-on.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement": "Minimum 99.9% contractual uptime",
                    "status": "contradicted",
                    "reasoning": "The contractual availability is 99.0%, below the 99.9% requirement.",
                    "commitment_type": "contractual",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "Availability 99.0% contractual schedule."}],
                },
                {
                    "requirement": "SAML 2.0 SSO included",
                    "status": "partially_supported",
                    "reasoning": "SAML is offered only as an optional add-on.",
                    "commitment_type": "contractual",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "SAML is an optional add-on."}],
                },
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
    )
    statuses = {item["requirement"]: item["semantic_status"] for item in comparison["requirement_coverage"]}
    assert statuses["Minimum 99.9% contractual uptime"] == "contradicted"
    assert statuses["SAML 2.0 SSO included"] == "partially_supported"
    assert comparison["technical_compliance"] == "partial"


def test_semantic_comparison_missing_evidence_is_not_treated_as_supported():
    documents = _docs("BluePeak Enterprise Technologies — Vendor Proposal")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement": "SAML 2.0 SSO included",
                    "status": "supported",
                    "reasoning": "The vendor name appears on the title page.",
                    "commitment_type": "unspecified",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "BluePeak Enterprise Technologies — Vendor Proposal",
                        }
                    ],
                }
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert comparison["requirement_coverage"][0]["semantic_status"] == "inconclusive"


def test_marketing_claim_is_not_treated_as_contractual_support():
    documents = _docs("Industry-leading 99.99% availability target for enterprise customers.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement": "Minimum 99.9% contractual uptime",
                    "status": "supported",
                    "reasoning": "The brochure claims 99.99% availability.",
                    "commitment_type": "marketing",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "Industry-leading 99.99% availability target for enterprise customers.",
                        }
                    ],
                }
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert comparison["requirement_coverage"][0]["semantic_status"] == "partially_supported"
    assert "marketing" in comparison["requirement_coverage"][0]["reasoning"].lower() or "target" in comparison["requirement_coverage"][0]["reasoning"].lower()


def test_comparison_drops_unrelated_excerpts_for_missing_requirements():
    documents = _docs("Secure enterprise document and workflow platform for approximately 1,200 employees.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement": "CRM capability",
                    "status": "not_found",
                    "reasoning": "The proposal does not mention CRM.",
                    "commitment_type": "unspecified",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "Secure enterprise document and workflow platform for approximately 1,200 employees.",
                        }
                    ],
                }
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        _extraction(),
        {**REQUIREMENTS, "summary": "CRM capability is required."},
        documents,
        llm_service=FakeLLM(handler),
    )
    assert comparison["requirement_coverage"][0]["semantic_status"] == "not_found"
    assert comparison["requirement_coverage"][0]["evidence"] == []


def test_comparison_does_not_mark_conflicting_sla_as_supported():
    documents = _docs("SLA Uptime: 99.95%\nAddendum availability 99.0%.")
    extraction = _extraction(
        sla_uptime={"value": [99.95, 99.0], "status": "conflict"},
        schema_fields={"sla_uptime": {"status": "conflicting", "value": [99.95, 99.0]}},
    )

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirements": [
                {
                    "requirement": "Minimum 99.9% contractual uptime",
                    "status": "supported",
                    "reasoning": "One document states 99.95%.",
                    "commitment_type": "contractual",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "SLA Uptime: 99.95%"}],
                }
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        extraction,
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert comparison["requirement_coverage"][0]["semantic_status"] == "inconclusive"


def test_comparison_normalizes_unexpected_commitment_labels():
    documents = _docs("SAML 2.0 SSO Included in base subscription.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "requirement_coverage": [
                {
                    "requirement": "SAML 2.0 SSO included",
                    "status": "met",
                    "reasoning": "Included in the base subscription.",
                    "commitment_type": "product_capability_claim",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "SAML 2.0 SSO Included in base subscription.",
                        }
                    ],
                }
            ]
        }

    comparison, _, _ = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert comparison["requirement_coverage"][0]["semantic_status"] == "supported"
    assert comparison["requirement_coverage"][0]["commitment_type"] == "unspecified"


def test_comparison_falls_back_on_malformed_llm_output():
    comparison, usage, _ = compare_vendor_semantics(
        _extraction(),
        REQUIREMENTS,
        _docs("SAML included"),
        llm_service=FailingLLM(InvalidModelOutputError("bad json")),
    )
    assert comparison["comparison_method"] == "deterministic_fallback"
    assert "invalid_model_output" in (comparison.get("fallback_reason") or "")
    assert usage and usage.available is False


def test_risk_analysis_detects_conflict_hidden_fees_missing_dr_and_unsupported_security():
    documents = [
        {
            "document_id": "doc_sla",
            "vendor_id": "vendor_c",
            "filename": "sla.pdf",
            "pages": [{"page_number": 1, "text": "Availability 99.95% target; binding SLA schedule not attached."}],
            "full_text": "Availability 99.95% target; binding SLA schedule not attached.",
        },
        {
            "document_id": "doc_addendum",
            "vendor_id": "vendor_c",
            "filename": "addendum.pdf",
            "pages": [{"page_number": 1, "text": "Contractual availability is 99.0%. Implementation fee is not priced. ISO 27001 certificate was not supplied. RTO/RPO not specified."}],
            "full_text": "Contractual availability is 99.0%. Implementation fee is not priced. ISO 27001 certificate was not supplied. RTO/RPO not specified.",
        },
    ]

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        assert "structured analysis" in prompt.lower() or "Trusted structured analysis" in prompt
        return {
            "risks": [
                {
                    "title": "Conflicting SLA statements",
                    "description": "One document states a 99.95% target while the addendum states 99.0% contractual availability.",
                    "category": "contradiction",
                    "severity": "high",
                    "explanation": "The uploaded SLA sources disagree.",
                    "affected_field": "sla_uptime",
                    "affected_requirement": "Minimum 99.9% contractual uptime",
                    "evidence": [
                        {"document_id": "doc_sla", "page_number": 1, "excerpt": "Availability 99.95% target; binding SLA schedule not attached."},
                        {"document_id": "doc_addendum", "page_number": 1, "excerpt": "Contractual availability is 99.0%."},
                    ],
                    "confidence": 0.86,
                    "uncertainty": None,
                    "business_impact": "Service reliability cannot be ranked from a single figure.",
                    "mitigation": "Require one binding SLA schedule.",
                },
                {
                    "title": "Hidden implementation fee",
                    "description": "Implementation is not priced.",
                    "category": "hidden_cost",
                    "severity": "high",
                    "explanation": "The commercial schedule leaves implementation unpriced.",
                    "affected_field": "implementation_fee_usd",
                    "evidence": [{"document_id": "doc_addendum", "page_number": 1, "excerpt": "Implementation fee is not priced."}],
                    "confidence": 0.9,
                },
                {
                    "title": "Missing disaster recovery commitments",
                    "description": "RTO and RPO are not specified.",
                    "category": "missing_information",
                    "severity": "high",
                    "explanation": "Disaster recovery objectives are absent.",
                    "affected_field": "rto_hours",
                    "evidence": [{"document_id": "doc_addendum", "page_number": 1, "excerpt": "RTO/RPO not specified."}],
                    "confidence": 0.88,
                },
                {
                    "title": "Unsupported security claim",
                    "description": "ISO 27001 is claimed without a supplied certificate.",
                    "category": "unsupported_claim",
                    "severity": "medium",
                    "explanation": "The security claim is not documented.",
                    "affected_field": "iso27001",
                    "evidence": [{"document_id": "doc_addendum", "page_number": 1, "excerpt": "ISO 27001 certificate was not supplied."}],
                    "confidence": 0.8,
                },
                {
                    "title": "Conflicting SLA statements",
                    "description": "Duplicate conflict risk.",
                    "category": "contradiction",
                    "severity": "high",
                    "explanation": "Duplicate.",
                    "affected_field": "sla_uptime",
                    "evidence": [
                        {"document_id": "doc_sla", "page_number": 1, "excerpt": "Availability 99.95% target; binding SLA schedule not attached."}
                    ],
                    "confidence": 0.5,
                },
            ]
        }

    extraction = _extraction(vendor_id="vendor_c")
    risks, usage, _ = analyze_vendor_risks_llm(
        extraction,
        DEFAULT_REQUIREMENTS.evaluation,
        {"requirement_coverage": []},
        documents,
        llm_service=FakeLLM(handler),
    )
    titles = [item["title"] for item in risks]
    assert titles.count("Conflicting SLA statements") == 1
    assert "Hidden implementation fee" in titles
    assert "Missing disaster recovery commitments" in titles
    assert "Unsupported security claim" in titles
    assert all(item["risk_id"] for item in risks)
    assert all(item["analysis_method"] == "llm" for item in risks)
    assert usage and usage.total_tokens == 21


def test_high_severity_risk_without_evidence_is_downgraded():
    documents = _docs("Implementation timeline is 12 weeks.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "risks": [
                {
                    "title": "Catastrophic delivery failure",
                    "description": "The vendor will fail.",
                    "category": "implementation",
                    "severity": "critical",
                    "explanation": "No excerpt was provided.",
                    "evidence": [],
                    "confidence": 0.95,
                }
            ]
        }

    risks, _, _ = analyze_vendor_risks_llm(
        _extraction(),
        DEFAULT_REQUIREMENTS.evaluation,
        None,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert risks[0]["severity"] == "medium"
    assert risks[0]["uncertainty"]


def test_risk_analysis_falls_back_on_timeout():
    risks, usage, _ = analyze_vendor_risks_llm(
        _extraction(missing_information=["implementation_fee_usd"]),
        DEFAULT_REQUIREMENTS.evaluation,
        None,
        _docs("Vendor proposal"),
        llm_service=FailingLLM(ModelInvocationError("Azure OpenAI request timed out.", retryable=True)),
    )
    assert risks
    assert all(item["analysis_method"] == "deterministic_fallback" for item in risks)
    assert usage and usage.available is False


def test_evidence_verification_supported_contradicted_unrelated_and_missing():
    documents = _docs(
        "BluePeak Enterprise Technologies — Vendor Proposal\n"
        "SAML 2.0 SSO Included in base subscription.\n"
        "Availability 99.9% monthly; service credits apply.\n"
        "The cafeteria menu includes vegetarian options."
    )

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "SAML 2.0 SSO is included in the base subscription.",
                    "status": "supported",
                    "reasoning": "The excerpt states that SAML 2.0 SSO is included.",
                    "support_type": "direct",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "SAML 2.0 SSO Included in base subscription."}],
                },
                {
                    "claim": "The proposal commits to 99.0% uptime.",
                    "status": "contradicted",
                    "reasoning": "The excerpt states 99.9% rather than 99.0%.",
                    "support_type": "direct",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "Availability 99.9% monthly; service credits apply."}],
                },
                {
                    "claim": "The vendor provides a 15-minute P1 response.",
                    "status": "supported",
                    "reasoning": "The cafeteria sentence is unrelated.",
                    "support_type": "direct",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "The cafeteria menu includes vegetarian options."}],
                },
                {
                    "claim": "Lifetime unlimited warranty is included.",
                    "status": "not_found",
                    "reasoning": "No warranty excerpt was found.",
                    "support_type": "none",
                    "evidence": [],
                },
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [
            {"claim": "SAML 2.0 SSO is included in the base subscription."},
            {"claim": "The proposal commits to 99.0% uptime."},
            {"claim": "The vendor provides a 15-minute P1 response."},
            {"claim": "Lifetime unlimited warranty is included."},
        ],
        documents,
        llm_service=FakeLLM(handler),
    )
    by_claim = {item["claim"]: item for item in checks}
    assert by_claim["SAML 2.0 SSO is included in the base subscription."]["status"] == "supported"
    assert by_claim["The proposal commits to 99.0% uptime."]["status"] == "contradicted"
    assert by_claim["The vendor provides a 15-minute P1 response."]["status"] != "supported"
    assert by_claim["Lifetime unlimited warranty is included."]["status"] == "not_found"
    assert by_claim["Lifetime unlimited warranty is included."]["verified"] is False


def test_evidence_rejects_title_invalid_page_and_invalid_document():
    documents = _docs("BluePeak Enterprise Technologies — Vendor Proposal\nSAML 2.0 SSO Included in base subscription.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "BluePeak Enterprise Technologies",
                    "status": "supported",
                    "reasoning": "The title page contains the vendor name.",
                    "support_type": "direct",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "BluePeak Enterprise Technologies — Vendor Proposal",
                        }
                    ],
                }
            ]
        }

    title_checks, _, _ = verify_claims_with_llm(
        [{"claim": "BluePeak Enterprise Technologies"}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert title_checks[0]["status"] != "supported"
    assert title_checks[0]["verified"] is False

    invalid_page, _, _ = verify_claims_with_llm(
        [
            {
                "claim": "SAML 2.0 SSO is included in the base subscription.",
                "references": [{"document_id": "doc_a", "page_number": 9, "excerpt": "SAML 2.0 SSO Included in base subscription."}],
            }
        ],
        documents,
        llm_service=FakeLLM(
            lambda purpose, prompt: {
                "checks": [
                    {
                        "claim": "SAML 2.0 SSO is included in the base subscription.",
                        "status": "supported",
                        "reasoning": "Cited page is invalid.",
                        "support_type": "direct",
                        "evidence": [
                            {"document_id": "doc_a", "page_number": 9, "excerpt": "SAML 2.0 SSO Included in base subscription."}
                        ],
                    }
                ]
            }
        ),
    )
    assert invalid_page[0]["status"] == "inconclusive"

    invalid_doc, _, _ = verify_claims_with_llm(
        [
            {
                "claim": "SAML 2.0 SSO is included in the base subscription.",
                "references": [{"document_id": "doc_missing", "page_number": 1, "excerpt": "SAML 2.0 SSO Included in base subscription."}],
            }
        ],
        documents,
        llm_service=FakeLLM(
            lambda purpose, prompt: {
                "checks": [
                    {
                        "claim": "SAML 2.0 SSO is included in the base subscription.",
                        "status": "supported",
                        "reasoning": "Cited document is invalid.",
                        "support_type": "direct",
                        "evidence": [
                            {"document_id": "doc_missing", "page_number": 1, "excerpt": "SAML 2.0 SSO Included in base subscription."}
                        ],
                    }
                ]
            }
        ),
    )
    assert invalid_doc[0]["status"] == "inconclusive"


def test_evidence_marks_conflicting_sources():
    documents = [
        {
            "document_id": "doc_1",
            "vendor_id": "vendor_c",
            "filename": "one.pdf",
            "pages": [{"page_number": 1, "text": "Availability 99.95% target."}],
            "full_text": "Availability 99.95% target.",
        },
        {
            "document_id": "doc_2",
            "vendor_id": "vendor_c",
            "filename": "two.pdf",
            "pages": [{"page_number": 1, "text": "Contractual availability is 99.0%."}],
            "full_text": "Contractual availability is 99.0%.",
        },
    ]

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "The vendor commits to 99.9% uptime.",
                    "status": "supported",
                    "reasoning": "Sources disagree.",
                    "support_type": "direct",
                    "evidence": [
                        {"document_id": "doc_1", "page_number": 1, "excerpt": "Availability 99.95% target."},
                        {"document_id": "doc_2", "page_number": 1, "excerpt": "Contractual availability is 99.0%."},
                    ],
                }
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [{"claim": "The vendor commits to 99.9% uptime."}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert checks[0]["status"] == "conflicting"


def test_absence_of_evidence_is_not_treated_as_contradiction():
    documents = _docs("The proposal describes document ingestion and search.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "The vendor does not provide SAML SSO.",
                    "status": "contradicted",
                    "reasoning": "SAML was not mentioned.",
                    "support_type": "none",
                    "evidence": [],
                }
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [{"claim": "The vendor does not provide SAML SSO."}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert checks[0]["status"] == "inconclusive"
    assert "Absence of evidence" in (checks[0]["explanation"] or "")


def test_evidence_normalizes_contradiction_support_type_and_table_dashes():
    documents = _docs("SAML 2.0 SSO\nIncluded in base subscription.\nAvailability\n99.9% monthly; service credits apply.")

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "The proposal commits to 99.0% uptime.",
                    "status": "contradicted",
                    "reasoning": "The document states 99.9%, not 99.0%.",
                    "support_type": "contradiction",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "Availability — 99.9% monthly; service credits apply.",
                        }
                    ],
                }
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [{"claim": "The proposal commits to 99.0% uptime."}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert checks[0]["status"] == "contradicted"
    assert checks[0]["verification_method"] == "llm"

    insufficient, _, _ = verify_claims_with_llm(
        [{"claim": "Lifetime unlimited warranty is included."}],
        documents,
        llm_service=FakeLLM(
            lambda purpose, prompt: {
                "checks": [
                    {
                        "claim": "Lifetime unlimited warranty is included.",
                        "status": "insufficient_evidence",
                        "reasoning": "No warranty terms were found.",
                        "support_type": "none",
                        "evidence": [],
                    }
                ]
            }
        ),
    )
    assert insufficient[0]["status"] == "inconclusive"


def test_evidence_fallback_rejects_identity_and_unrelated_excerpts():
    documents = _docs(
        "BluePeak Enterprise Technologies — Vendor Proposal\n"
        "SAML 2.0 SSO Included in base subscription.\n"
        "Availability 99.9% monthly; service credits apply."
    )
    checks, usage, _ = verify_claims_with_llm(
        [
            {"claim": "BluePeak Enterprise Technologies"},
            {"claim": "Lifetime unlimited warranty is included."},
        ],
        documents,
        llm_service=FailingLLM(InvalidModelOutputError("bad json")),
    )
    by_claim = {item["claim"]: item for item in checks}
    assert by_claim["BluePeak Enterprise Technologies"]["status"] != "supported"
    assert by_claim["Lifetime unlimited warranty is included."]["status"] != "supported"
    assert all(item["verification_method"] == "deterministic_fallback" for item in checks)
    assert usage and usage.available is False


def test_evidence_falls_back_when_llm_fails():
    documents = _docs("SLA Uptime: 99.9%\nVendor Name: Helios Digital")
    checks, usage, _ = verify_claims_with_llm(
        [{"claim": "Helios Digital contractual uptime 99.9%", "field": "sla_uptime"}],
        documents,
        llm_service=FailingLLM(InvalidModelOutputError("bad json")),
    )
    assert checks[0]["verification_method"] == "deterministic_fallback"
    assert usage and usage.available is False


def test_report_generation_reuses_existing_llm_analysis(monkeypatch):
    record = EvaluationRecord(
        evaluation_id="eval_reuse",
        name="Reuse analysis",
        project_description="Report generation should reuse stored comparison and scores.",
        business_request="Evaluate the uploaded vendor.",
        requirements=DEFAULT_REQUIREMENTS,
        vendors=[VendorRef(vendor_id="vendor_a", display_name="BluePeak", document_ids=["doc_a"])],
        documents=[
            DocumentRecord(
                document_id="doc_a",
                vendor_id="vendor_a",
                original_filename="proposal.pdf",
                stored_filename="doc_a.pdf",
                content_type="application/pdf",
                extension=".pdf",
                size_bytes=12,
                extraction_status="extracted",
            )
        ],
        analysis={
            "extractions": {"vendor_a": _extraction()},
            "comparisons": {
                "vendor_a": {
                    "vendor_id": "vendor_a",
                    "requirement_coverage": [{"requirement": "SAML 2.0 SSO included", "status": "met", "semantic_status": "supported"}],
                    "technical_compliance": "partial",
                    "gaps": [],
                    "supporting_evidence": [],
                    "unverified_claims": [],
                    "comparison_method": "llm",
                }
            },
            "risks": [
                {
                    "vendor_id": "vendor_a",
                    "description": "Implementation assumptions remain open.",
                    "severity": "medium",
                    "evidence": [],
                    "business_impact": "Timeline risk",
                    "mitigation": "Clarify assumptions",
                    "category": "implementation",
                    "analysis_method": "llm",
                }
            ],
            "evidence": [
                {
                    "claim": "BluePeak SAML 2.0 SSO: Included in base subscription",
                    "verified": True,
                    "label": "verified",
                    "status": "supported",
                    "references": [],
                    "verification_method": "llm",
                }
            ],
        },
    )
    store.save(record)

    def _boom(*_args, **_kwargs):
        raise AssertionError("Report generation recomputed stored LLM analysis.")

    monkeypatch.setattr("app.services.analysis.compare_vendor", _boom)
    monkeypatch.setattr("app.services.analysis.analyze_vendor", _boom)
    monkeypatch.setattr("app.services.analysis.verify_record_evidence", _boom)
    report = generate_report_from_analysis(record)
    updated = store.get("eval_reuse")
    assert report["recommended_vendor_id"] == "vendor_a"
    assert updated is not None
    assert updated.analysis["comparisons"]["vendor_a"]["comparison_method"] == "llm"
    first_score = updated.analysis["scores"]["vendor_a"]["weighted_total"]
    report_again = generate_report_from_analysis(updated)
    assert report_again["ranking"][0]["overall_score"] == first_score


def test_deterministic_scoring_still_owns_numeric_results():
    extraction = _extraction()
    comparison = {
        "requirement_coverage": [
            {"requirement": "SAML 2.0 SSO included", "status": "supported"},
            {"requirement": "Search", "status": "partially_supported"},
        ]
    }
    score = score_vendor(extraction, DEFAULT_REQUIREMENTS.evaluation, comparison=comparison, risks=[], peer_tcos=[300400])
    assert isinstance(score.weighted_total, float)
    assert score.mandatory_compliant in {True, False}
    failures = evaluate_mandatory(extraction, DEFAULT_REQUIREMENTS.evaluation)
    assert isinstance(failures, list)
