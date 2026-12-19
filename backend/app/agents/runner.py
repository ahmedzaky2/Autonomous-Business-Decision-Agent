from __future__ import annotations

import logging
import time
from typing import Any

from app.agents.llm import build_azure_llm
from app.llm.usage import merge_run_token_usage
from app.agents.prompts import AGENT_BACKSTORY, AGENT_GOAL, AGENT_ROLE, task_description
from app.config import get_settings
from app.events import emit
from app.schemas import utc_now
from app.services.analysis import generate_report_from_analysis
from app.store import store
from app.tools.crew_tools import build_tools
from app.tools.runtime import reset_tool_state

logger = logging.getLogger(__name__)


def _vendor_index(record) -> str:
    lines = []
    for vendor in record.vendors:
        docs = [
            f"{doc.document_id} ({doc.original_filename}, {doc.extraction_status})"
            for doc in record.documents
            if doc.vendor_id == vendor.vendor_id
        ]
        lines.append(f"- {vendor.vendor_id}: {vendor.display_name}; documents: {', '.join(docs) or 'none'}")
    return "\n".join(lines) or "No vendors uploaded."


def run_crew_evaluation(evaluation_id: str) -> dict[str, Any]:
    settings = get_settings()
    record = store.get(evaluation_id)
    if record is None:
        raise KeyError(evaluation_id)

    reset_tool_state(evaluation_id)
    emit(
        evaluation_id,
        "run_started",
        "CrewAI single-agent evaluation started.",
        status="running",
        source="system",
    )
    emit(
        evaluation_id,
        "agent_decision",
        "Agent is reviewing the business request and available tools. Tool selection is not predetermined.",
        source="agent",
        details={"max_iter": settings.crewai_max_iter, "max_tool_calls": settings.max_tool_calls},
    )

    started = time.perf_counter()
    token_usage: dict[str, Any] = {}
    raw_output = ""

    try:
        from crewai import Agent, Crew, Process, Task

        llm = build_azure_llm(settings)
        tools = build_tools(evaluation_id)
        agent = Agent(
            role=AGENT_ROLE,
            goal=AGENT_GOAL,
            backstory=AGENT_BACKSTORY,
            tools=tools,
            llm=llm,
            verbose=settings.crewai_verbose,
            allow_delegation=False,
            max_iter=settings.crewai_max_iter,
            max_execution_time=settings.crewai_max_execution_seconds,
        )
        task = Task(
            description=task_description(evaluation_id, record.business_request, _vendor_index(record)),
            expected_output=(
                "A concise evidence-based recommendation summary that names the recommended vendor, "
                "notes mandatory failures, and states that the output is decision support only."
            ),
            agent=agent,
        )
        crew = Crew(
            agents=[agent],
            tasks=[task],
            process=Process.sequential,
            verbose=settings.crewai_verbose,
        )
        import os

        os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
        result = crew.kickoff()
        raw_output = str(result)
        usage = getattr(result, "token_usage", None)
        if usage is not None:
            token_usage = usage.model_dump() if hasattr(usage, "model_dump") else dict(usage)
        emit(
            evaluation_id,
            "agent_decision",
            "Agent completed tool use and produced a recommendation summary.",
            source="agent",
            details={"output_preview": raw_output[:400]},
        )
    except Exception as exc:
        logger.exception("CrewAI execution failed")
        emit(
            evaluation_id,
            "status",
            f"CrewAI execution encountered an error: {exc}. Completing report from validated analysis if possible.",
            status="degraded",
            source="system",
        )
        record = store.get(evaluation_id) or record
        if not record.report:
            generate_report_from_analysis(record)
        record = store.get(evaluation_id) or record
        if not record.report:
            raise

    record = store.get(evaluation_id) or record
    if record.report is None:
        emit(
            evaluation_id,
            "status",
            "Agent finished without generating a report. Building the report from validated analysis.",
            source="system",
        )
        generate_report_from_analysis(record)
        record = store.get(evaluation_id) or record

    duration_ms = int((time.perf_counter() - started) * 1000)
    tool_events = [event for event in record.events if event.event_type in {"tool_started", "tool_finished", "tool_failed"}]
    metrics = {
        "engine": "crewai",
        "duration_ms": duration_ms,
        "token_usage": merge_run_token_usage(token_usage, record.analysis),
        "tool_token_usage": (record.analysis or {}).get("llm_usage"),
        "llm_metrics": (record.analysis or {}).get("llm_metrics"),
        "tool_calls": sum(1 for event in record.events if event.event_type == "tool_started"),
        "tool_errors": sum(1 for event in record.events if event.event_type == "tool_failed"),
        "tools_selected": sorted({event.tool_name for event in tool_events if event.tool_name}),
        "raw_agent_output": raw_output[:2000],
    }
    store.save_fields(
        evaluation_id,
        metrics=metrics,
        status="completed",
        completed_at=utc_now(),
        engine="crewai",
    )
    record = store.get(evaluation_id) or record
    emit(
        evaluation_id,
        "run_completed",
        "Evaluation completed.",
        status="completed",
        duration_ms=duration_ms,
        source="system",
        details=record.metrics,
    )
    return record.report.model_dump() if record.report else {}
