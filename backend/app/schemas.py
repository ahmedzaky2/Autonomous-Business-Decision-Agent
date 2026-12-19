from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class Criterion(BaseModel):
    id: str
    name: str
    description: str = ""
    weight: float = Field(ge=0)
    category: Literal["technical", "financial", "sla", "risk", "support", "other"] = "other"


class MandatoryRequirement(BaseModel):
    id: str
    name: str
    description: str = ""
    rule: Literal[
        "min_sla_uptime",
        "iso27001",
        "max_implementation_weeks",
        "pricing_complete",
        "support_24x7",
        "custom",
    ] = "custom"
    threshold: float | None = None


class EvaluationCriteria(BaseModel):
    criteria: list[Criterion]
    mandatory_requirements: list[MandatoryRequirement] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    weights_normalized: bool = False

    @model_validator(mode="after")
    def _ensure_criteria(self) -> "EvaluationCriteria":
        if not self.criteria:
            raise ValueError("At least one evaluation criterion is required.")
        return self


class BusinessRequirements(BaseModel):
    summary: str
    business_goals: list[str] = Field(default_factory=list)
    evaluation: EvaluationCriteria


class VendorRef(BaseModel):
    vendor_id: str
    display_name: str
    document_ids: list[str] = Field(default_factory=list)


class DocumentRecord(BaseModel):
    document_id: str
    vendor_id: str
    original_filename: str
    stored_filename: str
    content_type: str
    extension: str
    size_bytes: int
    upload_status: Literal["uploaded", "failed"] = "uploaded"
    extraction_status: Literal[
        "pending", "extracted", "insufficient_text", "unsupported", "failed"
    ] = "pending"
    page_count: int | None = None
    extracted_char_count: int = 0
    error: str | None = None
    created_at: str = Field(default_factory=utc_now)


class EvidenceRef(BaseModel):
    document_id: str
    filename: str
    page_number: int | None = None
    excerpt: str
    field: str | None = None


class ExtractedFact(BaseModel):
    value: Any = None
    status: Literal[
        "extracted",
        "found_unverified",
        "missing",
        "assumed",
        "conflict",
        "not_applicable",
    ] = "missing"
    evidence: list[EvidenceRef] = Field(default_factory=list)
    notes: str | None = None


class VendorExtraction(BaseModel):
    vendor_id: str
    vendor_name: ExtractedFact
    technical_capabilities: ExtractedFact
    proposed_solution: ExtractedFact
    pricing: ExtractedFact
    sla_commitments: ExtractedFact
    implementation_timeline: ExtractedFact
    support_model: ExtractedFact
    certifications: ExtractedFact
    contractual_terms: ExtractedFact
    missing_information: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    source_documents: list[str] = Field(default_factory=list)
    injection_signals: list[str] = Field(default_factory=list)


class CapabilityComparison(BaseModel):
    vendor_id: str
    requirement_coverage: list[dict[str, Any]]
    technical_compliance: Literal["compliant", "partial", "non_compliant", "unknown"]
    gaps: list[str]
    supporting_evidence: list[EvidenceRef]
    unverified_claims: list[str]
    comparison_method: Literal["llm", "deterministic", "deterministic_fallback"] = "deterministic"
    fallback_reason: str | None = None


class CriterionScore(BaseModel):
    criterion_id: str
    criterion_name: str
    category: str
    raw_score: float
    weight: float
    weighted_score: float
    rationale: str
    missing_data: bool = False


class VendorScore(BaseModel):
    vendor_id: str
    vendor_name: str
    criterion_scores: list[CriterionScore]
    technical_score: float
    financial_score: float
    sla_score: float
    weighted_total: float
    mandatory_failures: list[str]
    mandatory_compliant: bool
    missing_data_penalty: float
    uncertainty: list[str]
    rank_eligible: bool


class RiskItem(BaseModel):
    vendor_id: str
    description: str
    severity: Literal["low", "medium", "high", "critical"]
    evidence: list[EvidenceRef]
    business_impact: str
    mitigation: str
    category: str
    risk_id: str | None = None
    title: str | None = None
    explanation: str | None = None
    affected_field: str | None = None
    affected_requirement: str | None = None
    confidence: float | None = None
    uncertainty: str | None = None
    analysis_method: Literal["llm", "deterministic", "deterministic_fallback"] | None = None
    risk_kind: Literal["confirmed", "potential", "missing_information"] | None = None


class EvidenceCheck(BaseModel):
    claim: str
    verified: bool
    label: Literal["verified", "unverified"]
    status: Literal["supported", "contradicted", "not_found", "conflicting", "inconclusive"] = "inconclusive"
    references: list[EvidenceRef] = Field(default_factory=list)
    notes: str | None = None
    explanation: str | None = None


class DecisionReport(BaseModel):
    evaluation_id: str
    generated_at: str = Field(default_factory=utc_now)
    disclaimer: str = (
        "This report is decision support only. It is not procurement approval, "
        "contract award, or authorization to purchase."
    )
    executive_summary: str
    recommended_vendor_id: str | None
    recommended_vendor_name: str | None
    alternative_vendor_id: str | None
    alternative_vendor_name: str | None
    ranking: list[dict[str, Any]]
    technical_comparison: list[dict[str, Any]]
    financial_comparison: list[dict[str, Any]]
    sla_comparison: list[dict[str, Any]]
    risk_assessment: list[RiskItem]
    mandatory_compliance: list[dict[str, Any]]
    evidence_references: list[EvidenceCheck]
    recommendation_rationale: list[str]
    why_alternatives_not_selected: list[str]
    trade_offs: list[str]
    missing_information: list[str]
    confidence_limitations: list[str]
    conditions_before_approval: list[str]
    scores: list[VendorScore]


class ExecutionEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: new_id("evt"))
    evaluation_id: str
    timestamp: str = Field(default_factory=utc_now)
    event_type: Literal[
        "run_started",
        "status",
        "agent_decision",
        "tool_started",
        "tool_finished",
        "tool_failed",
        "retry",
        "run_completed",
        "run_failed",
        "heartbeat",
    ]
    status: str | None = None
    message: str
    tool_name: str | None = None
    tool_input_summary: dict[str, Any] | None = None
    tool_output_summary: str | None = None
    duration_ms: int | None = None
    retry_attempt: int | None = None
    source: Literal["system", "agent", "tool", "workflow"] = "system"
    details: dict[str, Any] = Field(default_factory=dict)


class EvaluationCreate(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    project_description: str = Field(min_length=10)
    business_request: str = (
        "Evaluate all uploaded vendor proposals, compare their technical capabilities, "
        "pricing, SLA commitments, identify risks, and recommend the best vendor with supporting evidence."
    )
    requirements: BusinessRequirements
    vendors: list[VendorRef] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return value.strip()


class EvaluationUpdateRequirements(BaseModel):
    requirements: BusinessRequirements
    business_request: str | None = None


class EvaluationRecord(BaseModel):
    evaluation_id: str
    name: str
    project_description: str
    business_request: str
    requirements: BusinessRequirements
    vendors: list[VendorRef] = Field(default_factory=list)
    documents: list[DocumentRecord] = Field(default_factory=list)
    status: Literal["draft", "queued", "running", "completed", "failed"] = "draft"
    engine: Literal["crewai", "workflow", "mock"] | None = None
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    report: DecisionReport | None = None
    events: list[ExecutionEvent] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    analysis: dict[str, Any] = Field(default_factory=dict)
    scenario_flags: dict[str, Any] = Field(default_factory=dict)


class RunRequest(BaseModel):
    engine: Literal["crewai", "workflow", "mock"] = "crewai"
    business_request: str | None = None


DEFAULT_REQUIREMENTS = BusinessRequirements(
    summary=(
        "Select a vendor for a 3-year customer operations platform covering CRM, "
        "case management, analytics, and integration with existing ERP systems."
    ),
    business_goals=[
        "Meet mandatory security and SLA requirements",
        "Deliver required technical capabilities",
        "Keep total 3-year cost within a responsible commercial range",
        "Reduce operational and contractual risk",
    ],
    evaluation=EvaluationCriteria(
        criteria=[
            Criterion(
                id="technical",
                name="Technical capabilities",
                description="Coverage of required platform capabilities and integrations.",
                weight=0.40,
                category="technical",
            ),
            Criterion(
                id="financial",
                name="Financial proposal",
                description="Completeness, transparency, and 3-year total cost of ownership.",
                weight=0.25,
                category="financial",
            ),
            Criterion(
                id="sla",
                name="SLA commitments",
                description="Uptime, support hours, response times, and remedies.",
                weight=0.20,
                category="sla",
            ),
            Criterion(
                id="risk",
                name="Implementation and business risk",
                description="Timeline, contractual clarity, support completeness, and dependency risk.",
                weight=0.15,
                category="risk",
            ),
        ],
        mandatory_requirements=[
            MandatoryRequirement(
                id="iso27001",
                name="ISO 27001 certification",
                description="Vendor must hold ISO 27001.",
                rule="iso27001",
            ),
            MandatoryRequirement(
                id="sla_uptime",
                name="Minimum 99.5% uptime SLA",
                description="Production uptime commitment must be at least 99.5%.",
                rule="min_sla_uptime",
                threshold=99.5,
            ),
            MandatoryRequirement(
                id="pricing_complete",
                name="Complete financial proposal",
                description="License, implementation, and support pricing must be present.",
                rule="pricing_complete",
            ),
        ],
        constraints=[
            "Do not recommend a vendor solely because it is the cheapest.",
            "A vendor that fails a mandatory requirement cannot be treated as fully compliant.",
            "Recommendations are decision support and require human procurement review.",
        ],
        weights_normalized=True,
    ),
)
