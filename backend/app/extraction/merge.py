from __future__ import annotations

from typing import Any

from app.extraction.schemas import ExtractedField, ExtractionSchema


STATUS_RANK = {
    "found": 4,
    "conflicting": 3,
    "ambiguous": 2,
    "not_applicable": 1,
    "not_found": 0,
}


def empty_fields(schema: ExtractionSchema) -> dict[str, ExtractedField]:
    return {
        spec.name: ExtractedField(name=spec.name, status="not_found", notes="Field was not extracted from this chunk.")
        for spec in schema.fields
    }


def merge_field_results(current: ExtractedField | None, incoming: ExtractedField) -> ExtractedField:
    if current is None:
        return incoming
    if current.status == "not_found":
        return incoming
    if incoming.status == "not_found":
        return current
    if current.status == "not_applicable" and incoming.status == "not_applicable":
        return _merge_evidence(current, incoming)
    if current.status == "not_applicable" and incoming.status != "not_applicable":
        return incoming
    if incoming.status == "not_applicable" and current.status != "not_applicable":
        return current

    if _same_value(current.value, incoming.value) and current.status != "conflicting" and incoming.status != "conflicting":
        merged = _merge_evidence(current, incoming)
        if "ambiguous" in {current.status, incoming.status}:
            merged.status = "ambiguous"
        else:
            merged.status = _stronger_status(current.status, incoming.status)
        merged.explicit = current.explicit and incoming.explicit
        merged.inferred = current.inferred or incoming.inferred
        return merged

    values = _unique_values(
        [
            *(current.conflicting_values or []),
            current.value,
            *(incoming.conflicting_values or []),
            incoming.value,
        ]
    )
    evidence = list(current.evidence)
    for item in incoming.evidence:
        if item not in evidence:
            evidence.append(item)
    if len(values) <= 1:
        status = "ambiguous" if "ambiguous" in {current.status, incoming.status} else _stronger_status(current.status, incoming.status)
        if status == "conflicting":
            status = "ambiguous" if values else "not_found"
        return ExtractedField(
            name=current.name,
            status=status,  # type: ignore[arg-type]
            value=values[0] if values else None,
            explicit=current.explicit or incoming.explicit,
            inferred=current.inferred and incoming.inferred,
            confidence=_min_confidence(current.confidence, incoming.confidence),
            notes=current.notes or incoming.notes,
            evidence=evidence,
        )
    return ExtractedField(
        name=current.name,
        status="conflicting",
        value=values,
        explicit=current.explicit and incoming.explicit,
        inferred=current.inferred or incoming.inferred,
        confidence=_min_confidence(current.confidence, incoming.confidence),
        notes="Conflicting values were found across document chunks or files.",
        evidence=evidence,
        conflicting_values=values,
    )


def merge_extraction_maps(
    schema: ExtractionSchema,
    maps: list[dict[str, ExtractedField]],
) -> dict[str, ExtractedField]:
    merged = empty_fields(schema)
    for item in maps:
        for spec in schema.fields:
            incoming = item.get(spec.name)
            if incoming is None:
                continue
            merged[spec.name] = merge_field_results(merged.get(spec.name), incoming)
    return merged


def _merge_evidence(left: ExtractedField, right: ExtractedField) -> ExtractedField:
    evidence = list(left.evidence)
    seen = {(item.document_id, item.page_number, item.excerpt) for item in evidence}
    for item in right.evidence:
        key = (item.document_id, item.page_number, item.excerpt)
        if key not in seen:
            evidence.append(item)
            seen.add(key)
    notes = left.notes or right.notes
    return left.model_copy(update={"evidence": evidence, "notes": notes})


def _stronger_status(left: str, right: str) -> str:
    return left if STATUS_RANK.get(left, 0) >= STATUS_RANK.get(right, 0) else right


def _same_value(left: Any, right: Any) -> bool:
    if left == right:
        return True
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right)) < 1e-9
    if isinstance(left, str) and isinstance(right, str):
        return left.strip().lower() == right.strip().lower()
    return False


def _unique_values(values: list[Any]) -> list[Any]:
    unique: list[Any] = []
    for value in values:
        if value in (None, "", []):
            continue
        if not any(_same_value(value, existing) for existing in unique):
            unique.append(value)
    return unique


def _min_confidence(left: float | None, right: float | None) -> float | None:
    values = [item for item in (left, right) if item is not None]
    return min(values) if values else None
