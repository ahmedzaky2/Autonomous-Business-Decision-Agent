from __future__ import annotations

import re
from typing import Any

from app.extraction.schemas import EvidenceSpan, ExtractedField


def normalize_text(value: str) -> str:
    text = (value or "").replace("—", " ").replace("–", " ").replace("−", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def page_index(documents: list[dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for document in documents:
        pages = document.get("pages") or [{"page_number": 1, "text": document.get("full_text") or ""}]
        for page in pages:
            page_number = int(page.get("page_number") or 1)
            index[(str(document["document_id"]), page_number)] = {
                "document_id": document["document_id"],
                "filename": document.get("filename"),
                "page_number": page_number,
                "text": page.get("text") or "",
                "entity_id": document.get("vendor_id") or document.get("entity_id"),
            }
    return index


def excerpt_in_text(excerpt: str, page_text: str) -> bool:
    needle = normalize_text(excerpt)
    haystack = normalize_text(page_text)
    if not needle or not haystack:
        return False
    if needle in haystack:
        return True
    compact_needle = needle.replace(" ", "")
    compact_haystack = haystack.replace(" ", "")
    return bool(compact_needle) and compact_needle in compact_haystack


def locate_value(value: Any, documents: list[dict[str, Any]]) -> EvidenceSpan | None:
    if value in (None, "", []):
        return None
    candidates = _value_needles(value)
    for document in documents:
        pages = document.get("pages") or [{"page_number": 1, "text": document.get("full_text") or ""}]
        for page in pages:
            text = page.get("text") or ""
            normalized = normalize_text(text)
            for needle in candidates:
                if needle and needle in normalized:
                    excerpt = _excerpt_around(text, needle)
                    return EvidenceSpan(
                        document_id=str(document["document_id"]),
                        filename=document.get("filename"),
                        page_number=int(page.get("page_number") or 1),
                        excerpt=excerpt,
                        validated=True,
                    )
    return None


ABSENT_MARKERS = (
    "not priced",
    "not provided",
    "not specified",
    "not attached",
    "not supplied",
    "remain unconfirmed",
)
UNVERIFIED_MARKERS = (
    "target",
    "indicative",
    "pending",
    "unconfirmed",
    "estimated",
    "subject to",
    "not attached",
    "not supplied",
    "verification pending",
    "to be agreed",
    "narratively",
)


def classify_evidence_certainty(field: ExtractedField) -> ExtractedField:
    """Downgrade confirmed findings when the cited excerpt itself marks the value as unverified."""
    excerpts = " ".join(item.excerpt.lower() for item in field.evidence)
    if field.value in (None, "", []) and excerpts and any(marker in excerpts for marker in ABSENT_MARKERS):
        return field.model_copy(
            update={
                "status": "not_found",
                "value": None,
                "notes": _append_note(field.notes, "The source text states that this field is missing or unconfirmed."),
            }
        )
    if field.status != "found" or not field.evidence:
        return field
    if _value_marked_unverified(field.value, excerpts):
        return field.model_copy(
            update={
                "status": "ambiguous",
                "notes": _append_note(
                    field.notes,
                    "The supporting excerpt marks this value as a target, pending, or otherwise unverified.",
                ),
            }
        )
    return field


def _value_marked_unverified(value: Any, excerpts: str) -> bool:
    clauses = [normalize_text(part) for part in re.split(r"[;\n]", excerpts) if part.strip()]
    matched = [clause for clause in clauses if _clause_contains_value(clause, value)]
    targets = matched or [normalize_text(excerpts)]
    for window in targets:
        if "contractual" in window and not any(marker in window for marker in ("target", "pending", "unconfirmed")):
            continue
        if any(marker in window for marker in UNVERIFIED_MARKERS):
            return True
    return False


def _clause_contains_value(clause: str, value: Any) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for match in re.findall(r"\d+(?:\.\d+)?", clause):
            try:
                if abs(float(match) - float(value)) < 1e-9:
                    return True
            except ValueError:
                continue
        return False
    return any(needle and needle in clause for needle in _classification_needles(value))


def validate_field_evidence(
    field: ExtractedField,
    documents: list[dict[str, Any]],
    *,
    allowed_document_ids: set[str] | None = None,
) -> ExtractedField:
    """Keep model values only when source references can be checked against stored page text."""
    pages = page_index(documents)
    allowed = allowed_document_ids or {str(item["document_id"]) for item in documents}
    repaired: list[EvidenceSpan] = []
    for item in field.evidence:
        if item.document_id not in allowed:
            continue
        page_number = item.page_number
        if page_number is None:
            page_number = _unique_page_for_excerpt(item.document_id, item.excerpt, documents)
            if page_number is None:
                continue
        page_number = int(page_number)
        page = pages.get((item.document_id, page_number))
        if page is None:
            continue
        if excerpt_in_text(item.excerpt, page["text"]):
            repaired.append(
                item.model_copy(
                    update={
                        "filename": item.filename or page.get("filename"),
                        "page_number": page_number,
                        "field": field.name,
                        "validated": True,
                    }
                )
            )
    if not repaired and field.status in {"found", "ambiguous", "conflicting"}:
        cited_ids = {item.document_id for item in field.evidence if item.document_id in allowed}
        search_docs = [item for item in documents if not cited_ids or item["document_id"] in cited_ids]
        located = locate_value(field.value, search_docs or documents)
        if located:
            repaired.append(located.model_copy(update={"field": field.name}))
        elif field.status == "found":
            return field.model_copy(
                update={
                    "status": "ambiguous",
                    "notes": _append_note(
                        field.notes,
                        "The extracted value could not be matched to a stored source excerpt.",
                    ),
                    "evidence": [],
                    "explicit": False,
                }
            )
    return field.model_copy(update={"evidence": repaired})


def _classification_needles(value: Any) -> list[str]:
    needles = [item for item in _value_needles(value) if item]
    if isinstance(value, float) and value.is_integer():
        integer_alias = str(int(value))
        needles = [item for item in needles if item != integer_alias]
        needles.append(f"{value:.1f}")
    return sorted(set(needles), key=len, reverse=True)


def _value_needles(value: Any) -> list[str]:
    if isinstance(value, list):
        needles: list[str] = []
        for item in value:
            needles.extend(_value_needles(item))
        return needles
    text = normalize_text(str(value))
    needles = [text]
    compact = text.replace(",", "").replace("$", "").replace("%", "")
    if compact and compact not in needles:
        needles.append(compact)
    if isinstance(value, float) and value.is_integer():
        needles.append(str(int(value)))
    return [item for item in needles if item]


def _excerpt_around(text: str, needle: str, limit: int = 240) -> str:
    haystack = text or ""
    lowered = normalize_text(haystack)
    position = lowered.find(needle)
    if position < 0:
        return haystack[:limit]
    start = max(0, position - 40)
    return haystack[start : start + limit].strip()


def _unique_page_for_excerpt(document_id: str, excerpt: str, documents: list[dict[str, Any]]) -> int | None:
    matches: list[int] = []
    for document in documents:
        if str(document["document_id"]) != str(document_id):
            continue
        pages = document.get("pages") or [{"page_number": 1, "text": document.get("full_text") or ""}]
        for page in pages:
            if excerpt_in_text(excerpt, page.get("text") or ""):
                matches.append(int(page.get("page_number") or 1))
    unique = list(dict.fromkeys(matches))
    return unique[0] if len(unique) == 1 else None


def validate_source_reference(
    reference: dict[str, Any] | EvidenceSpan,
    documents: list[dict[str, Any]],
    *,
    allowed_document_ids: set[str] | None = None,
    owner_id: str | None = None,
) -> EvidenceSpan | None:
    payload = reference.model_dump() if isinstance(reference, EvidenceSpan) else dict(reference)
    document_id = str(payload.get("document_id") or "")
    excerpt = str(payload.get("excerpt") or "")
    page_number = payload.get("page_number")
    allowed = allowed_document_ids or {str(item["document_id"]) for item in documents}
    if not document_id or document_id not in allowed or not excerpt.strip():
        return None
    document = next((item for item in documents if str(item["document_id"]) == document_id), None)
    if document is None:
        return None
    owner = document.get("vendor_id") or document.get("entity_id")
    if owner_id and owner and str(owner) != str(owner_id):
        return None
    if page_number is None:
        page_number = _unique_page_for_excerpt(document_id, excerpt, documents)
        if page_number is None:
            return None
    pages = page_index(documents)
    page = pages.get((document_id, int(page_number)))
    if page is None or not excerpt_in_text(excerpt, page["text"]):
        return None
    return EvidenceSpan(
        document_id=document_id,
        filename=payload.get("filename") or page.get("filename") or document.get("filename"),
        page_number=int(page_number),
        excerpt=excerpt,
        field=payload.get("field"),
        validated=True,
    )


def is_identity_only_excerpt(excerpt: str, documents: list[dict[str, Any]] | None = None) -> bool:
    text = normalize_text(excerpt)
    if not text:
        return True
    if "vendor proposal" in text and len(text) < 90:
        return True
    if re.fullmatch(r"page \d+", text):
        return True
    for document in documents or []:
        names = [
            str(document.get("filename") or ""),
            str(document.get("vendor_id") or ""),
            str(document.get("vendor_name") or ""),
        ]
        for line in (document.get("full_text") or "").splitlines()[:3]:
            if "proposal" in line.lower() or "vendor" in line.lower():
                names.append(line)
        for name in names:
            cleaned = normalize_text(re.sub(r"\.[a-z0-9]+$", "", name.replace("_", " ")))
            if cleaned and text == cleaned:
                return True
    return False


def _append_note(existing: str | None, extra: str) -> str:
    if not existing:
        return extra
    if extra in existing:
        return existing
    return f"{existing} {extra}"
