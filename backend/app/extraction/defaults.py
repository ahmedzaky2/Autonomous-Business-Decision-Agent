from __future__ import annotations

from app.extraction.schemas import ExtractionFieldSpec, ExtractionSchema

VENDOR_EVALUATION_SCHEMA = ExtractionSchema(
    name="vendor_evaluation",
    description="Default extraction schema for the existing vendor-evaluation task type.",
    fields=[
        ExtractionFieldSpec(name="vendor_name", type="string", description="Legal or trading name of the offering party."),
        ExtractionFieldSpec(name="proposed_solution", type="string", description="Proposed solution or scope of work."),
        ExtractionFieldSpec(
            name="technical_capabilities",
            type="string",
            description="Technical capabilities, integrations, and platform features.",
        ),
        ExtractionFieldSpec(name="annual_license_usd", type="number", description="Annual license or subscription fee."),
        ExtractionFieldSpec(name="implementation_fee_usd", type="number", description="One-time implementation fee."),
        ExtractionFieldSpec(name="annual_support_usd", type="number", description="Annual support fee."),
        ExtractionFieldSpec(name="three_year_tco_usd", type="number", description="Stated three-year total cost of ownership."),
        ExtractionFieldSpec(name="sla_uptime", type="number", description="Availability or uptime commitment as a percentage."),
        ExtractionFieldSpec(name="support_hours", type="string", description="Support coverage hours."),
        ExtractionFieldSpec(name="p1_response_time", type="string", description="Priority-1 or critical incident response time."),
        ExtractionFieldSpec(
            name="implementation_timeline",
            type="number",
            description="Implementation duration in weeks.",
        ),
        ExtractionFieldSpec(name="support_model", type="string", description="Support model, coverage, and service desk commitments."),
        ExtractionFieldSpec(name="certifications", type="string", description="Security or quality certifications."),
        ExtractionFieldSpec(name="iso27001", type="string", description="ISO 27001 certification status if stated."),
        ExtractionFieldSpec(name="contractual_terms", type="string", description="Contractual, commercial, or liability terms."),
        ExtractionFieldSpec(name="saml_sso", type="string", description="SAML or SSO offering and whether it is included."),
        ExtractionFieldSpec(name="rto_hours", type="number", description="Recovery time objective in hours."),
        ExtractionFieldSpec(name="rpo_hours", type="number", description="Recovery point objective in hours."),
    ],
)


def default_extraction_schema() -> ExtractionSchema:
    return VENDOR_EVALUATION_SCHEMA.model_copy(deep=True)
