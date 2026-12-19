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


CLAIM_SUBJECTS = {
    "uptime": re.compile(r"uptime|availability|\bsla\b", re.I),
    "saml": re.compile(r"saml|sso|single sign-on", re.I),
    "p1": re.compile(r"\bp1\b|priority[- ]?1|response time", re.I),
    "rto": re.compile(r"\brto\b|recovery time", re.I),
    "rpo": re.compile(r"\brpo\b|recovery point", re.I),
    "pricing": re.compile(r"tco|three-year|pricing|license|implementation fee|\$\s*\d", re.I),
    "iso": re.compile(r"iso(?:/iec)?\s*27001", re.I),
    "support": re.compile(r"24x7|24/7|support hours|support coverage", re.I),
}
CONTEXT_MARKERS = (
    "target",
    "indicative",
    "pending",
    "unconfirmed",
    "not attached",
    "subject to",
    "estimated",
    "nonbinding",
    "non-binding",
)
NEGATION_MARKERS = (
    "does not",
    "do not",
    "not included",
    "not provided",
    "not specified",
    "not priced",
    "optional add-on",
    "optional addon",
    "excluded",
    "not supplied",
)


def _claim_subjects(claim: str, field: str | None = None) -> list[str]:
    found = [name for name, pattern in CLAIM_SUBJECTS.items() if pattern.search(claim or "")]
    field_map = {
        "sla_uptime": "uptime",
        "sla_commitments": "uptime",
        "saml": "saml",
        "saml_sso": "saml",
        "p1": "p1",
        "p1_response_time": "p1",
        "rto": "rto",
        "rto_hours": "rto",
        "rpo": "rpo",
        "rpo_hours": "rpo",
        "pricing": "pricing",
        "three_year_tco_usd": "pricing",
        "iso": "iso",
        "iso27001": "iso",
    }
    mapped = field_map.get(str(field or ""))
    if mapped and mapped not in found:
        found.append(mapped)
    return found


def _page_sentences(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", line).strip() for line in (text or "").splitlines() if line.strip()]
    chunks: list[str] = []
    for line in lines:
        chunks.extend(part.strip() for part in re.split(r"(?<=[\.\;])\s+", line) if part.strip())
    return chunks or ([text.strip()] if text and text.strip() else [])


def _excerpt_values(excerpt: str) -> set[str]:
    values = set()
    for item in re.findall(r"\d+(?:\.\d+)?\s*%", excerpt):
        values.add(item.replace(" ", ""))
    for item in re.findall(r"\$\s*\d+(?:,\d{3})*(?:\.\d+)?", excerpt):
        values.add(item.replace(" ", "").replace(",", "").replace("$", ""))
    for item in re.findall(r"\b\d+(?:\.\d+)?\s*(?:hours?|hrs?|minutes?|mins?)\b", excerpt, re.I):
        values.add(re.sub(r"\s+", "", item.lower()))
    return values


def _claim_values(claim: str) -> set[str]:
    return _excerpt_values(claim)


def collect_claim_sources(
    claim: str,
    documents: list[dict[str, Any]],
    *,
    field: str | None = None,
) -> dict[str, Any]:
    """Search every relevant page and classify supporting, contradicting, and context-dependent excerpts."""
    subjects = _claim_subjects(claim, field)
    claim_values = _claim_values(claim)
    claim_negative = any(marker in (claim or "").lower() for marker in NEGATION_MARKERS)
    supporting: list[dict[str, Any]] = []
    contradicting: list[dict[str, Any]] = []
    context_dependent: list[dict[str, Any]] = []
    searched_documents: list[str] = []
    searched_pages = 0
    observed_values: set[str] = set()
    polarity_markers: set[str] = set()
    documents = _scope_documents_for_claim(claim, documents)

    for document in documents:
        searched_documents.append(str(document["document_id"]))
        pages = document.get("pages") or [{"page_number": 1, "text": document.get("full_text") or ""}]
        for page in pages:
            searched_pages += 1
            page_number = int(page.get("page_number") or 1)
            sentences = _page_sentences(page.get("text") or "")
            for index, sentence in enumerate(sentences):
                window = " ".join(sentences[max(0, index - 1) : index + 2])
                if is_identity_only_excerpt(sentence, documents):
                    continue
                lowered = window.lower()
                if subjects and not any(CLAIM_SUBJECTS[subject].search(window) for subject in subjects):
                    continue
                if not subjects:
                    tokens = [token for token in re.findall(r"[a-z0-9]+", (claim or "").lower()) if len(token) > 4]
                    if tokens and not any(token in lowered for token in tokens[:6]):
                        continue
                excerpt = window[:400]
                sentence = window
                ref = {
                    "document_id": str(document["document_id"]),
                    "filename": document.get("filename") or document["document_id"],
                    "page_number": page_number,
                    "excerpt": excerpt,
                    "field": field,
                }
                values = _excerpt_values(sentence)
                observed_values.update(values)
                negated = any(marker in lowered for marker in NEGATION_MARKERS)
                contextual = any(marker in lowered for marker in CONTEXT_MARKERS)
                if negated:
                    polarity_markers.add("negative")
                elif subjects:
                    polarity_markers.add("positive")
                if contextual:
                    context_dependent.append(ref)
                if claim_values and values and claim_values.isdisjoint(values):
                    contradicting.append(ref)
                    continue
                if claim_negative and not negated and (not subjects or any(CLAIM_SUBJECTS[s].search(sentence) for s in subjects)):
                    contradicting.append(ref)
                    continue
                if not claim_negative and negated:
                    contradicting.append(ref)
                    continue
                if claim_values and values and not claim_values.isdisjoint(values):
                    supporting.append(ref)
                    continue
                if not claim_values:
                    supporting.append(ref)

    unique_support = _unique_refs(supporting)
    unique_contra = _unique_refs(contradicting)
    unique_context = _unique_refs(context_dependent)
    sources_disagree = len(observed_values) > 1 or (
        "negative" in polarity_markers and "positive" in polarity_markers
    )
    return {
        "supporting": unique_support,
        "contradicting": unique_contra,
        "context_dependent": unique_context,
        "searched_pages": searched_pages,
        "searched_documents": searched_documents,
        "source_values": sorted(observed_values),
        "sources_disagree": sources_disagree,
        "subjects": subjects,
    }


def reconcile_claim_status(
    status: str,
    aggregation: dict[str, Any],
    *,
    claim: str,
) -> tuple[str, str, list[dict[str, Any]]]:
    supporting = list(aggregation.get("supporting") or [])
    contradicting = list(aggregation.get("contradicting") or [])
    context_dependent = list(aggregation.get("context_dependent") or [])
    references = _unique_refs(supporting + contradicting + context_dependent)
    searched = int(aggregation.get("searched_pages") or 0)
    if aggregation.get("sources_disagree") and (supporting or contradicting or context_dependent):
        return (
            "conflicting",
            "Relevant sources disagree after searching all available documents and pages.",
            references,
        )
    if supporting and contradicting:
        return (
            "conflicting",
            "Supporting and contradicting excerpts were found across the inspected sources.",
            references,
        )
    if contradicting and not supporting:
        return (
            "contradicted",
            "Inspected sources contain statements that contradict the claim.",
            _unique_refs(contradicting),
        )
    if supporting and context_dependent and not contradicting and any(
        marker in (claim or "").lower() for marker in ("contractual", "commit", "binding")
    ) and not any("contractual" in (item.get("excerpt") or "").lower() for item in supporting):
        return (
            "inconclusive",
            "Available excerpts are context-dependent, such as a target or pending confirmation, so the claim is not established.",
            references,
        )
    if supporting and not contradicting and not aggregation.get("sources_disagree"):
        return (
            status if status in {"supported", "inconclusive", "not_found"} else "supported",
            f"Searched {searched} page(s) and found supporting excerpts without contradictory source statements.",
            _unique_refs(supporting + context_dependent),
        )
    if not supporting and not contradicting:
        return status, "Aggregated search did not find additional subject excerpts; original evaluation was retained.", references
    if status == "contradicted" and not contradicting:
        return (
            "inconclusive",
            "A contradiction was not confirmed after searching all available documents and pages.",
            references,
        )
    return status, "The claim was evaluated against aggregated source excerpts.", references or supporting


def _scope_documents_for_claim(claim: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lowered = (claim or "").lower()
    identities: list[tuple[dict[str, Any], set[str]]] = []
    owners: dict[str, int] = {}
    for document in documents:
        terms = {
            str(document.get("vendor_id") or "").lower(),
            str(document.get("vendor_name") or "").lower(),
            str(document.get("filename") or "").lower().replace("_", " "),
        }
        labeled = re.search(r"vendor name\s*[:\-]\s*(.+)", document.get("full_text") or "", re.I)
        if labeled:
            terms.add(labeled.group(1).split("\n")[0].strip().lower())
        title = re.search(r"^(.+?)\s+[—\-]\s+vendor proposal", document.get("full_text") or "", re.I | re.M)
        if title:
            terms.add(title.group(1).strip().lower())
        cleaned = {item for item in terms if item and len(item) > 2}
        identities.append((document, cleaned))
        for term in cleaned:
            owners[term] = owners.get(term, 0) + 1
            for token in re.findall(r"[a-z0-9]+", term):
                if len(token) > 3:
                    owners[token] = owners.get(token, 0) + 1
    matched = []
    for document, terms in identities:
        distinctive = [term for term in terms if owners.get(term) == 1]
        tokens = []
        for term in terms:
            tokens.extend(token for token in re.findall(r"[a-z0-9]+", term) if len(token) > 3 and owners.get(token) == 1)
        if any(term in lowered for term in distinctive) or any(token in lowered for token in tokens):
            matched.append(document)
    return matched or documents


def _unique_refs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        key = (item.get("document_id"), item.get("page_number"), item.get("excerpt"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique
