from __future__ import annotations

from copy import deepcopy

from app.extraction.defaults import default_extraction_schema
from app.schemas import DEFAULT_REQUIREMENTS
from app.tasks.models import GENERIC_TOOLS, TaskDefinition, ValidationRule
from app.tasks.validation import extraction_to_json_schema, validate_task_definition

VENDOR_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["executive_summary", "recommended_vendor_name", "ranking", "disclaimer"],
    "properties": {
        "executive_summary": {"type": "string"},
        "recommended_vendor_id": {"type": "string"},
        "recommended_vendor_name": {"type": "string"},
        "ranking": {"type": "array"},
        "disclaimer": {"type": "string"},
        "missing_information": {"type": "array"},
        "evidence_references": {"type": "array"},
    },
}

GENERIC_OUTPUT_PROPERTIES = {
    "executive_summary": {"type": "string"},
    "findings": {"type": "array"},
    "risks": {"type": "array"},
    "missing_information": {"type": "array"},
    "conflicts": {"type": "array"},
    "evidence_references": {"type": "array"},
    "confidence_limitations": {"type": "array"},
    "recommendation": {"type": "string"},
}


def _generic_output(required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "required": required or ["executive_summary", "findings", "missing_information"],
        "properties": GENERIC_OUTPUT_PROPERTIES,
    }


def _schema(name: str, fields: list[tuple[str, str, str, bool]]) -> dict:
    properties = {
        field: {"type": field_type, "description": description}
        for field, field_type, description, _required in fields
    }
    required = [field for field, _type, _description, required in fields if required]
    payload = {"type": "object", "name": name, "properties": properties}
    if required:
        payload["required"] = required
    return payload


TEMPLATES: dict[str, TaskDefinition] = {}


def _register(definition: TaskDefinition) -> None:
    TEMPLATES[definition.task_id] = validate_task_definition(definition)


_register(
    TaskDefinition(
        task_id="vendor_evaluation",
        name="Vendor Evaluation",
        description="Compare vendor proposals against mandatory requirements and weighted criteria.",
        objective=(
            "Evaluate uploaded vendor proposals, verify evidence, apply mandatory requirements, "
            "score vendors deterministically, and recommend a vendor for human review."
        ),
        instructions=(
            "Use uploaded proposals as the source of truth. Do not invent scores. "
            "A vendor that fails a mandatory requirement cannot be treated as fully compliant. "
            "The cheapest proposal is never selected on price alone."
        ),
        extraction_schema=extraction_to_json_schema(default_extraction_schema()),
        analysis_instructions=(
            "Extract vendor facts, compare capabilities, identify risks, verify evidence, "
            "then calculate scores only with the deterministic scoring tool."
        ),
        available_tools=[
            "get_business_requirements",
            "extract_vendor_proposal",
            "compare_vendor_capabilities",
            "analyze_vendor_risks",
            "calculate_vendor_score",
            "evaluate_mandatory_vendor_requirements",
            "rank_vendors",
            "verify_evidence",
            "generate_decision_report",
        ],
        output_schema=VENDOR_OUTPUT_SCHEMA,
        validation_rules=[
            ValidationRule(rule_id="vendor_required", kind="required_fields", fields=["executive_summary", "ranking"]),
            ValidationRule(rule_id="vendor_mandatory", kind="vendor_mandatory_requirements"),
            ValidationRule(rule_id="vendor_scoring", kind="vendor_deterministic_scoring"),
            ValidationRule(rule_id="vendor_evidence", kind="evidence_required"),
        ],
        configuration={"requirements": DEFAULT_REQUIREMENTS.model_dump()},
        template_id="vendor_evaluation",
        builtin=True,
        domain="vendor_evaluation",
    )
)

_register(
    TaskDefinition(
        task_id="financial_document_analysis",
        name="Financial Document Analysis",
        description="Extract financial figures, identify missing or conflicting amounts, and summarize risks.",
        objective="Analyze uploaded financial documents and produce an evidence-based financial summary.",
        instructions=(
            "Extract reported figures with source excerpts. Flag missing, ambiguous, or conflicting amounts. "
            "Do not invent financial values or treat marketing language as audited figures."
        ),
        extraction_schema=_schema(
            "financial_document_analysis",
            [
                ("reporting_period", "string", "Reporting period or fiscal quarter", True),
                ("currency", "string", "Reporting currency", False),
                ("revenue", "string", "Reported revenue", True),
                ("ebitda_margin", "string", "EBITDA or operating margin", False),
                ("net_income", "string", "Net income or profit", False),
                ("cash_position", "string", "Cash or liquidity position", False),
                ("guidance", "string", "Forward-looking guidance if stated", False),
                ("auditor_notes", "string", "Auditor opinion or notes", False),
            ],
        ),
        analysis_instructions=(
            "Search the documents for key figures, extract the schema fields, analyze financial risks, "
            "and verify material claims against source excerpts."
        ),
        available_tools=[
            "get_task_context",
            "search_documents",
            "extract_document_information",
            "analyze_risks",
            "verify_evidence",
            "generate_structured_report",
        ],
        output_schema=_generic_output(["executive_summary", "findings", "missing_information", "risks"]),
        validation_rules=[
            ValidationRule(rule_id="financial_required", kind="required_fields", fields=["executive_summary", "findings"]),
            ValidationRule(rule_id="financial_evidence", kind="evidence_required"),
            ValidationRule(rule_id="financial_missing", kind="flag_missing"),
            ValidationRule(rule_id="financial_conflicts", kind="no_unresolved_conflicts"),
        ],
        configuration={"compare_required": False},
        template_id="financial_document_analysis",
        builtin=True,
        domain="generic",
    )
)

_register(
    TaskDefinition(
        task_id="contract_review",
        name="Contract Review",
        description="Review contract terms, obligations, liability, and termination language against stated requirements.",
        objective="Identify key contract terms, gaps, and risks, citing source clauses.",
        instructions=(
            "Extract parties, term, liability, termination, and governing law. "
            "Distinguish binding clauses from recitals. Flag missing or conflicting terms."
        ),
        extraction_schema=_schema(
            "contract_review",
            [
                ("parties", "string", "Contracting parties", True),
                ("effective_date", "string", "Effective or start date", False),
                ("term", "string", "Contract term or duration", True),
                ("governing_law", "string", "Governing law or jurisdiction", False),
                ("liability_cap", "string", "Limitation of liability", True),
                ("termination", "string", "Termination rights and notice", False),
                ("confidentiality", "string", "Confidentiality obligations", False),
                ("payment_terms", "string", "Payment terms", False),
            ],
        ),
        analysis_instructions=(
            "Extract contract fields, compare them with any stated review requirements, "
            "analyze contractual risks, and verify cited clauses."
        ),
        available_tools=[
            "get_task_context",
            "extract_document_information",
            "compare_against_requirements",
            "analyze_risks",
            "verify_evidence",
            "generate_structured_report",
        ],
        output_schema=_generic_output(["executive_summary", "findings", "risks", "missing_information"]),
        validation_rules=[
            ValidationRule(rule_id="contract_required", kind="required_fields", fields=["executive_summary", "findings"]),
            ValidationRule(rule_id="contract_evidence", kind="evidence_required"),
            ValidationRule(rule_id="contract_missing", kind="flag_missing"),
            ValidationRule(rule_id="contract_conflicts", kind="no_unresolved_conflicts"),
        ],
        configuration={
            "requirements": [
                {"id": "liability", "statement": "Liability cap must be stated"},
                {"id": "term", "statement": "Contract term must be stated"},
            ]
        },
        template_id="contract_review",
        builtin=True,
        domain="generic",
    )
)

_register(
    TaskDefinition(
        task_id="technical_document_analysis",
        name="Technical Document Analysis",
        description="Extract technical capabilities, constraints, and security characteristics from specifications.",
        objective="Analyze technical documents and report supported capabilities, gaps, and risks.",
        instructions="Extract only stated technical facts. Flag missing performance, security, or integration details.",
        extraction_schema=_schema(
            "technical_document_analysis",
            [
                ("system_name", "string", "System or product name", False),
                ("capabilities", "string", "Stated technical capabilities", True),
                ("throughput", "string", "Throughput or capacity", False),
                ("encryption", "string", "Encryption or security controls", False),
                ("integrations", "string", "Integrations or interfaces", False),
                ("constraints", "string", "Technical constraints or limitations", False),
            ],
        ),
        analysis_instructions="Extract technical fields, compare against stated requirements if present, verify evidence, and report gaps.",
        available_tools=[
            "get_task_context",
            "extract_document_information",
            "compare_against_requirements",
            "verify_evidence",
            "generate_structured_report",
        ],
        output_schema=_generic_output(["executive_summary", "findings", "missing_information"]),
        validation_rules=[
            ValidationRule(rule_id="tech_required", kind="required_fields", fields=["executive_summary", "findings"]),
            ValidationRule(rule_id="tech_evidence", kind="evidence_required"),
            ValidationRule(rule_id="tech_missing", kind="flag_missing"),
        ],
        configuration={},
        template_id="technical_document_analysis",
        builtin=True,
        domain="generic",
    )
)

_register(
    TaskDefinition(
        task_id="general_document_analysis",
        name="General Document Analysis",
        description="Extract requested facts from business documents and summarize evidence, gaps, and limitations.",
        objective="Produce a structured, evidence-cited summary of the uploaded documents.",
        instructions="Extract the configured fields, search for supporting excerpts, and report missing information.",
        extraction_schema=_schema(
            "general_document_analysis",
            [
                ("title", "string", "Document title or subject", False),
                ("summary", "string", "Short summary of the document", True),
                ("key_facts", "string", "Important stated facts", True),
                ("dates", "string", "Relevant dates", False),
                ("parties", "string", "Named parties or organizations", False),
            ],
        ),
        analysis_instructions="Search and extract the requested fields, verify key claims, and assemble a structured summary.",
        available_tools=sorted(GENERIC_TOOLS),
        output_schema=_generic_output(),
        validation_rules=[
            ValidationRule(rule_id="general_required", kind="required_fields", fields=["executive_summary", "findings"]),
            ValidationRule(rule_id="general_evidence", kind="evidence_required"),
            ValidationRule(rule_id="general_missing", kind="flag_missing"),
        ],
        configuration={},
        template_id="general_document_analysis",
        builtin=True,
        domain="generic",
    )
)


def list_templates() -> list[TaskDefinition]:
    return [item.model_copy(deep=True) for item in TEMPLATES.values()]


def get_template(template_id: str) -> TaskDefinition | None:
    item = TEMPLATES.get(template_id)
    return item.model_copy(deep=True) if item else None


def clone_template(template_id: str) -> TaskDefinition:
    item = get_template(template_id)
    if item is None:
        raise KeyError(template_id)
    return deepcopy(item)
