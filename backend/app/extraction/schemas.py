from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.llm.service import TokenUsage


FieldStatus = Literal["found", "not_found", "ambiguous", "conflicting", "not_applicable"]
FieldType = Literal["string", "number", "boolean", "array", "object"]


class ExtractionFieldSpec(BaseModel):
    name: str
    type: FieldType = "string"
    description: str = ""
    required: bool = False


class ExtractionSchema(BaseModel):
    name: str = "generic"
    description: str = ""
    fields: list[ExtractionFieldSpec]

    @field_validator("fields")
    @classmethod
    def _require_fields(cls, value: list[ExtractionFieldSpec]) -> list[ExtractionFieldSpec]:
        if not value:
            raise ValueError("Extraction schema must include at least one field.")
        names = [item.name for item in value]
        if len(names) != len(set(names)):
            raise ValueError("Extraction schema field names must be unique.")
        return value

    def field_map(self) -> dict[str, ExtractionFieldSpec]:
        return {item.name: item for item in self.fields}


class EvidenceSpan(BaseModel):
    document_id: str
    filename: str | None = None
    page_number: int | None = None
    excerpt: str
    field: str | None = None
    validated: bool = False


class ExtractedField(BaseModel):
    name: str
    status: FieldStatus = "not_found"
    value: Any = None
    explicit: bool = True
    inferred: bool = False
    confidence: float | None = None
    notes: str | None = None
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    conflicting_values: list[Any] = Field(default_factory=list)

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: object) -> object:
        mapping = {
            "extracted": "found",
            "missing": "not_found",
            "conflict": "conflicting",
            "found_unverified": "ambiguous",
            "assumed": "ambiguous",
        }
        if isinstance(value, str):
            return mapping.get(value.strip().lower(), value.strip().lower())
        return value


class LLMExtractionPayload(BaseModel):
    fields: list[ExtractedField]

    @model_validator(mode="before")
    @classmethod
    def _coerce_fields(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        fields = data.get("fields")
        if isinstance(fields, dict):
            coerced = []
            for name, value in fields.items():
                if isinstance(value, dict):
                    coerced.append({"name": name, **value})
                else:
                    coerced.append({"name": name, "status": "found", "value": value})
            return {**data, "fields": coerced}
        return data


class ExtractionResult(BaseModel):
    schema_name: str
    entity_id: str
    fields: dict[str, ExtractedField]
    source_documents: list[str] = Field(default_factory=list)
    extraction_method: Literal["llm", "deterministic", "deterministic_fallback"] = "llm"
    fallback_reason: str | None = None
    chunk_count: int = 0
    llm_request_count: int = 0
    token_usage: TokenUsage = Field(
        default_factory=lambda: TokenUsage(available=False, note="No LLM call was made.")
    )
    injection_signals: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
