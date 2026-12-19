from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable

from app.config import get_settings
from app.events import Timer, emit
from app.llm.context import llm_operation_context
from app.runtime import get_runtime_record

_call_state: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


class ToolExecutionError(RuntimeError):
    pass


def reset_tool_state(evaluation_id: str) -> None:
    with _lock:
        _call_state[evaluation_id] = {"count": 0, "cache": {}, "inflight": {}}


def _state(evaluation_id: str) -> dict[str, Any]:
    with _lock:
        return _call_state.setdefault(evaluation_id, {"count": 0, "cache": {}, "inflight": {}})


def execute_tool(
    evaluation_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    func: Callable[[], Any],
    source: str = "tool",
    timeout: int | None = None,
) -> Any:
    settings = get_settings()
    record = get_runtime_record(evaluation_id)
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
    waiter: threading.Event | None = None
    owner = False
    with _lock:
        state.setdefault("inflight", {})
        if cache_key in state["cache"]:
            cached = state["cache"][cache_key]
            emit_cached = True
        elif cache_key in state["inflight"]:
            cached = None
            emit_cached = False
            waiter = state["inflight"][cache_key]
        else:
            cached = None
            emit_cached = False
            if state["count"] >= settings.max_tool_calls:
                raise ToolExecutionError(
                    f"Maximum tool calls ({settings.max_tool_calls}) reached. Execution stopped."
                )
            state["count"] += 1
            waiter = threading.Event()
            state["inflight"][cache_key] = waiter
            owner = True
    if emit_cached:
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
    if waiter is not None and not owner:
        waiter.wait(timeout=timeout or settings.tool_timeout_seconds)
        with _lock:
            if cache_key in state["cache"]:
                return state["cache"][cache_key]
        raise ToolExecutionError(f"{tool_name} did not complete for a concurrent identical call.")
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
            future = pool.submit(lambda: _run_with_context(evaluation_id, tool_name, runner))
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
        _finish_inflight(state, cache_key)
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
        _finish_inflight(state, cache_key)
        raise

    serialized = result
    if hasattr(result, "model_dump"):
        serialized = result.model_dump()
    with _lock:
        state["cache"][cache_key] = serialized
    _finish_inflight(state, cache_key)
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


def _finish_inflight(state: dict[str, Any], cache_key: str) -> None:
    with _lock:
        event = (state.get("inflight") or {}).pop(cache_key, None)
    if event is not None:
        event.set()


def _run_with_context(evaluation_id: str, tool_name: str, runner: Callable[[], Any]) -> Any:
    with llm_operation_context(evaluation_id, tool_name):
        return runner()
