from __future__ import annotations

from typing import Any

from app.llm.service import TokenUsage
from app.schemas import utc_now
from app.store import store


def record_llm_operation(
    evaluation_id: str | None,
    *,
    purpose: str,
    usage: TokenUsage | dict[str, Any] | None,
    entity_id: str | None = None,
    request_count: int = 1,
    method: str = "llm",
) -> None:
    if not evaluation_id:
        return
    payload = usage.model_dump() if isinstance(usage, TokenUsage) else dict(usage or {})
    if "available" not in payload:
        payload = TokenUsage(available=False, note="Token usage was not recorded for this operation.").model_dump()

    def _mutate(record) -> None:
        analysis = record.analysis or {}
        operations = list(analysis.get("llm_operations") or [])
        operations.append(
            {
                "purpose": purpose,
                "entity_id": entity_id,
                "method": method,
                "request_count": request_count,
                "token_usage": payload,
                "recorded_at": utc_now(),
            }
        )
        analysis["llm_operations"] = operations
        analysis["llm_usage"] = aggregate_llm_usage(operations)
        record.analysis = analysis

    try:
        store.update(evaluation_id, _mutate)
    except KeyError:
        return


def aggregate_llm_usage(operations: list[dict[str, Any]]) -> dict[str, Any]:
    if not operations:
        return TokenUsage(available=False, note="No LLM tool operations were recorded.").model_dump()
    usages = [item.get("token_usage") or {} for item in operations]
    if not all(item.get("available") for item in usages):
        return TokenUsage(
            available=False,
            note="Token usage was unavailable for one or more LLM tool operations.",
        ).model_dump() | {
            "request_count": sum(int(item.get("request_count") or 0) for item in operations),
            "operations": len(operations),
        }

    def _sum(key: str) -> int | None:
        values = [item.get(key) for item in usages]
        if any(value is None for value in values):
            return None
        return sum(int(value) for value in values)

    return {
        "available": True,
        "input_tokens": _sum("input_tokens"),
        "output_tokens": _sum("output_tokens"),
        "total_tokens": _sum("total_tokens"),
        "request_count": sum(int(item.get("request_count") or 0) for item in operations),
        "operations": len(operations),
        "note": None,
    }


def merge_run_token_usage(crew_usage: dict[str, Any] | None, analysis: dict[str, Any] | None) -> dict[str, Any]:
    tool_usage = (analysis or {}).get("llm_usage")
    crew = crew_usage or {}
    if not crew and not tool_usage:
        return {"available": False, "note": "Token usage was not returned for this run."}
    return {
        "available": bool(crew) or bool((tool_usage or {}).get("available")),
        "crewai": crew or {"available": False, "note": "CrewAI did not return token usage."},
        "tools": tool_usage
        or TokenUsage(available=False, note="No LLM tool operations were recorded.").model_dump(),
    }
