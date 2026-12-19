from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas import ExecutionEvent, utc_now

ALLOWED_TOOLS = {
    "get_task_context",
    "extract_document_information",
    "search_documents",
    "compare_against_requirements",
    "analyze_risks",
    "verify_evidence",
    "generate_structured_report",
    "get_business_requirements",
    "extract_vendor_proposal",
    "compare_vendor_capabilities",
    "analyze_vendor_risks",
    "calculate_vendor_score",
    "evaluate_mandatory_vendor_requirements",
    "rank_vendors",
    "generate_decision_report",
}

VENDOR_ONLY_TOOLS = {
    "get_business_requirements",
    "extract_vendor_proposal",
    "compare_vendor_capabilities",
    "analyze_vendor_risks",
    "calculate_vendor_score",
    "evaluate_mandatory_vendor_requirements",
    "rank_vendors",
    "generate_decision_report",
}

GENERIC_TOOLS = {
    "get_task_context",
    "extract_document_information",
    "search_documents",
    "compare_against_requirements",
    "analyze_risks",
    "verify_evidence",
    "generate_structured_report",
}

ALLOWED_INPUT_TYPES = {".pdf", ".docx", ".xlsx"}
FORBIDDEN_CONFIG_KEYS = {
    "python",
    "code",
    "exec",
    "eval",
    "shell",
    "command",
    "subprocess",
    "import",
    "tool_source",
    "custom_tool",
}
ALLOWED_JSON_TYPES = {"string", "number", "integer", "boolean", "array", "object"}
ALLOWED_RULE_KINDS = {
    "required_fields",
    "enum",
    "evidence_required",
    "no_unresolved_conflicts",
    "flag_missing",
    "vendor_mandatory_requirements",
    "vendor_deterministic_scoring",
}


class ValidationRule(BaseModel):
    rule_id: str
    kind: Literal[
        "required_fields",
        "enum",
        "evidence_required",
        "no_unresolved_conflicts",
        "flag_missing",
        "vendor_mandatory_requirements",
        "vendor_deterministic_scoring",
    ]
    fields: list[str] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)
    description: str = ""


class TaskDefinition(BaseModel):
    task_id: str = Field(min_length=3, max_length=80)
    name: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    objective: str = Field(min_length=10, max_length=4000)
    instructions: str = Field(min_length=10, max_length=8000)
    input_types: list[str] = Field(default_factory=lambda: [".pdf", ".docx", ".xlsx"])
    extraction_schema: dict[str, Any]
    analysis_instructions: str = Field(min_length=10, max_length=8000)
    available_tools: list[str]
    output_schema: dict[str, Any]
    validation_rules: list[ValidationRule] = Field(default_factory=list)
    configuration: dict[str, Any] = Field(default_factory=dict)
    version: str = "1.0.0"
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)
    template_id: str | None = None
    builtin: bool = False
    domain: Literal["vendor_evaluation", "generic"] = "generic"

    @field_validator("task_id")
    @classmethod
    def _task_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.replace("_", "").replace("-", "").isalnum():
            raise ValueError("task_id may contain only letters, numbers, hyphens, and underscores.")
        return cleaned

    @field_validator("input_types")
    @classmethod
    def _input_types(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("At least one input type is required.")
        normalized = []
        for item in value:
            ext = item.lower() if item.startswith(".") else f".{item.lower()}"
            if ext not in ALLOWED_INPUT_TYPES:
                raise ValueError(f"Unsupported input type '{item}'.")
            normalized.append(ext)
        return normalized

    @field_validator("available_tools")
    @classmethod
    def _tools(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("At least one available tool is required.")
        unknown = [item for item in value if item not in ALLOWED_TOOLS]
        if unknown:
            raise ValueError("Unknown or unrestricted tools are not allowed: " + ", ".join(unknown))
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _domain_tools(self) -> "TaskDefinition":
        if self.domain != "vendor_evaluation":
            blocked = [item for item in self.available_tools if item in VENDOR_ONLY_TOOLS]
            if blocked:
                raise ValueError(
                    "Generic tasks cannot use vendor-specific tools: " + ", ".join(blocked)
                )
        return self


class TaskDefinitionCreate(BaseModel):
    template_id: str | None = None
    name: str | None = None
    description: str | None = None
    objective: str | None = None
    instructions: str | None = None
    analysis_instructions: str | None = None
    extraction_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    validation_rules: list[ValidationRule] | None = None
    configuration: dict[str, Any] | None = None
    available_tools: list[str] | None = None
    input_types: list[str] | None = None


class TaskDocumentRecord(BaseModel):
    document_id: str
    entity_id: str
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


class TaskExecutionCreate(BaseModel):
    task_definition_id: str
    name: str | None = None
    instructions: str | None = None
    configuration: dict[str, Any] | None = None


class TaskRunRequest(BaseModel):
    engine: Literal["crewai", "workflow", "mock"] = "crewai"


class TaskExecutionRecord(BaseModel):
    execution_id: str
    task_definition_id: str
    task_definition_version: str
    template_id: str | None = None
    name: str
    instructions: str
    configuration: dict[str, Any] = Field(default_factory=dict)
    document_ids: list[str] = Field(default_factory=list)
    documents: list[TaskDocumentRecord] = Field(default_factory=list)
    status: Literal["draft", "queued", "running", "completed", "failed"] = "draft"
    engine: Literal["crewai", "workflow", "mock"] | None = None
    analysis: dict[str, Any] = Field(default_factory=dict)
    events: list[ExecutionEvent] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] | None = None
    raw_output: Any = None
    output_validated: bool = False
    validation_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    linked_evaluation_id: str | None = None
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    scenario_flags: dict[str, Any] = Field(default_factory=dict)
