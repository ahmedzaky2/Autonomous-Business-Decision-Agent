from __future__ import annotations

import time
from typing import Any

from app.events import emit
from app.schemas import utc_now
from app.tasks.services import (
    analyze_task_risks,
    compare_against_requirements,
    extract_document_information,
    generate_structured_report,
    get_task_context,
    load_definition,
    search_documents,
    verify_task_evidence,
)
from app.tasks.store import execution_store
from app.tools.runtime import execute_tool, reset_tool_state


def _tool_plan(definition) -> list[str]:
    """Choose a bounded sequence from the task's allowed tools. Order is template-specific."""
    allowed = list(definition.available_tools)
    preferred = {
        "financial_document_analysis": [
            "get_task_context",
            "search_documents",
            "extract_document_information",
            "analyze_risks",
            "verify_evidence",
            "generate_structured_report",
        ],
        "contract_review": [
            "get_task_context",
            "extract_document_information",
            "compare_against_requirements",
            "analyze_risks",
            "verify_evidence",
            "generate_structured_report",
        ],
        "technical_document_analysis": [
            "get_task_context",
            "extract_document_information",
            "compare_against_requirements",
            "verify_evidence",
            "generate_structured_report",
        ],
        "general_document_analysis": [
            "get_task_context",
            "search_documents",
            "extract_document_information",
            "verify_evidence",
            "generate_structured_report",
        ],
    }
    planned = [name for name in preferred.get(definition.task_id, preferred.get(definition.template_id or "", [])) if name in allowed]
    if planned:
        return planned
    fallback = [
        "get_task_context",
        "extract_document_information",
        "search_documents",
        "compare_against_requirements",
        "analyze_risks",
        "verify_evidence",
        "generate_structured_report",
    ]
    return [name for name in fallback if name in allowed]


def run_generic_workflow(execution_id: str, *, engine: str = "workflow") -> dict[str, Any]:
    record = execution_store.get(execution_id)
    if record is None:
        raise KeyError(execution_id)
    definition = load_definition(record)
    reset_tool_state(execution_id)
    emit(
        execution_id,
        "run_started",
        f"{definition.name} started with a bounded {engine} path.",
        status="running",
        source="workflow" if engine == "workflow" else "system",
    )
    started = time.perf_counter()
    plan = _tool_plan(definition)
    emit(
        execution_id,
        "agent_decision",
        "Selected tools from the task definition. This path does not use vendor scoring tools.",
        source="agent",
        details={"tools": plan, "task_id": definition.task_id},
    )
    record = execution_store.get(execution_id) or record
    method = "deterministic"
    report: dict[str, Any] = {}
    for tool_name in plan:
        record = execution_store.get(execution_id) or record
        if tool_name == "get_task_context":
            execute_tool(execution_id, tool_name, {"execution_id": execution_id}, lambda: get_task_context(record), source="workflow" if engine == "workflow" else "system")
        elif tool_name == "search_documents":
            query = definition.objective
            execute_tool(execution_id, tool_name, {"query": query[:80]}, lambda: search_documents(record, query), source="workflow" if engine == "workflow" else "system")
        elif tool_name == "extract_document_information":
            for document in record.documents:
                execute_tool(
                    execution_id,
                    tool_name,
                    {"document_id": document.document_id},
                    lambda d=document.document_id: extract_document_information(
                        execution_store.get(execution_id) or record, d, method=method
                    ),
                    source="workflow" if engine == "workflow" else "system",
                )
        elif tool_name == "compare_against_requirements":
            execute_tool(
                execution_id,
                tool_name,
                {"execution_id": execution_id},
                lambda: compare_against_requirements(execution_store.get(execution_id) or record),
                source="workflow" if engine == "workflow" else "system",
            )
        elif tool_name == "analyze_risks":
            execute_tool(
                execution_id,
                tool_name,
                {"execution_id": execution_id},
                lambda: analyze_task_risks(execution_store.get(execution_id) or record),
                source="workflow" if engine == "workflow" else "system",
            )
        elif tool_name == "verify_evidence":
            execute_tool(
                execution_id,
                tool_name,
                {"execution_id": execution_id},
                lambda: verify_task_evidence(execution_store.get(execution_id) or record),
                source="workflow" if engine == "workflow" else "system",
            )
        elif tool_name == "generate_structured_report":
            report = execute_tool(
                execution_id,
                tool_name,
                {"execution_id": execution_id},
                lambda: generate_structured_report(execution_store.get(execution_id) or record),
                source="workflow" if engine == "workflow" else "system",
            )

    duration_ms = int((time.perf_counter() - started) * 1000)
    record = execution_store.get(execution_id) or record
    metrics = {
        "engine": engine,
        "duration_ms": duration_ms,
        "token_usage": {"total_tokens": 0, "note": "Deterministic task workflow does not call the LLM."}
        if engine in {"workflow", "mock"}
        else (record.analysis or {}).get("llm_usage"),
        "tool_calls": sum(1 for event in record.events if event.event_type == "tool_started"),
        "tool_errors": sum(1 for event in record.events if event.event_type == "tool_failed"),
        "tools_selected": sorted({event.tool_name for event in record.events if event.tool_name}),
        "llm_metrics": (record.analysis or {}).get("llm_metrics"),
        "tool_plan": plan,
    }
    execution_store.save_fields(
        execution_id,
        metrics=metrics,
        status="completed",
        completed_at=utc_now(),
        engine=engine,
        output=record.output or (report if isinstance(report, dict) else None),
        output_validated=record.output_validated,
    )
    record = execution_store.get(execution_id) or record
    emit(
        execution_id,
        "run_completed",
        "Task execution completed.",
        status="completed",
        duration_ms=duration_ms,
        source="workflow" if engine == "workflow" else "system",
        details=record.metrics,
    )
    return record.output or {}
