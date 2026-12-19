from __future__ import annotations

import time
from typing import Any

from app.events import emit
from app.schemas import utc_now
from app.services.analysis import (
    analyze_vendor,
    compare_vendor,
    extract_vendor,
    generate_report_from_analysis,
    get_requirements_payload,
    score_one_vendor,
    verify_record_evidence,
)
from app.store import store
from app.tools.runtime import execute_tool, reset_tool_state


def run_workflow_evaluation(evaluation_id: str) -> dict[str, Any]:
    """Deterministic baseline using a fixed sequence and the same tools/services."""
    record = store.get(evaluation_id)
    if record is None:
        raise KeyError(evaluation_id)

    reset_tool_state(evaluation_id)
    emit(
        evaluation_id,
        "run_started",
        "Traditional workflow evaluation started with a fixed sequence.",
        status="running",
        source="workflow",
    )
    started = time.perf_counter()

    execute_tool(
        evaluation_id,
        "get_business_requirements",
        {"evaluation_id": evaluation_id},
        lambda: get_requirements_payload(record),
        source="workflow",
    )

    record = store.get(evaluation_id) or record
    for vendor in record.vendors:
        documents = [doc for doc in record.documents if doc.vendor_id == vendor.vendor_id]
        if not documents:
            emit(
                evaluation_id,
                "status",
                f"No documents found for {vendor.display_name}.",
                source="workflow",
            )
            continue
        for document in documents:
            execute_tool(
                evaluation_id,
                "extract_vendor_proposal",
                {"vendor_id": vendor.vendor_id, "document_id": document.document_id},
                lambda v=vendor.vendor_id: extract_vendor(
                    store.get(evaluation_id) or record, v, method="deterministic"
                ),
                source="workflow",
            )
        execute_tool(
            evaluation_id,
            "compare_vendor_capabilities",
            {"evaluation_id": evaluation_id, "vendor_id": vendor.vendor_id},
            lambda v=vendor.vendor_id: compare_vendor(
                store.get(evaluation_id) or record, v, method="deterministic"
            ),
            source="workflow",
        )
        execute_tool(
            evaluation_id,
            "analyze_vendor_risks",
            {"evaluation_id": evaluation_id, "vendor_id": vendor.vendor_id},
            lambda v=vendor.vendor_id: analyze_vendor(
                store.get(evaluation_id) or record, v, method="deterministic"
            ),
            source="workflow",
        )
        execute_tool(
            evaluation_id,
            "calculate_vendor_score",
            {"evaluation_id": evaluation_id, "vendor_id": vendor.vendor_id},
            lambda v=vendor.vendor_id: score_one_vendor(store.get(evaluation_id) or record, v),
            source="workflow",
        )

    execute_tool(
        evaluation_id,
        "verify_evidence",
        {"evaluation_id": evaluation_id},
        lambda: verify_record_evidence(store.get(evaluation_id) or record, method="deterministic"),
        source="workflow",
    )
    report = execute_tool(
        evaluation_id,
        "generate_decision_report",
        {"evaluation_id": evaluation_id},
        lambda: generate_report_from_analysis(store.get(evaluation_id) or record),
        source="workflow",
    )

    duration_ms = int((time.perf_counter() - started) * 1000)
    record = store.get(evaluation_id) or record
    metrics = {
        "engine": "workflow",
        "duration_ms": duration_ms,
        "token_usage": {"total_tokens": 0, "note": "Traditional workflow does not call the LLM."},
        "tool_calls": sum(1 for event in record.events if event.event_type == "tool_started"),
        "tool_errors": sum(1 for event in record.events if event.event_type == "tool_failed"),
        "tools_selected": sorted({event.tool_name for event in record.events if event.tool_name}),
        "llm_metrics": (record.analysis or {}).get("llm_metrics"),
    }
    store.save_fields(
        evaluation_id,
        metrics=metrics,
        status="completed",
        completed_at=utc_now(),
        engine="workflow",
    )
    record = store.get(evaluation_id) or record
    emit(
        evaluation_id,
        "run_completed",
        "Workflow evaluation completed.",
        status="completed",
        duration_ms=duration_ms,
        source="workflow",
        details=record.metrics,
    )
    return report if isinstance(report, dict) else record.report.model_dump()
