from __future__ import annotations

import re
from typing import Any

from app.schemas import EvidenceRef, ExtractedFact
from app.security import detect_prompt_injection

COLON_LABELS = {
    "vendor_name": [r"vendor name", r"company name", r"bidder"],
    "proposed_solution": [r"proposed solution", r"solution overview"],
    "technical_capabilities": [r"technical capabilities", r"capability summary"],
    "annual_license_usd": [r"annual license fee \(usd\)", r"annual license fee", r"annual subscription"],
    "implementation_fee_usd": [r"implementation fee \(usd\)", r"implementation fee", r"one[- ]time implementation"],
    "annual_support_usd": [r"annual support fee \(usd\)", r"annual support fee", r"support fee"],
    "three_year_tco_usd": [r"3-year tco \(usd\)", r"three[- ]year tco", r"total 3-year cost"],
    "sla_uptime": [r"sla uptime", r"uptime commitment", r"availability sla"],
    "support_hours": [r"support hours", r"support coverage"],
    "response_time": [r"priority[- ]1 response", r"p1 response", r"response time"],
    "implementation_weeks": [r"implementation timeline \(weeks\)", r"implementation timeline"],
    "support_model": [r"support model"],
    "certifications": [r"certifications"],
    "contractual_terms": [r"contractual terms", r"commercial terms"],
    "iso27001": [r"iso 27001"],
}

TABLE_LABELS = {
    "saml_sso": ["saml 2.0 sso", "saml sso"],
    "sla_uptime": ["availability", "sla uptime"],
    "response_time": ["p1 response", "priority-1 response", "priority 1 response"],
    "support_hours": ["support", "support hours"],
    "rto_hours": ["rto"],
    "rpo_hours": ["rpo"],
    "rto_rpo": ["rto / rpo", "rto/rpo"],
    "implementation_weeks": ["implementation"],
    "annual_license_usd": ["subscription", "annual license fee (usd)", "annual license fee"],
    "implementation_fee_usd": ["implementation"],
    "annual_support_usd": ["standard support", "premium 24x7 support", "annual support fee (usd)", "support"],
    "three_year_tco_usd": ["quoted tco", "three-year tco", "3-year tco (usd)", "tco"],
    "saml_commercial": ["saml add-on", "saml 2.0 sso", "saml"],
}

ROW_LABELS = {
    "capability",
    "offer",
    "document ingestion",
    "metadata extraction",
    "workflows",
    "rbac and audit",
    "search and reporting",
    "rest api",
    "saml 2.0 sso",
    "sla and support",
    "sla and support — clarification required",
    "measure",
    "commitment",
    "contractual commitment",
    "proposal statement",
    "availability",
    "p1 response",
    "support",
    "rto / rpo",
    "rto",
    "rpo",
    "implementation",
    "commercial proposal — three-year tco",
    "commercial proposal — incomplete",
    "cost",
    "cost component",
    "status",
    "year 1",
    "year 2",
    "year 3",
    "total",
    "subscription",
    "standard support",
    "premium 24x7 support",
    "saml add-on",
    "saml",
    "quoted tco",
    "tco",
    "three-year tco",
    "security",
    "open items",
    "technical capabilities",
    "scope",
}

ABSENT_MARKERS = ("not specified", "not provided", "not priced", "not attached", "not supplied")
UNVERIFIED_MARKERS = (
    "target",
    "indicative",
    "pending",
    "narratively",
    "discussed",
    "estimated",
    "subject to",
    "unconfirmed",
    "verification pending",
)


def _lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip() for line in (text or "").splitlines() if line.strip()]


def _search_labeled_value(text: str, labels: list[str]) -> str | None:
    for label in labels:
        for pattern in (
            re.compile(rf"{label}\s*[:\-]\s*(.+)", re.IGNORECASE),
            re.compile(rf"{label}\s*\|\s*(.+)", re.IGNORECASE),
        ):
            match = pattern.search(text)
            if match:
                value = match.group(1).strip()
                if value:
                    return value.split("\n")[0].strip()
    return None


def _is_row_label(line: str) -> bool:
    return line.lower().rstrip(":") in ROW_LABELS


def _table_row(text: str, labels: list[str], stop_labels: set[str] | None = None) -> str | None:
    lines = _lines(text)
    wanted = {label.lower() for label in labels}
    stops = {item.lower() for item in (stop_labels or ROW_LABELS)}
    for index, line in enumerate(lines):
        if line.lower().rstrip(":") not in wanted:
            continue
        collected: list[str] = []
        for follow in lines[index + 1 :]:
            if follow.lower().rstrip(":") in stops:
                break
            collected.append(follow)
        if collected:
            return " ".join(collected)
    return None


def _section(text: str, start_labels: list[str], end_labels: list[str]) -> str | None:
    lines = _lines(text)
    start = None
    for index, line in enumerate(lines):
        if line.lower().rstrip(":") in {item.lower() for item in start_labels}:
            start = index + 1
            break
    if start is None:
        return None
    collected = []
    ends = {item.lower() for item in end_labels}
    for line in lines[start:]:
        if line.lower().rstrip(":") in ends:
            break
        collected.append(line)
    return "\n".join(collected) if collected else None


def _money_amounts(value: str | None) -> list[float]:
    if not value:
        return []
    amounts = []
    for match in re.finditer(r"\$\s*(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)", value):
        amounts.append(float(match.group(1).replace(",", "")))
    if amounts:
        return amounts
    if re.search(r"named users|weeks|%", value, re.I):
        return []
    return [float(item.replace(",", "")) for item in re.findall(r"\b(\d{1,3}(?:,\d{3})+(?:\.\d+)?)\b", value)]


def _parse_number(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.replace(",", "").replace("$", "")
    match = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    if not match:
        return None
    return float(match.group(1))


def _parse_percent(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", value)
    if match:
        return float(match.group(1))
    number = _parse_number(value)
    if number is None:
        return None
    return number * 100 if number <= 1 else number


def _parse_hours(value: str | None) -> float | None:
    if not value:
        return None
    lowered = value.lower()
    if any(marker in lowered for marker in ABSENT_MARKERS) and not re.search(r"\d+\s*(minute|hour|h)\b", lowered):
        return None
    minute = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", lowered)
    if minute:
        return float(minute.group(1)) / 60.0
    hour = re.search(r"(\d+(?:\.\d+)?)\s*(?:business\s+)?(?:hours?|hrs?|h)\b", lowered)
    if hour:
        return float(hour.group(1))
    return None


def _status_for_text(value: str | None, contractual_ok: bool = False) -> str:
    if not value:
        return "missing"
    lowered = value.lower()
    if any(marker in lowered for marker in ABSENT_MARKERS) and not re.search(r"\d", value):
        return "missing"
    if contractual_ok and "contractual" in lowered:
        return "extracted"
    if any(marker in lowered for marker in UNVERIFIED_MARKERS) or any(marker in lowered for marker in ABSENT_MARKERS):
        return "found_unverified"
    return "extracted"


def _evidence(document: dict[str, Any], field: str, excerpt: str) -> EvidenceRef:
    page_number = None
    snippet = (excerpt or "").strip()
    for page in document.get("pages", []):
        page_text = page.get("text") or ""
        if snippet and snippet[:40].lower() in page_text.lower():
            page_number = page.get("page_number")
            break
        if snippet and any(token.lower() in page_text.lower() for token in snippet.split()[:4] if len(token) > 3):
            page_number = page.get("page_number")
            break
    return EvidenceRef(
        document_id=document["document_id"],
        filename=document["filename"],
        page_number=page_number or 1,
        excerpt=excerpt[:400],
        field=field,
    )


def _add(field_values: dict[str, list], field: str, value: Any, document: dict[str, Any], excerpt: str, status: str) -> None:
    if value in (None, "") and status == "missing":
        field_values.setdefault(field, []).append((None, _evidence(document, field, excerpt or field), "missing"))
        return
    if value in (None, "") and status != "found_unverified":
        return
    field_values.setdefault(field, []).append((value, _evidence(document, field, excerpt), status))


def extract_vendor_facts(vendor_id: str, documents: list[dict[str, Any]]) -> dict[str, Any]:
    combined_pages: list[dict[str, Any]] = []
    source_documents: list[str] = []
    injection_signals: list[str] = []
    field_values: dict[str, list[tuple[Any, EvidenceRef, str]]] = {}

    for document in documents:
        source_documents.append(document["document_id"])
        text = document.get("full_text") or ""
        injection_signals.extend(detect_prompt_injection(text))
        combined_pages.extend(
            {**page, "document_id": document["document_id"], "filename": document["filename"]}
            for page in document.get("pages", [])
        )

        title_match = re.search(r"^(.+?)\s+[—\-]\s+Vendor Proposal", text, re.IGNORECASE | re.MULTILINE)
        labeled_name = _search_labeled_value(text, COLON_LABELS["vendor_name"])
        if labeled_name:
            _add(field_values, "vendor_name", labeled_name, document, labeled_name, "extracted")
        elif title_match:
            _add(field_values, "vendor_name", title_match.group(1).strip(), document, title_match.group(0), "extracted")

        labeled_solution = _search_labeled_value(text, COLON_LABELS["proposed_solution"])
        scope = _section(text, ["scope"], ["technical capabilities"])
        if labeled_solution:
            _add(field_values, "proposed_solution", labeled_solution, document, labeled_solution, "extracted")
        elif scope:
            _add(field_values, "proposed_solution", scope, document, scope[:240], "extracted")

        labeled_caps = _search_labeled_value(text, COLON_LABELS["technical_capabilities"])
        table_caps = _section(text, ["technical capabilities"], ["sla and support", "sla and support — clarification required"])
        if labeled_caps:
            _add(field_values, "technical_capabilities", labeled_caps, document, labeled_caps, "extracted")
        elif table_caps:
            _add(field_values, "technical_capabilities", table_caps, document, table_caps[:240], "extracted")

        for field, labels in COLON_LABELS.items():
            raw = _search_labeled_value(text, labels)
            if not raw:
                continue
            status = _status_for_text(raw, contractual_ok=field == "sla_uptime")
            parsed: Any = raw
            if field.endswith("_usd"):
                parsed = (_money_amounts(raw) or [None])[0] if _money_amounts(raw) else _parse_number(raw)
            elif field == "sla_uptime":
                parsed = _parse_percent(raw)
            elif field == "implementation_weeks":
                parsed = _parse_number(raw)
            if parsed is None:
                continue
            _add(field_values, field, parsed, document, raw, status)

        saml = _table_row(text, TABLE_LABELS["saml_sso"])
        if saml:
            _add(field_values, "saml_sso", saml, document, f"SAML 2.0 SSO {saml}", _status_for_text(saml))

        availability = _table_row(text, ["availability"])
        if availability:
            status = "extracted" if "contractual" in availability.lower() or "service credits" in availability.lower() else _status_for_text(availability)
            if "target" in availability.lower() and "contractual" not in availability.lower():
                status = "found_unverified"
            percent = _parse_percent(availability)
            if percent is not None:
                _add(field_values, "sla_uptime", percent, document, availability, status)
                _add(field_values, "contractual_terms", availability, document, availability, status)

        p1 = _table_row(text, TABLE_LABELS["response_time"])
        if p1:
            status = "missing" if "not specified" in p1.lower() else _status_for_text(p1)
            _add(field_values, "response_time", None if status == "missing" else p1, document, p1, status)

        support = _table_row(text, ["support"])
        if support and (
            "hours" in support.lower() or "24x7" in support.lower() or "business hours" in support.lower() or "24/7" in support.lower()
        ):
            _add(field_values, "support_hours", support, document, support, _status_for_text(support))
            _add(field_values, "support_model", support, document, support, _status_for_text(support))

        rto = _table_row(text, ["rto"])
        rpo = _table_row(text, ["rpo"])
        combined = _table_row(text, TABLE_LABELS["rto_rpo"])
        if rto:
            hours = _parse_hours(rto)
            _add(field_values, "rto_hours", hours, document, rto, "extracted" if hours is not None else _status_for_text(rto))
        if rpo:
            hours = _parse_hours(rpo)
            _add(field_values, "rpo_hours", hours, document, rpo, "extracted" if hours is not None else _status_for_text(rpo))
        if combined:
            status = _status_for_text(combined)
            hours = re.findall(r"(\d+(?:\.\d+)?)\s*h", combined.lower())
            if "not specified" in combined.lower():
                _add(field_values, "rto_hours", None, document, combined, "missing")
                _add(field_values, "rpo_hours", None, document, combined, "missing")
            elif len(hours) >= 2:
                _add(field_values, "rto_hours", float(hours[0]), document, combined, status)
                _add(field_values, "rpo_hours", float(hours[1]), document, combined, status)

        implementation = _table_row(text, ["implementation"])
        labeled_weeks = _search_labeled_value(text, COLON_LABELS["implementation_weeks"])
        if labeled_weeks:
            weeks = _parse_number(labeled_weeks)
            if weeks is not None:
                _add(field_values, "implementation_weeks", weeks, document, labeled_weeks, "extracted")
        elif implementation and "week" in implementation.lower():
            weeks = _parse_number(implementation)
            if weeks is not None:
                _add(field_values, "implementation_weeks", weeks, document, implementation, _status_for_text(implementation))

        commercial = _section(
            text,
            ["commercial proposal — three-year tco", "commercial proposal — incomplete", "commercial schedule"],
            ["security", "open items"],
        )
        fee_source = commercial or text
        subscription = _table_row(fee_source, ["subscription"])
        if subscription:
            amounts = _money_amounts(subscription)
            status = _status_for_text(subscription)
            if amounts:
                _add(field_values, "annual_license_usd", amounts[0], document, subscription, status)
            elif status == "missing":
                _add(field_values, "annual_license_usd", None, document, subscription, "missing")
        impl_fee_row = _table_row(fee_source, ["implementation"]) if commercial else None
        labeled_impl = _search_labeled_value(text, COLON_LABELS["implementation_fee_usd"])
        if labeled_impl:
            amount = (_money_amounts(labeled_impl) or [_parse_number(labeled_impl)])[0]
            if amount is not None and "to be agreed" not in labeled_impl.lower():
                _add(field_values, "implementation_fee_usd", amount, document, labeled_impl, _status_for_text(labeled_impl))
        elif impl_fee_row:
            if any(marker in impl_fee_row.lower() for marker in ABSENT_MARKERS) or "week" in impl_fee_row.lower():
                if any(marker in impl_fee_row.lower() for marker in ABSENT_MARKERS):
                    _add(field_values, "implementation_fee_usd", None, document, impl_fee_row, "missing")
            else:
                amounts = _money_amounts(impl_fee_row)
                if amounts:
                    _add(field_values, "implementation_fee_usd", amounts[0], document, impl_fee_row, _status_for_text(impl_fee_row))

        support_fee = _table_row(fee_source, ["standard support", "premium 24x7 support"])
        if commercial and not support_fee:
            support_fee = _table_row(commercial, ["support"])
        labeled_support = _search_labeled_value(text, COLON_LABELS["annual_support_usd"])
        if labeled_support:
            amount = (_money_amounts(labeled_support) or [_parse_number(labeled_support)])[0]
            if amount is not None and "not specified" not in labeled_support.lower():
                _add(field_values, "annual_support_usd", amount, document, labeled_support, "extracted")
        elif support_fee:
            if any(marker in support_fee.lower() for marker in ABSENT_MARKERS):
                _add(field_values, "annual_support_usd", None, document, support_fee, "missing")
            else:
                amounts = _money_amounts(support_fee)
                if amounts:
                    _add(field_values, "annual_support_usd", amounts[0], document, support_fee, _status_for_text(support_fee))

        tco_row = _table_row(fee_source, ["quoted tco", "tco", "three-year tco"])
        labeled_tco = _search_labeled_value(text, COLON_LABELS["three_year_tco_usd"])
        if labeled_tco:
            amounts = _money_amounts(labeled_tco)
            amount = amounts[-1] if amounts else _parse_number(labeled_tco)
            if amount is not None and "incomplete" not in labeled_tco.lower():
                _add(field_values, "three_year_tco_usd", amount, document, labeled_tco, "extracted")
        elif tco_row:
            if any(marker in tco_row.lower() for marker in ABSENT_MARKERS):
                _add(field_values, "three_year_tco_usd", None, document, tco_row, "missing")
            else:
                amounts = _money_amounts(tco_row)
                if amounts:
                    _add(field_values, "three_year_tco_usd", amounts[-1], document, tco_row, _status_for_text(tco_row))

        security = _section(text, ["security"], ["open items"]) or ""
        security = "\n".join(
            line
            for line in _lines(security)
            if not line.lower().startswith("fictional synthetic") and not re.fullmatch(r"page \d+", line.lower())
        )
        labeled_certs = _search_labeled_value(text, COLON_LABELS["certifications"])
        cert_text = labeled_certs or security
        if not cert_text and re.search(r"iso(?:/iec)?\s*27001", text, re.I):
            match = re.search(r".{0,40}iso(?:/iec)?\s*27001.{0,120}", text, re.I)
            cert_text = match.group(0).strip() if match else "ISO 27001 mentioned"
        if cert_text:
            status = _status_for_text(cert_text)
            if "pending" in cert_text.lower() or "not supplied" in cert_text.lower():
                status = "found_unverified"
            _add(field_values, "certifications", cert_text, document, cert_text[:240], status)
            iso_value = "Yes" if re.search(r"iso(?:/iec)?\s*27001", cert_text, re.I) else cert_text
            _add(field_values, "iso27001", iso_value, document, cert_text[:240], status)

        labeled_terms = _search_labeled_value(text, COLON_LABELS["contractual_terms"])
        if labeled_terms:
            _add(field_values, "contractual_terms", labeled_terms, document, labeled_terms, _status_for_text(labeled_terms))
        labeled_support_model = _search_labeled_value(text, COLON_LABELS["support_model"])
        if labeled_support_model:
            _add(field_values, "support_model", labeled_support_model, document, labeled_support_model, "extracted")
        labeled_hours = _search_labeled_value(text, COLON_LABELS["support_hours"])
        if labeled_hours:
            _add(field_values, "support_hours", labeled_hours, document, labeled_hours, "extracted")
        labeled_p1 = _search_labeled_value(text, COLON_LABELS["response_time"])
        if labeled_p1:
            _add(field_values, "response_time", labeled_p1, document, labeled_p1, "extracted")
        labeled_sla = _search_labeled_value(text, COLON_LABELS["sla_uptime"])
        if labeled_sla:
            percent = _parse_percent(labeled_sla)
            if percent is not None:
                _add(field_values, "sla_uptime", percent, document, labeled_sla, "extracted")

    def fact_for(field: str) -> ExtractedFact:
        values = field_values.get(field, [])
        usable = [item for item in values if item[0] not in (None, "")]
        if not usable:
            evidence = [item[1] for item in values]
            return ExtractedFact(status="missing", notes=f"{field} was not found in uploaded documents.", evidence=evidence)
        unique: list[Any] = []
        statuses: list[str] = []
        for value, _, status in usable:
            if value not in unique:
                unique.append(value)
            statuses.append(status)
        evidence = [item[1] for item in usable]
        numeric_fields = {"annual_license_usd", "implementation_fee_usd", "annual_support_usd", "three_year_tco_usd", "sla_uptime"}
        if len(unique) > 1 and field in numeric_fields:
            return ExtractedFact(value=unique, status="conflict", evidence=evidence, notes=f"Conflicting values found for {field}: {unique}")
        status = "extracted"
        if "found_unverified" in statuses and "extracted" not in statuses:
            status = "found_unverified"
        elif "found_unverified" in statuses and field in {"saml_sso", "iso27001", "certifications", "sla_uptime", "rto_hours", "rpo_hours"}:
            status = "found_unverified"
        return ExtractedFact(value=unique[0], status=status, evidence=evidence)

    vendor_name = fact_for("vendor_name")
    technical = fact_for("technical_capabilities")
    solution = fact_for("proposed_solution")
    sla_uptime = fact_for("sla_uptime")
    support_hours = fact_for("support_hours")
    response_time = fact_for("response_time")
    timeline = fact_for("implementation_weeks")
    support_model = fact_for("support_model")
    certifications = fact_for("certifications")
    iso = fact_for("iso27001")
    terms = fact_for("contractual_terms")
    saml = fact_for("saml_sso")
    rto = fact_for("rto_hours")
    rpo = fact_for("rpo_hours")

    pricing_fields = {
        "annual_license_usd": fact_for("annual_license_usd"),
        "implementation_fee_usd": fact_for("implementation_fee_usd"),
        "annual_support_usd": fact_for("annual_support_usd"),
        "three_year_tco_usd": fact_for("three_year_tco_usd"),
    }
    missing_pricing = [name for name, fact in pricing_fields.items() if fact.status == "missing"]
    pricing_status = "extracted"
    if any(fact.status == "conflict" for fact in pricing_fields.values()):
        pricing_status = "conflict"
    elif any(fact.status == "found_unverified" for fact in pricing_fields.values()):
        pricing_status = "found_unverified"
    elif missing_pricing:
        pricing_status = "missing" if len(missing_pricing) == 4 else "extracted"

    tco = pricing_fields["three_year_tco_usd"].value
    assumptions: list[str] = []
    if tco is None and all(
        isinstance(pricing_fields[key].value, (int, float))
        for key in ("annual_license_usd", "implementation_fee_usd", "annual_support_usd")
    ):
        tco = (
            float(pricing_fields["annual_license_usd"].value) * 3
            + float(pricing_fields["implementation_fee_usd"].value)
            + float(pricing_fields["annual_support_usd"].value) * 3
        )
        assumptions.append(
            "3-year TCO was calculated from extracted license, implementation, and support fees; it was not stated as a single figure."
        )
        pricing_fields["three_year_tco_usd"] = ExtractedFact(
            value=tco,
            status="assumed",
            evidence=pricing_fields["annual_license_usd"].evidence,
            notes=assumptions[-1],
        )

    pricing_value = {key: fact.model_dump() for key, fact in pricing_fields.items()}
    pricing_value["currency"] = "USD"
    pricing_evidence: list[EvidenceRef] = []
    for fact in pricing_fields.values():
        pricing_evidence.extend(fact.evidence)

    sla_value = {
        "uptime_percent": sla_uptime.value if sla_uptime.status != "missing" else None,
        "uptime_contractual": sla_uptime.status == "extracted",
        "support_hours": support_hours.value if support_hours.status != "missing" else None,
        "priority_1_response": response_time.value if response_time.status != "missing" else None,
        "priority_1_response_hours": _parse_hours(str(response_time.value)) if response_time.value else None,
    }
    if sla_uptime.status == "conflict" or support_hours.status == "conflict":
        sla_status = "conflict"
    elif sla_uptime.status == "found_unverified":
        sla_status = "found_unverified"
    elif sla_uptime.status == "missing" and support_hours.status == "missing":
        sla_status = "missing"
    else:
        sla_status = "extracted"

    missing_information = []
    for label, fact in [
        ("vendor name", vendor_name),
        ("technical capabilities", technical),
        ("proposed solution", solution),
        ("SLA uptime", sla_uptime),
        ("support hours", support_hours),
        ("implementation timeline", timeline),
        ("support model", support_model),
        ("certifications", certifications),
        ("contractual terms", terms),
        ("P1 response", response_time),
    ]:
        if fact.status == "missing":
            missing_information.append(label)
    missing_information.extend(missing_pricing)
    if saml.status == "missing" and any("saml" in (doc.get("full_text") or "").lower() for doc in documents):
        missing_information.append("SAML SSO")
    if rto.status == "missing" and any(re.search(r"\brto\b", (doc.get("full_text") or ""), re.I) for doc in documents):
        missing_information.append("RTO")
    if rpo.status == "missing" and any(re.search(r"\brpo\b", (doc.get("full_text") or ""), re.I) for doc in documents):
        missing_information.append("RPO")

    if iso.status == "missing" and certifications.status != "missing":
        iso_text = str(certifications.value).lower()
        iso = ExtractedFact(
            value="yes" if "27001" in iso_text and "not" not in iso_text else "unknown",
            status="found_unverified" if "pending" in iso_text or "not supplied" in iso_text else ("extracted" if "27001" in iso_text else "missing"),
            evidence=certifications.evidence,
        )

    return {
        "vendor_id": vendor_id,
        "vendor_name": vendor_name.model_dump(),
        "technical_capabilities": technical.model_dump(),
        "proposed_solution": solution.model_dump(),
        "pricing": ExtractedFact(
            value=pricing_value,
            status=pricing_status,
            evidence=pricing_evidence,
            notes=("Missing pricing fields: " + ", ".join(missing_pricing)) if missing_pricing else None,
        ).model_dump(),
        "sla_commitments": ExtractedFact(
            value=sla_value,
            status=sla_status,
            evidence=sla_uptime.evidence + support_hours.evidence + response_time.evidence,
        ).model_dump(),
        "sla_uptime": sla_uptime.model_dump(),
        "support_hours": support_hours.model_dump(),
        "implementation_timeline": timeline.model_dump(),
        "support_model": support_model.model_dump(),
        "certifications": ExtractedFact(
            value={"raw": certifications.value, "iso27001": iso.value},
            status=certifications.status if certifications.status != "missing" else iso.status,
            evidence=certifications.evidence or iso.evidence,
        ).model_dump(),
        "contractual_terms": terms.model_dump(),
        "annual_license_usd": pricing_fields["annual_license_usd"].model_dump(),
        "implementation_fee_usd": pricing_fields["implementation_fee_usd"].model_dump(),
        "annual_support_usd": pricing_fields["annual_support_usd"].model_dump(),
        "three_year_tco_usd": pricing_fields["three_year_tco_usd"].model_dump(),
        "saml_sso": saml.model_dump(),
        "rto_hours": rto.model_dump(),
        "rpo_hours": rpo.model_dump(),
        "p1_response_time": response_time.model_dump(),
        "missing_information": missing_information,
        "assumptions": assumptions,
        "source_documents": source_documents,
        "injection_signals": sorted(set(injection_signals)),
        "pages": combined_pages,
    }
