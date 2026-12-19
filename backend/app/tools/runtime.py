from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable

from app.config import get_settings
from app.events import Timer, emit
from app.store import store

_call_state: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


class ToolExecutionError(RuntimeError):
    pass


def reset_tool_state(evaluation_id: str) -> None:
    with _lock:
        _call_state[evaluation_id] = {"count": 0, "cache": {}}


def _state(evaluation_id: str) -> dict[str, Any]:
    with _lock:
        return _call_state.setdefault(evaluation_id, {"count": 0, "cache": {}})


def execute_tool(
    evaluation_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    func: Callable[[], Any],
    source: str = "tool",
    timeout: int | None = None,
) -> Any:
    settings = get_settings()
    record = store.get(evaluation_id)
    if record and record.scenario_flags.get("fail_tool") == tool_name:
        emit(
            evaluation_id,
            "tool_failed",
            f"Injected failure for {tool_name}.",
            tool_name=tool_name,
            status="failed",
            source=source,
        )
        raise ToolExecutionError(f"Tool {tool_name} failed due to injected scenario fault.")

    state = _state(evaluation_id)
    cache_key = json.dumps({"tool": tool_name, "arguments": arguments}, sort_keys=True, default=str)
    if cache_key in state["cache"]:
        cached = state["cache"][cache_key]
        emit(
            evaluation_id,
            "status",
            f"Skipped repeated call to {tool_name} with identical arguments.",
            tool_name=tool_name,
            tool_input_summary=arguments,
            tool_output_summary="Returned cached result; no new information was available.",
            source="system",
        )
        return cached

    if state["count"] >= settings.max_tool_calls:
        raise ToolExecutionError(
            f"Maximum tool calls ({settings.max_tool_calls}) reached. Execution stopped."
        )

    state["count"] += 1
    emit(
        evaluation_id,
        "tool_started",
        f"Executing {tool_name}.",
        tool_name=tool_name,
        tool_input_summary=arguments,
        status="running",
        source=source,
    )
    timer = Timer()
    timeout = timeout or settings.tool_timeout_seconds
    if record and record.scenario_flags.get("timeout_tool") == tool_name:
        timeout = 1

        def _slow() -> Any:
            time.sleep(2)
            return func()

        runner = _slow
    else:
        runner = func

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(runner)
            result = future.result(timeout=timeout)
    except FutureTimeout as exc:
        emit(
            evaluation_id,
            "tool_failed",
            f"{tool_name} timed out after {timeout}s.",
            tool_name=tool_name,
            duration_ms=timer.ms,
            status="timeout",
            source=source,
        )
        raise ToolExecutionError(f"{tool_name} timed out") from exc
    except Exception as exc:
        emit(
            evaluation_id,
            "tool_failed",
            f"{tool_name} failed: {exc}",
            tool_name=tool_name,
            duration_ms=timer.ms,
            status="failed",
            source=source,
        )
        raise

    serialized = result
    if hasattr(result, "model_dump"):
        serialized = result.model_dump()
    state["cache"][cache_key] = serialized
    emit(
        evaluation_id,
        "tool_finished",
        f"{tool_name} completed.",
        tool_name=tool_name,
        tool_input_summary=arguments,
        tool_output_summary=json.dumps(serialized, default=str)[:500],
        duration_ms=timer.ms,
        status="completed",
        source=source,
    )
    return serialized
