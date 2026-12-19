from __future__ import annotations

import json
from typing import Any

from app.extraction.schemas import ExtractionFieldSpec, ExtractionSchema
from app.tasks.models import (
    ALLOWED_JSON_TYPES,
    FORBIDDEN_CONFIG_KEYS,
    TaskDefinition,
    ValidationRule,
)

MAX_SCHEMA_PROPERTIES = 40
MAX_CONFIG_BYTES = 20_000


class TaskValidationError(ValueError):
    pass


def _walk_forbidden(value: Any, path: str = "configuration") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).strip().lower()
            if lowered in FORBIDDEN_CONFIG_KEYS or lowered.startswith("__"):
                raise TaskValidationError(f"Forbidden configuration key '{path}.{key}'.")
            _walk_forbidden(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk_forbidden(item, f"{path}[{index}]")
    elif isinstance(value, str) and any(
        token in value.lower() for token in ("__import__", "os.system", "subprocess", "eval(")
    ):
        raise TaskValidationError(f"Configuration at {path} contains a disallowed executable pattern.")


def validate_json_schema(schema: dict[str, Any], *, label: str) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise TaskValidationError(f"{label} must be a JSON object.")
    if "fields" in schema and "properties" not in schema:
        return schema
    schema_type = schema.get("type", "object")
    if schema_type != "object":
        raise TaskValidationError(f"{label} must have type 'object'.")
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise TaskValidationError(f"{label} must define at least one property.")
    if len(properties) > MAX_SCHEMA_PROPERTIES:
        raise TaskValidationError(f"{label} exceeds {MAX_SCHEMA_PROPERTIES} properties.")
    required = schema.get("required") or []
    if not isinstance(required, list):
        raise TaskValidationError(f"{label}.required must be a list.")
    for name, spec in properties.items():
        if not isinstance(name, str) or not name:
            raise TaskValidationError(f"{label} property names must be non-empty strings.")
        if not isinstance(spec, dict):
            raise TaskValidationError(f"{label}.{name} must be an object.")
        field_type = spec.get("type", "string")
        if isinstance(field_type, list):
            field_type = next((item for item in field_type if item != "null"), "string")
        if field_type not in ALLOWED_JSON_TYPES:
            raise TaskValidationError(f"{label}.{name} has unsupported type '{field_type}'.")
        if "enum" in spec and not isinstance(spec["enum"], list):
            raise TaskValidationError(f"{label}.{name}.enum must be a list.")
        if "$ref" in spec or "oneOf" in spec or "anyOf" in spec:
            raise TaskValidationError(f"{label}.{name} uses an unsupported schema construct.")
    unknown_required = [item for item in required if item not in properties]
    if unknown_required:
        raise TaskValidationError(f"{label}.required contains unknown fields: {', '.join(unknown_required)}")
    return schema


def schema_to_extraction(schema: dict[str, Any], *, name: str) -> ExtractionSchema:
    if "fields" in schema and isinstance(schema.get("fields"), list):
        fields = [ExtractionFieldSpec.model_validate(item) for item in schema["fields"]]
        return ExtractionSchema(name=schema.get("name") or name, description=schema.get("description") or "", fields=fields)
    validate_json_schema(schema, label="extraction_schema")
    required = set(schema.get("required") or [])
    fields: list[ExtractionFieldSpec] = []
    for field_name, spec in (schema.get("properties") or {}).items():
        field_type = spec.get("type", "string")
        if isinstance(field_type, list):
            field_type = next((item for item in field_type if item != "null"), "string")
        mapped = {"integer": "number"}.get(field_type, field_type)
        if mapped not in {"string", "number", "boolean", "array", "object"}:
            mapped = "string"
        fields.append(
            ExtractionFieldSpec(
                name=field_name,
                type=mapped,  # type: ignore[arg-type]
                description=str(spec.get("description") or field_name.replace("_", " ")),
                required=field_name in required,
            )
        )
    return ExtractionSchema(name=name, description=str(schema.get("description") or ""), fields=fields)


def extraction_to_json_schema(schema: ExtractionSchema) -> dict[str, Any]:
    type_map = {"string": "string", "number": "number", "boolean": "boolean", "array": "array", "object": "object"}
    properties = {
        field.name: {"type": type_map.get(field.type, "string"), "description": field.description}
        for field in schema.fields
    }
    required = [field.name for field in schema.fields if field.required]
    payload: dict[str, Any] = {
        "type": "object",
        "name": schema.name,
        "description": schema.description,
        "properties": properties,
    }
    if required:
        payload["required"] = required
    return payload


def validate_configuration(configuration: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict(configuration or {})
    encoded = json.dumps(payload, default=str)
    if len(encoded) > MAX_CONFIG_BYTES:
        raise TaskValidationError("Task configuration is too large.")
    _walk_forbidden(payload)
    return payload


def validate_task_definition(definition: TaskDefinition) -> TaskDefinition:
    if "fields" not in definition.extraction_schema:
        validate_json_schema(definition.extraction_schema, label="extraction_schema")
    else:
        schema_to_extraction(definition.extraction_schema, name=definition.task_id)
    validate_json_schema(definition.output_schema, label="output_schema")
    validate_configuration(definition.configuration)
    if definition.domain != "vendor_evaluation":
        vendor_rules = [
            item.rule_id
            for item in definition.validation_rules
            if item.kind in {"vendor_mandatory_requirements", "vendor_deterministic_scoring"}
        ]
        if vendor_rules:
            raise TaskValidationError("Generic tasks cannot use vendor scoring or mandatory-requirement rules.")
    return definition


def validate_output_payload(
    payload: dict[str, Any] | None,
    schema: dict[str, Any],
    rules: list[ValidationRule],
    *,
    documents: list[dict[str, Any]] | None = None,
    analysis: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["Final output must be a JSON object."]
    properties = schema.get("properties") or {}
    required = list(schema.get("required") or [])
    for field in required:
        if field not in payload or payload.get(field) is None or payload.get(field) == "":
            errors.append(f"Required field '{field}' is missing.")
    for field, spec in properties.items():
        if field not in payload or payload[field] is None:
            continue
        expected = spec.get("type", "string")
        if isinstance(expected, list):
            expected = next((item for item in expected if item != "null"), "string")
        value = payload[field]
        if not _type_ok(value, expected):
            errors.append(f"Field '{field}' must be of type {expected}.")
        if "enum" in spec and value not in spec["enum"]:
            errors.append(f"Field '{field}' must be one of {spec['enum']}.")
    for rule in rules:
        if rule.kind == "required_fields":
            for field in rule.fields:
                if payload.get(field) in (None, ""):
                    errors.append(f"Validation rule {rule.rule_id}: '{field}' is required.")
        elif rule.kind == "enum":
            for field in rule.fields:
                if field in payload and payload[field] not in rule.values:
                    errors.append(f"Validation rule {rule.rule_id}: '{field}' has an invalid value.")
        elif rule.kind == "evidence_required":
            errors.extend(_evidence_errors(payload, documents or []))
        elif rule.kind == "no_unresolved_conflicts":
            conflicts = _collect_conflicts(analysis or {})
            if conflicts and not payload.get("conflicts"):
                errors.append("Unresolved conflicting information must be reported in the output.")
        elif rule.kind == "flag_missing":
            missing = _collect_missing(analysis or {})
            reported = payload.get("missing_information") or []
            for item in missing:
                if item not in reported and item not in json.dumps(reported):
                    errors.append(f"Missing information '{item}' was not reported.")
                    break
    return errors


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _evidence_errors(payload: dict[str, Any], documents: list[dict[str, Any]]) -> list[str]:
    allowed = {item.get("document_id") for item in documents}
    errors: list[str] = []
    refs = payload.get("evidence_references") or payload.get("evidence") or []
    if not isinstance(refs, list):
        return ["Evidence references must be a list."]
    for item in refs:
        if not isinstance(item, dict):
            continue
        document_id = item.get("document_id")
        nested = item.get("references") or item.get("evidence") or []
        if document_id and allowed and document_id not in allowed:
            errors.append(f"Evidence reference cites unknown document '{document_id}'.")
        for ref in nested if isinstance(nested, list) else []:
            if isinstance(ref, dict) and ref.get("document_id") and allowed and ref.get("document_id") not in allowed:
                errors.append(f"Evidence reference cites unknown document '{ref.get('document_id')}'.")
    return errors


def _collect_conflicts(analysis: dict[str, Any]) -> list[str]:
    conflicts: list[str] = []
    for extraction in (analysis.get("extractions") or {}).values():
        fields = extraction.get("fields") or extraction.get("schema_fields") or {}
        if isinstance(fields, dict):
            for name, field in fields.items():
                status = (field or {}).get("status") if isinstance(field, dict) else None
                if status in {"conflicting", "conflict"}:
                    conflicts.append(name)
    return conflicts


def _collect_missing(analysis: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for extraction in (analysis.get("extractions") or {}).values():
        missing.extend(extraction.get("missing_information") or [])
        fields = extraction.get("fields") or {}
        if isinstance(fields, dict):
            for name, field in fields.items():
                status = (field or {}).get("status") if isinstance(field, dict) else None
                if status in {"not_found", "missing"}:
                    missing.append(name)
    return missing
