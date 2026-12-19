from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.extraction.schemas import ExtractionFieldSpec, ExtractionSchema
from app.llm.context import llm_operation_context
from app.llm.errors import InvalidModelOutputError, ModelInvocationError
from app.llm.service import AzureLLMService, LLMStructuredResult, TokenUsage
from app.llm.usage import aggregate_llm_metrics, aggregate_llm_usage
from app.schemas import DEFAULT_REQUIREMENTS, DocumentRecord, EvaluationRecord, VendorRef
from app.services.analysis import (
    analyze_vendor,
    compare_vendor,
    extract_vendor,
    generate_report_from_analysis,
    reanalyze_evaluation,
    score_one_vendor,
)
from app.services.llm_evidence import verify_claims_with_llm
from app.services.llm_extraction import extract_documents_with_llm
from app.services.llm_risks import analyze_vendor_risks_llm
from app.store import store
from app.tools.runtime import execute_tool, reset_tool_state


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
    def complete_structured(self, **_kwargs):
        raise InvalidModelOutputError("bad json")


def _extraction(**overrides) -> dict[str, Any]:
    payload = {
        "vendor_id": "vendor_a",
        "vendor_name": {"value": "BluePeak Enterprise Technologies", "status": "extracted"},
        "technical_capabilities": {"value": "Document ingestion and SAML SSO", "status": "extracted"},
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
            "value": {
                "uptime_percent": 99.9,
                "uptime_contractual": True,
                "support_hours": "24x7",
                "priority_1_response": "30 minutes",
            },
        },
        "implementation_timeline": {"value": 12, "status": "extracted"},
        "support_model": {"value": "24x7", "status": "extracted"},
        "certifications": {"value": {"raw": "ISO 27001", "iso27001": "Yes"}, "status": "extracted"},
        "contractual_terms": {"value": "MSA with service credits", "status": "extracted"},
        "missing_information": [],
        "extraction_method": "deterministic",
    }
    payload.update(overrides)
    return payload


def _seed_evaluation(evaluation_id: str = "eval_phase25", vendors: list[str] | None = None) -> EvaluationRecord:
    vendors = vendors or ["vendor_a"]
    record = EvaluationRecord(
        evaluation_id=evaluation_id,
        name="Phase 2.5 reliability",
        project_description="Validate snapshot consistency and concurrent analysis.",
        business_request="Evaluate the uploaded vendor documents.",
        requirements=DEFAULT_REQUIREMENTS,
        vendors=[VendorRef(vendor_id=item, display_name=item, document_ids=[f"doc_{item}"]) for item in vendors],
        documents=[
            DocumentRecord(
                document_id=f"doc_{item}",
                vendor_id=item,
                original_filename=f"{item}.pdf",
                stored_filename=f"doc_{item}.pdf",
                content_type="application/pdf",
                extension=".pdf",
                size_bytes=12,
                extraction_status="extracted",
            )
            for item in vendors
        ],
        analysis={
            "extractions": {item: _extraction(vendor_id=item) for item in vendors},
            "comparisons": {
                item: {
                    "vendor_id": item,
                    "requirement_coverage": [{"requirement": "ISO 27001", "status": "met"}],
                    "technical_compliance": "partial",
                    "gaps": [],
                    "supporting_evidence": [],
                    "unverified_claims": [],
                    "comparison_method": "deterministic",
                }
                for item in vendors
            },
            "risks": [
                {
                    "vendor_id": item,
                    "description": "Implementation assumptions remain open.",
                    "severity": "medium",
                    "evidence": [],
                    "business_impact": "Timeline risk",
                    "mitigation": "Clarify assumptions",
                    "category": "implementation",
                    "risk_id": f"risk_{item}_stable",
                    "analysis_method": "deterministic",
                }
                for item in vendors
            ],
            "evidence": [
                {
                    "claim": "BluePeak contractual uptime 99.9%",
                    "verified": True,
                    "label": "verified",
                    "status": "supported",
                    "references": [],
                    "verification_method": "deterministic",
                }
            ],
        },
    )
    store.save(record)
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads" / evaluation_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    for item in vendors:
        extracted = {
            "status": "extracted",
            "pages": [{"page_number": 1, "text": f"{item} proposal SLA Uptime: 99.9%"}],
            "full_text": f"{item} proposal SLA Uptime: 99.9%",
        }
        (upload_dir / f"doc_{item}.pdf").write_bytes(b"%PDF-fake")
        (upload_dir / f"doc_{item}.pdf.extracted.json").write_text(json.dumps(extracted), encoding="utf-8")
    return record


def test_repeated_report_generation_keeps_scores_and_analysis():
    record = _seed_evaluation("eval_repeat")
    first = generate_report_from_analysis(record)
    stored = store.get("eval_repeat")
    assert stored is not None
    first_scores = stored.analysis["scores"]
    first_risks = stored.analysis["risks"]
    first_snapshot = stored.analysis["report_snapshot"]["snapshot_id"]
    second = generate_report_from_analysis(stored)
    again = store.get("eval_repeat")
    assert again is not None
    assert first["ranking"][0]["overall_score"] == second["ranking"][0]["overall_score"]
    assert again.analysis["scores"] == first_scores
    assert again.analysis["risks"] == first_risks
    assert again.analysis["report_snapshot"]["snapshot_id"] == first_snapshot
    assert again.analysis["extractions"]["vendor_a"]["sla_uptime"]["value"] == 99.9


def test_report_generation_does_not_replace_completed_extraction(monkeypatch):
    record = _seed_evaluation("eval_nosilent")
    record.analysis["extractions"]["vendor_a"]["technical_capabilities"] = {"value": None, "status": "missing"}
    store.save(record)

    def _boom(*_args, **_kwargs):
        raise AssertionError("Completed extraction was silently re-run.")

    monkeypatch.setattr("app.services.analysis.extract_vendor", _boom)
    report = generate_report_from_analysis(store.get("eval_nosilent"))
    updated = store.get("eval_nosilent")
    assert report["scores"]
    assert updated is not None
    assert updated.analysis["extractions"]["vendor_a"]["technical_capabilities"]["status"] == "missing"


def test_reanalysis_archives_previous_snapshot():
    record = _seed_evaluation("eval_reanalyze")
    generate_report_from_analysis(record)
    before = store.get("eval_reanalyze")
    assert before is not None
    previous_id = before.analysis["report_snapshot"]["snapshot_id"]
    reanalyze_evaluation("eval_reanalyze", method="deterministic")
    after = store.get("eval_reanalyze")
    assert after is not None
    history = after.analysis.get("snapshot_history") or []
    assert any(item.get("snapshot_id") == previous_id or (item.get("snapshot") or {}).get("snapshot_id") == previous_id for item in history)
    assert after.analysis["report_snapshot"]["snapshot_id"] != previous_id


def test_conflicting_evidence_across_documents():
    documents = [
        {
            "document_id": "doc_sla",
            "vendor_id": "vendor_c",
            "filename": "sla.pdf",
            "pages": [{"page_number": 1, "text": "Availability 99.95% target."}],
            "full_text": "Availability 99.95% target.",
        },
        {
            "document_id": "doc_addendum",
            "vendor_id": "vendor_c",
            "filename": "addendum.pdf",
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
                    "reasoning": "One excerpt mentions availability.",
                    "support_type": "direct",
                    "evidence": [{"document_id": "doc_sla", "page_number": 1, "excerpt": "Availability 99.95% target."}],
                }
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [{"claim": "The vendor commits to 99.9% uptime.", "field": "sla_uptime"}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert checks[0]["status"] == "conflicting"
    document_ids = {item["document_id"] for item in checks[0]["references"]}
    assert document_ids == {"doc_sla", "doc_addendum"}


def test_contradictions_across_different_pages():
    documents = [
        {
            "document_id": "doc_a",
            "vendor_id": "vendor_a",
            "filename": "proposal.pdf",
            "pages": [
                {"page_number": 1, "text": "BluePeak proposal\nSAML 2.0 SSO is included in the base subscription."},
                {"page_number": 2, "text": "BluePeak addendum\nSAML 2.0 SSO is an optional add-on and is not included."},
            ],
            "full_text": "BluePeak proposal\nSAML 2.0 SSO is included in the base subscription.\nBluePeak addendum\nSAML 2.0 SSO is an optional add-on and is not included.",
        }
    ]

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "checks": [
                {
                    "claim": "SAML 2.0 SSO is included in the base subscription.",
                    "status": "supported",
                    "reasoning": "Page 1 supports the claim.",
                    "support_type": "direct",
                    "evidence": [
                        {
                            "document_id": "doc_a",
                            "page_number": 1,
                            "excerpt": "SAML 2.0 SSO is included in the base subscription.",
                        }
                    ],
                }
            ]
        }

    checks, _, _ = verify_claims_with_llm(
        [{"claim": "SAML 2.0 SSO is included in the base subscription.", "field": "saml_sso"}],
        documents,
        llm_service=FakeLLM(handler),
    )
    assert checks[0]["status"] == "conflicting"
    pages = {item["page_number"] for item in checks[0]["references"]}
    assert pages == {1, 2}


def test_stable_risk_ids_across_repeated_analysis():
    documents = [
        {
            "document_id": "doc_a",
            "vendor_id": "vendor_a",
            "filename": "proposal.pdf",
            "pages": [{"page_number": 1, "text": "Implementation fee is not priced. RTO/RPO not specified."}],
            "full_text": "Implementation fee is not priced. RTO/RPO not specified.",
        }
    ]

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "risks": [
                {
                    "title": "Hidden implementation fee",
                    "description": "Implementation is not priced.",
                    "category": "cost",
                    "severity": "high",
                    "explanation": "The commercial schedule leaves implementation unpriced.",
                    "affected_field": "implementation_fee_usd",
                    "evidence": [{"document_id": "doc_a", "page_number": 1, "excerpt": "Implementation fee is not priced."}],
                    "confidence": 0.9,
                },
                {
                    "title": "Operational risk",
                    "description": "There may be issues.",
                    "category": "operational",
                    "severity": "medium",
                    "explanation": "Generic concern.",
                    "evidence": [],
                },
            ]
        }

    first, _, _ = analyze_vendor_risks_llm(
        _extraction(),
        DEFAULT_REQUIREMENTS.evaluation,
        None,
        documents,
        llm_service=FakeLLM(handler),
    )
    second, _, _ = analyze_vendor_risks_llm(
        _extraction(),
        DEFAULT_REQUIREMENTS.evaluation,
        None,
        documents,
        llm_service=FakeLLM(handler),
    )
    assert first[0]["risk_id"] == second[0]["risk_id"]
    assert first[0]["category"] == "hidden_cost"
    assert first[0]["risk_kind"] in {"confirmed", "potential", "missing_information"}
    assert all(item["title"] != "Operational risk" for item in first)


def test_risk_analysis_keeps_specific_categories_for_contracts_and_conflicts():
    documents = [
        {
            "document_id": "doc_contract",
            "vendor_id": "vendor_a",
            "filename": "msa.pdf",
            "pages": [{"page_number": 1, "text": "Liability cap is TBD and subject to a later schedule."}],
            "full_text": "Liability cap is TBD and subject to a later schedule.",
        }
    ]

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        return {
            "risks": [
                {
                    "title": "Deferred liability terms",
                    "description": "The liability cap is TBD and subject to a later schedule.",
                    "category": "legal",
                    "severity": "high",
                    "explanation": "Contractual obligations are not fixed.",
                    "affected_field": "contractual_terms",
                    "evidence": [
                        {
                            "document_id": "doc_contract",
                            "page_number": 1,
                            "excerpt": "Liability cap is TBD and subject to a later schedule.",
                        }
                    ],
                    "confidence": 0.84,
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
    assert risks[0]["category"] == "contractual"
    assert risks[0]["category"] != "operational"


def test_concurrent_vendor_extraction_preserves_both_results(monkeypatch):
    record = _seed_evaluation("eval_concurrent", vendors=["vendor_a", "vendor_b"])
    record.analysis = {}
    store.save(record)
    barrier = threading.Barrier(2)
    original = extract_vendor.__globals__["_extract_facts"]

    def _slow(vendor_id, documents, method=None):
        barrier.wait(timeout=5)
        time.sleep(0.05)
        return original(vendor_id, documents, method=method)

    monkeypatch.setattr("app.services.analysis._extract_facts", _slow)
    errors: list[str] = []

    def _run(vendor_id: str) -> None:
        try:
            extract_vendor(store.get("eval_concurrent"), vendor_id, method="deterministic")
        except Exception as exc:  # pragma: no cover - surfaced below
            errors.append(str(exc))

    threads = [threading.Thread(target=_run, args=(vendor_id,)) for vendor_id in ("vendor_a", "vendor_b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    updated = store.get("eval_concurrent")
    assert not errors
    assert updated is not None
    assert set(updated.analysis["extractions"]) == {"vendor_a", "vendor_b"}


def test_score_waits_for_inflight_extraction(monkeypatch):
    record = _seed_evaluation("eval_wait")
    record.analysis = {}
    store.save(record)
    started = threading.Event()
    release = threading.Event()
    original = extract_vendor.__globals__["_extract_facts"]

    def _blocked(vendor_id, documents, method=None):
        started.set()
        release.wait(timeout=5)
        return original(vendor_id, documents, method=method)

    monkeypatch.setattr("app.services.analysis._extract_facts", _blocked)
    extract_thread = threading.Thread(
        target=lambda: extract_vendor(store.get("eval_wait"), "vendor_a", method="deterministic")
    )
    extract_thread.start()
    assert started.wait(timeout=5)
    scored: dict[str, Any] = {}

    def _score() -> None:
        scored["payload"] = score_one_vendor(store.get("eval_wait"), "vendor_a")

    score_thread = threading.Thread(target=_score)
    score_thread.start()
    time.sleep(0.1)
    assert "payload" not in scored
    release.set()
    extract_thread.join(timeout=5)
    score_thread.join(timeout=5)
    assert scored["payload"]["vendor_id"] == "vendor_a"


def test_duplicate_concurrent_tool_calls_are_serialized_by_cache():
    record = _seed_evaluation("eval_tool_cache")
    reset_tool_state(record.evaluation_id)
    calls = {"count": 0}

    def _inner() -> dict[str, int]:
        calls["count"] += 1
        time.sleep(0.05)
        return {"ok": 1}

    results: list[Any] = []

    def _run() -> None:
        results.append(execute_tool(record.evaluation_id, "calculate_vendor_score", {"vendor_id": "vendor_a"}, _inner))

    threads = [threading.Thread(target=_run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls["count"] == 1
    assert results[0] == results[1]


def test_token_usage_aggregation_and_missing_cost(monkeypatch):
    record = _seed_evaluation("eval_tokens")

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self.status_code = 200
            self._payload = payload

        def json(self) -> dict:
            return self._payload

    def http_post(url, headers, json, timeout):
        return FakeResponse(
            {
                "output_text": '{"fields":[{"name":"pricing","status":"not_found","value":null}]}',
                "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8},
            }
        )

    from app.config import Settings
    from app.extraction.schemas import LLMExtractionPayload

    settings = Settings(
        mock_llm=False,
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_api_key="secret",
        azure_openai_deployment_name="tool-deploy",
        azure_openai_api_style="responses",
        llm_max_retries=0,
        data_dir=get_settings().data_dir,
    )
    service = AzureLLMService(settings=settings, http_post=http_post, sleep=lambda _: None)
    with llm_operation_context(record.evaluation_id, "extract_vendor_proposal"):
        service.complete_structured(
            system_prompt="Extract",
            user_prompt="Document",
            schema=LLMExtractionPayload,
            purpose="document_extraction",
        )
        service.complete_structured(
            system_prompt="Extract",
            user_prompt="Document",
            schema=LLMExtractionPayload,
            purpose="document_extraction",
        )
    updated = store.get(record.evaluation_id)
    assert updated is not None
    usage = updated.analysis["llm_usage"]
    assert usage["available"] is True
    assert usage["input_tokens"] == 10
    assert usage["output_tokens"] == 6
    assert usage["total_tokens"] == 16
    metrics = updated.analysis["llm_metrics"]
    assert metrics["operations"] == 2
    assert metrics["estimated_cost"]["available"] is False
    assert metrics["estimated_cost"]["estimated_cost_usd"] is None
    assert all(item.get("latency_ms") is not None for item in updated.analysis["llm_operations"])
    assert aggregate_llm_usage(updated.analysis["llm_operations"])["total_tokens"] == 16
    assert aggregate_llm_metrics(updated.analysis["llm_operations"])["primary_latency_contributor"] == "document_extraction"


def test_llm_failure_is_recorded_without_fabricating_tokens():
    record = _seed_evaluation("eval_llm_fail")

    class FakeResponse:
        status_code = 500

        def json(self) -> dict:
            return {"error": "boom"}

    from app.config import Settings
    from app.extraction.schemas import LLMExtractionPayload

    settings = Settings(
        mock_llm=False,
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_api_key="secret",
        azure_openai_deployment_name="tool-deploy",
        llm_max_retries=0,
        data_dir=get_settings().data_dir,
    )
    service = AzureLLMService(settings=settings, http_post=lambda *args, **kwargs: FakeResponse(), sleep=lambda _: None)
    with llm_operation_context(record.evaluation_id, "extract_vendor_proposal"):
        try:
            service.complete_structured(
                system_prompt="Extract",
                user_prompt="Document",
                schema=LLMExtractionPayload,
                purpose="document_extraction",
            )
            raise AssertionError("Expected model invocation failure")
        except ModelInvocationError:
            pass
    updated = store.get(record.evaluation_id)
    assert updated is not None
    operation = updated.analysis["llm_operations"][-1]
    assert operation["success"] is False
    assert operation["token_usage"]["available"] is False
    assert operation["estimated_cost"]["estimated_cost_usd"] is None


def test_non_vendor_document_extraction_uses_supplied_schema():
    documents = {
        "financial": (
            "Quarterly financial report. Revenue was 12.4 million USD. EBITDA margin was 18 percent.",
            ExtractionSchema(
                name="financial_report",
                fields=[
                    ExtractionFieldSpec(name="revenue", type="string", description="Reported revenue"),
                    ExtractionFieldSpec(name="ebitda_margin", type="string", description="EBITDA margin"),
                ],
            ),
            {
                "revenue": ("12.4 million USD", "Revenue was 12.4 million USD."),
                "ebitda_margin": ("18 percent", "EBITDA margin was 18 percent."),
            },
        ),
        "contract": (
            "Master services agreement between Northwind and Contoso. The initial term is 36 months. Liability is capped at fees paid.",
            ExtractionSchema(
                name="contract",
                fields=[
                    ExtractionFieldSpec(name="parties", type="string", description="Contracting parties"),
                    ExtractionFieldSpec(name="term", type="string", description="Contract term"),
                    ExtractionFieldSpec(name="liability_cap", type="string", description="Liability cap"),
                ],
            ),
            {
                "parties": ("Northwind and Contoso", "Master services agreement between Northwind and Contoso."),
                "term": ("36 months", "The initial term is 36 months."),
                "liability_cap": ("fees paid", "Liability is capped at fees paid."),
            },
        ),
        "spec": (
            "Technical specification. The API supports 250 requests per second. Data at rest uses AES-256 encryption.",
            ExtractionSchema(
                name="technical_specification",
                fields=[
                    ExtractionFieldSpec(name="throughput", type="string", description="Supported throughput"),
                    ExtractionFieldSpec(name="encryption", type="string", description="Encryption standard"),
                ],
            ),
            {
                "throughput": ("250 requests per second", "The API supports 250 requests per second."),
                "encryption": ("AES-256", "Data at rest uses AES-256 encryption."),
            },
        ),
    }
    for name, (text, schema, expected) in documents.items():
        document = {
            "document_id": f"doc_{name}",
            "vendor_id": name,
            "filename": f"{name}.pdf",
            "pages": [{"page_number": 1, "text": text}],
            "full_text": text,
        }

        def handler(prompt: str, _call: int, expected=expected, document=document) -> dict[str, Any]:
            return {
                "fields": [
                    {
                        "name": field_name,
                        "status": "found",
                        "value": value,
                        "evidence": [
                            {
                                "document_id": document["document_id"],
                                "page_number": 1,
                                "excerpt": excerpt,
                            }
                        ],
                    }
                    for field_name, (value, excerpt) in expected.items()
                ]
            }

        class SchemaLLM(FakeLLM):
            def complete_structured(self, *, system_prompt: str, user_prompt: str, schema, purpose: str):
                self.calls.append({"purpose": purpose, "user_prompt": user_prompt})
                payload = handler(user_prompt, len(self.calls))
                parsed = schema.model_validate(payload)
                meta = LLMStructuredResult(
                    data=parsed.model_dump(),
                    usage=TokenUsage(available=True, input_tokens=4, output_tokens=4, total_tokens=8),
                    deployment="tool-deploy",
                    api_style="responses",
                    attempts=1,
                    purpose=purpose,
                )
                return parsed, meta

        result = extract_documents_with_llm(
            name,
            [document],
            schema,
            llm_service=SchemaLLM(lambda *_args: {}),
            analysis_instructions=f"Extract the {name} fields only.",
        )
        for field_name, (value, _excerpt) in expected.items():
            assert result.fields[field_name].status == "found"
            assert result.fields[field_name].value == value
            assert result.fields[field_name].evidence[0].validated is True


def test_vendor_proposal_schema_extraction_still_works():
    document = {
        "document_id": "doc_proposal",
        "vendor_id": "vendor_a",
        "filename": "proposal.pdf",
        "pages": [{"page_number": 1, "text": "Annual license fee is 78000 USD. Contractual uptime is 99.9%."}],
        "full_text": "Annual license fee is 78000 USD. Contractual uptime is 99.9%.",
    }
    schema = ExtractionSchema(
        name="vendor_proposal",
        fields=[
            ExtractionFieldSpec(name="annual_license_usd", type="number", description="Annual license fee"),
            ExtractionFieldSpec(name="sla_uptime", type="number", description="Uptime percent"),
        ],
    )

    def handler(purpose: str, prompt: str) -> dict[str, Any]:
        assert "vendor_proposal" in prompt
        return {
            "fields": [
                {
                    "name": "annual_license_usd",
                    "status": "found",
                    "value": 78000,
                    "evidence": [{"document_id": "doc_proposal", "page_number": 1, "excerpt": "Annual license fee is 78000 USD."}],
                },
                {
                    "name": "sla_uptime",
                    "status": "found",
                    "value": 99.9,
                    "evidence": [{"document_id": "doc_proposal", "page_number": 1, "excerpt": "Contractual uptime is 99.9%."}],
                },
            ]
        }

    result = extract_documents_with_llm("vendor_a", [document], schema, llm_service=FakeLLM(handler))
    assert result.fields["annual_license_usd"].value == 78000
    assert result.fields["sla_uptime"].value == 99.9


def test_evidence_fallback_on_llm_failure_still_aggregates_conflicts():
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
    checks, usage, _ = verify_claims_with_llm(
        [{"claim": "The vendor commits to 99.9% uptime.", "field": "sla_uptime"}],
        documents,
        llm_service=FailingLLM(),
    )
    assert checks[0]["verification_method"] == "deterministic_fallback"
    assert checks[0]["status"] in {"conflicting", "contradicted", "inconclusive"}
    assert usage and usage.available is False
