from __future__ import annotations

from typing import Any

from app.store import store


def _coverage(record) -> float:
    if not record.report:
        return 0.0
    checks = record.report.evidence_references
    if not checks:
        return 0.0
    return round(sum(1 for item in checks if item.verified) / len(checks), 3)


def run_benchmark(crew_evaluation_id: str, workflow_evaluation_id: str) -> dict[str, Any]:
    crew = store.get(crew_evaluation_id)
    workflow = store.get(workflow_evaluation_id)
    if crew is None or workflow is None:
        raise KeyError("Both evaluation IDs must exist.")

    def summarize(record) -> dict[str, Any]:
        report = record.report
        mandatory_detected = 0
        if report:
            mandatory_detected = sum(1 for item in report.mandatory_compliance if not item["compliant"])
        return {
            "engine": record.engine,
            "status": record.status,
            "recommended_vendor": report.recommended_vendor_name if report else None,
            "evidence_coverage": _coverage(record),
            "mandatory_failures_detected": mandatory_detected,
            "duration_ms": (record.metrics or {}).get("duration_ms"),
            "token_usage": (record.metrics or {}).get("token_usage"),
            "tool_calls": (record.metrics or {}).get("tool_calls"),
            "tool_errors": (record.metrics or {}).get("tool_errors"),
            "tools_selected": (record.metrics or {}).get("tools_selected"),
        }

    crew_summary = summarize(crew)
    workflow_summary = summarize(workflow)
    return {
        "crewai": crew_summary,
        "workflow": workflow_summary,
        "agreement": crew_summary["recommended_vendor"] == workflow_summary["recommended_vendor"],
        "notes": [
            "Both engines use the same documents, requirements, scoring logic, and report schema.",
            "The traditional workflow uses a fixed sequence and does not call the LLM.",
            "CrewAI is expected to spend tokens on tool selection and explanation.",
            "Accuracy is judged against mandatory-requirement detection and recommendation consistency, not fluency.",
        ],
    }
