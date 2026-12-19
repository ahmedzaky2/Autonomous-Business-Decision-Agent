from __future__ import annotations

import json
import re
from typing import Any

from app.schemas import EvidenceCheck, EvidenceRef


def parse_claims_payload(claims_json: Any) -> list[dict[str, Any]]:
    payload = claims_json
    if payload in (None, ""):
        return []
    if isinstance(payload, list):
        parsed = payload
    elif isinstance(payload, dict):
        parsed = [payload]
    else:
        text = str(payload).strip()
        parsed = None
        for _ in range(3):
            try:
                parsed = json.loads(text)
                break
            except json.JSONDecodeError:
                try:
                    parsed, _index = json.JSONDecoder().raw_decode(text)
                    break
                except json.JSONDecodeError:
                    if text.startswith('"') and text.endswith('"'):
                        text = text[1:-1]
                        continue
                    return []
        if isinstance(parsed, str):
            return parse_claims_payload(parsed)
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []
    claims: list[dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict) and (item.get("claim") or item.get("text")):
            claims.append(item)
        elif isinstance(item, str) and item.strip() and not item.strip().startswith("["):
            claims.append({"claim": item.strip()})
    return claims

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "does",
    "not",
    "provide",
    "verifiable",
    "evidence",
    "uploaded",
    "proposal",
    "vendor",
    "offer",
    "base",
    "within",
    "into",
    "their",
    "have",
    "has",
    "are",
    "was",
    "were",
    "any",
    "all",
}

SUBJECT_PATTERNS = {
    "saml": re.compile(r"saml|sso", re.I),
    "uptime": re.compile(r"uptime|availability|sla", re.I),
    "p1": re.compile(r"\bp1\b|priority[- ]?1|response", re.I),
    "support": re.compile(r"support|24x7|24/7", re.I),
    "rto": re.compile(r"\brto\b|recovery time", re.I),
    "rpo": re.compile(r"\brpo\b|recovery point", re.I),
    "iso": re.compile(r"iso(?:/iec)?\s*27001", re.I),
    "pricing": re.compile(r"tco|three-year|pricing|license fee|\$\s*\d", re.I),
}

NEGATIVE_MARKERS = (
    "does not",
    "do not",
    "did not",
    "no verifiable",
    "not provide",
    "not provided",
    "missing",
    "absent",
    "without",
    "lacks",
    "lack of",
    "no evidence",
    "not found",
    "not specified",
    "not included",
)
GENERIC_VENDOR_TOKENS = {
    "vendor",
    "proposal",
    "digital",
    "solutions",
    "enterprise",
    "technologies",
    "systems",
    "group",
    "company",
    "limited",
    "document",
    "documents",
}
FIELD_SUBJECTS = {
    "saml": "saml",
    "saml_sso": "saml",
    "uptime": "uptime",
    "sla_uptime": "uptime",
    "sla_commitments": "uptime",
    "p1": "p1",
    "p1_response_time": "p1",
    "response_time": "p1",
    "support": "support",
    "support_hours": "support",
    "rto": "rto",
    "rto_hours": "rto",
    "rpo": "rpo",
    "rpo_hours": "rpo",
    "iso": "iso",
    "pricing": "pricing",
    "three_year_tco_usd": "pricing",
    "annual_license_usd": "pricing",
}


def _pages(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    corpus = []
    for document in documents:
        pages = document.get("pages") or [{"page_number": 1, "text": document.get("full_text", "")}]
        for page in pages:
            corpus.append(
                {
                    "document_id": document["document_id"],
                    "filename": document["filename"],
                    "vendor_id": document.get("vendor_id"),
                    "page_number": page.get("page_number"),
                    "text": page.get("text") or "",
                }
            )
    return corpus


def _sentences(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", line).strip() for line in (text or "").splitlines() if line.strip()]
    chunks: list[str] = []
    for line in lines:
        parts = re.split(r"(?<=[\.\;])\s+", line)
        chunks.extend(part.strip() for part in parts if part.strip())
    return chunks


def _claim_numbers(claim: str) -> list[str]:
    text = claim.lower().replace(",", "")
    values: list[str] = []
    patterns = (
        r"\d+(?:\.\d+)?\s*%",
        r"\$\s*\d+(?:\.\d+)?",
        r"\b\d+(?:\.\d+)?\s*(?:hours?|hrs?|minutes?|mins?)\b",
        r"\b\d{4,}(?:\.\d+)?\b",
    )
    for pattern in patterns:
        for item in re.findall(pattern, text):
            compact = item.replace("$", "").replace("%", "").replace(" ", "")
            compact = re.sub(r"(hours?|hrs?|minutes?|mins?)$", "", compact)
            if compact and compact not in values:
                values.append(compact)
    return values


def _is_negative(claim: str) -> bool:
    lowered = claim.lower()
    if not any(marker in lowered for marker in NEGATIVE_MARKERS):
        return False
    # Mixed claims can assert a value and also deny another fact.
    if _claim_numbers(claim) and not lowered.strip().startswith(("does not", "do not", "did not")):
        return False
    return True


def _subjects(claim: str, field: str | None = None) -> list[str]:
    found = [name for name, pattern in SUBJECT_PATTERNS.items() if pattern.search(claim)]
    mapped = FIELD_SUBJECTS.get(str(field or ""))
    if mapped and mapped not in found:
        found.append(mapped)
    return found


def _document_identity_terms(document: dict[str, Any]) -> set[str]:
    title = ""
    title_match = re.search(r"^(.+?)\s+[—\-]\s+vendor proposal", document.get("full_text") or "", re.I | re.M)
    if title_match:
        title = title_match.group(1).strip().lower()
    labeled = re.search(r"vendor name\s*[:\-]\s*(.+)", document.get("full_text") or "", re.I)
    labeled_name = labeled.group(1).split("\n")[0].strip().lower() if labeled else ""
    filename = str(document.get("filename") or "")
    stem = re.sub(r"\.[a-z0-9]+$", "", filename.lower())
    sources = [
        title,
        labeled_name,
        str(document.get("vendor_id") or "").lower(),
        str(document.get("vendor_name") or "").lower(),
        stem.replace("_", " "),
        stem,
    ]
    terms: set[str] = set()
    for source in sources:
        cleaned = re.sub(r"\s+", " ", source).strip()
        if len(cleaned) > 3:
            terms.add(cleaned)
        for token in re.findall(r"[a-z0-9]+", cleaned):
            if len(token) > 3 and token not in GENERIC_VENDOR_TOKENS:
                terms.add(token)
    return terms


def _vendor_documents(claim: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lowered = claim.lower()
    identities = [(document, _document_identity_terms(document)) for document in documents]
    owners: dict[str, int] = {}
    for _document, terms in identities:
        for term in terms:
            owners[term] = owners.get(term, 0) + 1
    matched = []
    for document, terms in identities:
        distinctive = [term for term in terms if owners.get(term) == 1]
        if any(term and term in lowered for term in distinctive):
            matched.append(document)
    return matched or documents


def _window_value_hits(window: str, claim: str) -> int:
    compact_window = window.lower().replace(",", "").replace("$", "").replace(" ", "")
    hits = 0
    for token in _claim_numbers(claim):
        candidates = {token, token.replace(".0", "")}
        if any(item and re.search(rf"(?<!\d){re.escape(item)}(?!\d)", compact_window) for item in candidates):
            hits += 1
    return hits


def _clip_excerpt(window: str, claim: str, limit: int = 400) -> str:
    if len(window) <= limit:
        return window
    lowered = window.lower()
    anchors = list(_claim_numbers(claim))
    anchors.extend(
        marker
        for marker in [
            "not specified",
            "not provided",
            "not priced",
            "not attached",
            "optional add-on",
            "unconfirmed",
            "rto",
            "rpo",
            "saml",
        ]
        if marker in claim.lower() or marker in lowered
    )
    for token in anchors:
        position = lowered.find(token)
        if position >= 0:
            start = max(0, position - 40)
            return window[start : start + limit]
    return window[:limit]


def _relevant_excerpt(
    page_text: str,
    claim: str,
    subjects: list[str],
    require_values: bool = False,
) -> tuple[int, str] | None:
    sentences = _sentences(page_text)
    ranked: list[tuple[int, str]] = []
    claim_tokens = [
        token
        for token in re.findall(r"[a-z0-9%\.]+", claim.lower())
        if token not in STOPWORDS and len(token) > 2
    ]
    claim_values = _claim_numbers(claim)
    for index, sentence in enumerate(sentences):
        lowered = sentence.lower()
        if sentence.lower().startswith("fictional synthetic") or re.fullmatch(r"page \d+", lowered):
            continue
        if "vendor proposal" in lowered and len(sentence) < 80 and not any(token in lowered for token in claim.lower().split()[:3]):
            continue
        window_end = min(len(sentences), index + 14)
        if window_end < len(sentences) and not sentences[window_end - 1].endswith((".", ";", ":")):
            window_end += 1
        window = " ".join(sentences[index:window_end])
        window_l = window.lower().replace(",", "")
        subject_hits = sum(1 for subject in subjects if SUBJECT_PATTERNS[subject].search(window))
        token_hits = sum(1 for token in claim_tokens if token.replace(",", "") in window_l)
        value_hits = _window_value_hits(window, claim)
        absent_hits = sum(
            1
            for marker in ["not specified", "not provided", "not priced", "not attached", "optional add-on", "unconfirmed"]
            if marker in window_l
        )
        score = subject_hits * 5 + token_hits + value_hits * 12 + absent_hits * 6
        if subjects and subject_hits == 0:
            continue
        claimed_percents = [item for item in claim_values if f"{item}%" in claim.lower().replace(" ", "")]
        if require_values and claimed_percents and not any(item in window_l.replace(" ", "") for item in claimed_percents):
            continue
        if require_values and claim_values and value_hits == 0:
            continue
        if score > 0:
            ranked.append((score, window))
    if not ranked:
        return None
    ranked.sort(key=lambda item: item[0], reverse=True)
    score, window = ranked[0]
    return score, _clip_excerpt(window, claim)


def _best_reference(
    pages: list[dict[str, Any]],
    claim: str,
    subjects: list[str],
    field: str | None,
    require_values: bool = False,
) -> EvidenceRef | None:
    best: tuple[int, EvidenceRef] | None = None
    for page in pages:
        matched = _relevant_excerpt(page["text"], claim, subjects, require_values=require_values)
        if not matched:
            continue
        score, excerpt = matched
        if subjects:
            score += sum(1 for subject in subjects if SUBJECT_PATTERNS[subject].search(excerpt))
        ref = EvidenceRef(
            document_id=page["document_id"],
            filename=page["filename"],
            page_number=page["page_number"],
            excerpt=excerpt,
            field=field,
        )
        if best is None or score > best[0]:
            best = (score, ref)
    return best[1] if best else None


def _conflict_values(pages: list[dict[str, Any]], subjects: list[str]) -> list[str]:
    values: list[str] = []
    for page in pages:
        for sentence in _sentences(page["text"]):
            if subjects and not any(SUBJECT_PATTERNS[subject].search(sentence) for subject in subjects):
                continue
            percents = re.findall(r"\d+(?:\.\d+)?\s*%", sentence)
            values.extend(percents)
    unique = []
    for item in values:
        if item not in unique:
            unique.append(item)
    return unique


def verify_claims(claims: list[dict[str, Any]], documents: list[dict[str, Any]]) -> list[EvidenceCheck]:
    results: list[EvidenceCheck] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        needle = str(claim.get("text") or claim.get("claim") or "").strip()
        if needle.startswith("["):
            results.append(
                EvidenceCheck(
                    claim=needle,
                    verified=False,
                    label="unverified",
                    status="inconclusive",
                    references=[],
                    notes="Claims payload was not parsed into individual business claims.",
                    explanation="A JSON claims payload is not itself a business claim and cannot be verified from document text.",
                )
            )
            continue
        field = claim.get("field")
        scoped_docs = _vendor_documents(needle, documents)
        pages = _pages(scoped_docs)
        subjects = _subjects(needle, field)
        negative = _is_negative(needle)
        inspected_pages = len(pages)
        reference = _best_reference(pages, needle, subjects, field, require_values=not negative)
        excerpt = reference.excerpt if reference else None

        status = "inconclusive"
        explanation = "The claim could not be evaluated against the uploaded documents."
        if not needle:
            status = "inconclusive"
            explanation = "No claim text was provided."
        elif not pages:
            status = "inconclusive"
            explanation = "No uploaded document pages were available for inspection."
        elif negative:
            if inspected_pages == 0:
                status = "inconclusive"
                explanation = "Negative claim was not checked because no pages were inspected."
            elif subjects:
                positive_refs = []
                absent_refs = []
                for subject in subjects:
                    subject_ref = _best_reference(pages, needle, [subject], field, require_values=False)
                    if not subject_ref:
                        continue
                    excerpt_l = subject_ref.excerpt.lower()
                    absent_markers = [
                        "not specified",
                        "not provided",
                        "not priced",
                        "not attached",
                        "pending",
                        "optional add-on",
                        "excluded",
                        "unconfirmed",
                        "incomplete",
                    ]
                    absent = any(marker in excerpt_l for marker in absent_markers)
                    if not absent:
                        page_text = " ".join(page["text"] for page in pages).lower()
                        if any(marker in page_text for marker in absent_markers) and not re.search(r"\d+\s*h", excerpt_l):
                            if any(subject in {"rto", "rpo", "pricing"} for subject in subjects):
                                absent = any(marker in page_text for marker in absent_markers)
                    if absent:
                        absent_refs.append(subject_ref)
                    else:
                        positive_refs.append(subject_ref)
                if positive_refs:
                    reference = positive_refs[0]
                    status = "contradicted"
                    explanation = (
                        f"The negative claim is contradicted by inspected document content on page {reference.page_number}."
                    )
                elif absent_refs:
                    reference = absent_refs[0]
                    status = "supported"
                    explanation = (
                        f"Inspected page {reference.page_number} and found the subject marked absent, optional, or unverified."
                    )
                else:
                    status = "supported"
                    explanation = (
                        f"Inspected {inspected_pages} page(s) in the relevant vendor documents and did not find "
                        "content supporting the denied subject."
                    )
                    body = [
                        sentence
                        for sentence in _sentences(pages[0]["text"])
                        if not sentence.lower().startswith("fictional synthetic")
                        and "vendor proposal" not in sentence.lower()
                        and not re.fullmatch(r"page \d+", sentence.lower())
                    ]
                    reference = EvidenceRef(
                        document_id=pages[0]["document_id"],
                        filename=pages[0]["filename"],
                        page_number=pages[0]["page_number"],
                        excerpt=(body[0] if body else pages[0]["text"][:240])[:400],
                        field=field,
                    )
            elif subjects and inspected_pages > 0:
                status = "supported"
                explanation = (
                    f"Inspected {inspected_pages} page(s) in the relevant vendor documents and did not find "
                    "content supporting the denied subject."
                )
                inspected_excerpt = None
                inspected_page = pages[0]
                for page in pages:
                    excerpt_candidate = _relevant_excerpt(page["text"], needle, subjects, require_values=False)
                    if excerpt_candidate:
                        inspected_excerpt = excerpt_candidate[1]
                        inspected_page = page
                        break
                if inspected_excerpt is None:
                    body = [
                        sentence
                        for sentence in _sentences(pages[0]["text"])
                        if not sentence.lower().startswith("fictional synthetic")
                        and "vendor proposal" not in sentence.lower()
                        and not re.fullmatch(r"page \d+", sentence.lower())
                    ]
                    inspected_excerpt = (body[0] if body else pages[0]["text"][:240])[:400]
                reference = EvidenceRef(
                    document_id=inspected_page["document_id"],
                    filename=inspected_page["filename"],
                    page_number=inspected_page["page_number"],
                    excerpt=inspected_excerpt,
                    field=field,
                )
            else:
                status = "inconclusive"
                explanation = "Negative claim did not identify a document subject that could be inspected."
        else:
            conflicts = _conflict_values(pages, subjects) if "uptime" in subjects or field == "sla_uptime" else []
            claim_percents = re.findall(r"\d+(?:\.\d+)?\s*%", needle)
            if len(set(conflicts)) > 1 and claim_percents and not any(item.replace(" ", "") in needle.replace(" ", "") for item in conflicts):
                status = "conflicting"
                explanation = f"Inspected pages contain conflicting values: {', '.join(conflicts)}."
            elif reference:
                excerpt_l = reference.excerpt.lower()
                asserts_contractual = bool(
                    re.search(r"contractual(?:ly)?\s+(?:commit|uptime|availability|monthly|sla)|commits to \d", needle.lower())
                )
                describes_unverified = any(
                    marker in needle.lower() for marker in ["nonbinding", "non-binding", "target", "pending", "not attached"]
                )
                uptime_context = excerpt_l
                claimed_percents = [item for item in _claim_numbers(needle) if f"{item}%" in needle.lower().replace(" ", "")]
                if claimed_percents:
                    page_text = next((page["text"] for page in pages if page["document_id"] == reference.document_id), "")
                    for sentence in _sentences(page_text):
                        if claimed_percents[0] in sentence.replace(" ", ""):
                            nearby = " ".join(_sentences(page_text)[_sentences(page_text).index(sentence) : _sentences(page_text).index(sentence) + 3])
                            uptime_context = nearby.lower()
                            break
                if (
                    asserts_contractual
                    and not describes_unverified
                    and any(marker in uptime_context for marker in ["target", "not attached", "pending"])
                    and "contractual schedule" not in uptime_context
                    and "contractual commitment" not in uptime_context
                ):
                    status = "contradicted"
                    explanation = (
                        f"The claim asserts a contractual commitment, but page {reference.page_number} only states a target or unverified value."
                    )
                else:
                    status = "supported"
                    explanation = f"A relevant excerpt on page {reference.page_number} supports the claim."
            else:
                status = "not_found"
                explanation = (
                    f"Inspected {inspected_pages} page(s) and found no excerpt that supports this specific claim. "
                    "Document existence or a title line is not treated as evidence."
                )

        references = [reference] if reference else []
        if needle and pages and not negative:
            from app.extraction.evidence import collect_claim_sources, reconcile_claim_status

            aggregation = collect_claim_sources(needle, scoped_docs, field=field)
            aggregated_status, aggregated_reason, aggregated_refs = reconcile_claim_status(
                status,
                aggregation,
                claim=needle,
            )
            if aggregated_status in {"conflicting", "contradicted"} or (
                aggregated_status == "inconclusive" and status == "supported"
            ):
                status = aggregated_status
                explanation = aggregated_reason
            merged = []
            seen_refs = set()
            for item in references + [
                EvidenceRef(
                    document_id=ref["document_id"],
                    filename=ref.get("filename") or ref["document_id"],
                    page_number=ref.get("page_number"),
                    excerpt=ref["excerpt"],
                    field=field,
                )
                for ref in aggregated_refs
            ]:
                key = (item.document_id, item.page_number, item.excerpt)
                if key in seen_refs:
                    continue
                seen_refs.add(key)
                merged.append(item)
            references = merged or references

        verified = status == "supported"
        results.append(
            EvidenceCheck(
                claim=needle or "Unnamed claim",
                verified=verified,
                label="verified" if verified else "unverified",
                status=status,  # type: ignore[arg-type]
                references=references,
                notes=explanation,
                explanation=explanation,
            )
        )
    return results
