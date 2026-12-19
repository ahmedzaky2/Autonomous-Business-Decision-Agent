from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.llm.context import current_evaluation_id, current_tool_name, mark_provider_record
from app.llm.service import TokenUsage
from app.llm.versions import prompt_version
from app.schemas import utc_now
from app.runtime import get_runtime_record, update_runtime_record


def estimate_cost(usage: TokenUsage | dict[str, Any] | None) -> dict[str, Any]:
    settings = get_settings()
    input_price = settings.azure_openai_input_usd_per_1m_tokens
    output_price = settings.azure_openai_output_usd_per_1m_tokens
    payload = usage.model_dump() if isinstance(usage, TokenUsage) else dict(usage or {})
    if input_price is None or output_price is None:
        return {
            "available": False,
            "estimated_cost_usd": None,
            "note": "Estimated cost was omitted because reliable pricing configuration is not present.",
        }
    if not payload.get("available"):
        return {
            "available": False,
            "estimated_cost_usd": None,
            "note": "Estimated cost was omitted because token usage was unavailable.",
        }
    input_tokens = payload.get("input_tokens")
    output_tokens = payload.get("output_tokens")
    if input_tokens is None or output_tokens is None:
        return {
            "available": False,
            "estimated_cost_usd": None,
            "note": "Estimated cost was omitted because input or output token counts were unavailable.",
        }
    cost = (int(input_tokens) / 1_000_000) * float(input_price) + (int(output_tokens) / 1_000_000) * float(output_price)
    return {
        "available": True,
        "estimated_cost_usd": round(cost, 8),
        "note": None,
        "input_usd_per_1m_tokens": input_price,
        "output_usd_per_1m_tokens": output_price,
    }


def record_llm_operation(
    evaluation_id: str | None,
    *,
    purpose: str,
    usage: TokenUsage | dict[str, Any] | None,
    entity_id: str | None = None,
    request_count: int = 1,
    method: str = "llm",
    tool_name: str | None = None,
    model: str | None = None,
    deployment: str | None = None,
    latency_ms: int | None = None,
    retry_count: int | None = None,
    success: bool | None = None,
    error: str | None = None,
    source: str = "logical",
) -> None:
    evaluation_id = evaluation_id or current_evaluation_id()
    if not evaluation_id:
        return
    payload = usage.model_dump() if isinstance(usage, TokenUsage) else dict(usage or {})
    if "available" not in payload:
        payload = TokenUsage(available=False, note="Token usage was not recorded for this operation.").model_dump()
    settings = get_settings()
    cost = estimate_cost(payload)
    operation = {
        "operation_id": f"{purpose}:{utc_now()}",
        "purpose": purpose,
        "operation_name": purpose,
        "entity_id": entity_id,
        "tool_name": tool_name or current_tool_name(),
        "method": method,
        "source": source,
        "model": model or settings.azure_openai_model or None,
        "deployment": deployment or settings.tool_deployment_name or None,
        "prompt_version": prompt_version(purpose),
        "request_count": request_count,
        "retry_count": retry_count if retry_count is not None else max(0, request_count - 1),
        "latency_ms": latency_ms,
        "success": True if success is None else success,
        "error": error,
        "token_usage": payload,
        "estimated_cost": cost,
        "recorded_at": utc_now(),
    }
    if source == "provider":
        mark_provider_record()

    def _mutate(record) -> None:
        analysis = record.analysis or {}
        operations = list(analysis.get("llm_operations") or [])
        operations.append(operation)
        analysis["llm_operations"] = operations
        analysis["llm_usage"] = aggregate_llm_usage(operations)
        analysis["llm_metrics"] = aggregate_llm_metrics(operations)
        record.analysis = analysis
        metrics = dict(record.metrics or {})
        metrics["llm_metrics"] = analysis["llm_metrics"]
        metrics["tool_token_usage"] = analysis["llm_usage"]
        record.metrics = metrics

    try:
        if get_runtime_record(evaluation_id) is None:
            return
        update_runtime_record(evaluation_id, _mutate)
    except KeyError:
        return


def record_logical_operation_if_needed(
    evaluation_id: str | None,
    *,
    purpose: str,
    usage: TokenUsage | dict[str, Any] | None,
    entity_id: str | None = None,
    request_count: int = 1,
    method: str = "llm",
) -> None:
    from app.llm.context import provider_record_count

    if provider_record_count() > 0:
        return
    record_llm_operation(
        evaluation_id,
        purpose=purpose,
        usage=usage,
        entity_id=entity_id,
        request_count=request_count,
        method=method,
        source="logical",
    )


def aggregate_llm_usage(operations: list[dict[str, Any]]) -> dict[str, Any]:
    provider_ops = [item for item in operations if item.get("source") == "provider"] or operations
    if not provider_ops:
        return TokenUsage(available=False, note="No LLM tool operations were recorded.").model_dump()
    usages = [item.get("token_usage") or {} for item in provider_ops]
    request_count = sum(int(item.get("request_count") or 0) for item in provider_ops)
    if not all(item.get("available") for item in usages):
        return TokenUsage(
            available=False,
            note="Token usage was unavailable for one or more LLM tool operations.",
        ).model_dump() | {
            "request_count": request_count,
            "operations": len(provider_ops),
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
        "request_count": request_count,
        "operations": len(provider_ops),
        "note": None,
    }


def aggregate_llm_metrics(operations: list[dict[str, Any]]) -> dict[str, Any]:
    provider_ops = [item for item in operations if item.get("source") == "provider"] or list(operations)
    by_purpose: dict[str, dict[str, Any]] = {}
    total_latency = 0
    known_latency = 0
    successes = 0
    failures = 0
    retries = 0
    costs: list[float] = []
    cost_complete = True
    for item in provider_ops:
        purpose = str(item.get("purpose") or item.get("operation_name") or "unknown")
        bucket = by_purpose.setdefault(
            purpose,
            {"operations": 0, "latency_ms": 0, "failures": 0, "retries": 0, "successes": 0},
        )
        bucket["operations"] += 1
        latency = item.get("latency_ms")
        if isinstance(latency, int):
            bucket["latency_ms"] += latency
            total_latency += latency
            known_latency += 1
        if item.get("success") is False:
            bucket["failures"] += 1
            failures += 1
        else:
            bucket["successes"] += 1
            successes += 1
        retry_count = int(item.get("retry_count") or 0)
        bucket["retries"] += retry_count
        retries += retry_count
        cost = item.get("estimated_cost") or {}
        if cost.get("available") and cost.get("estimated_cost_usd") is not None:
            costs.append(float(cost["estimated_cost_usd"]))
        else:
            cost_complete = False
    contributors = sorted(
        (
            {"purpose": purpose, **stats}
            for purpose, stats in by_purpose.items()
        ),
        key=lambda item: item.get("latency_ms") or 0,
        reverse=True,
    )
    return {
        "operations": len(provider_ops),
        "successes": successes,
        "failures": failures,
        "retries": retries,
        "latency_ms": total_latency if known_latency else None,
        "latency_contributors": contributors,
        "primary_latency_contributor": contributors[0]["purpose"] if contributors else None,
        "token_usage": aggregate_llm_usage(operations),
        "estimated_cost": {
            "available": bool(costs) and cost_complete,
            "estimated_cost_usd": round(sum(costs), 8) if costs and cost_complete else None,
            "note": None
            if costs and cost_complete
            else "Estimated cost was omitted because pricing or token usage was incomplete.",
        },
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
        "metrics": (analysis or {}).get("llm_metrics"),
    }
