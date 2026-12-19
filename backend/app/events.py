from __future__ import annotations

import time
from typing import Any

from app.runtime import append_runtime_event
from app.schemas import ExecutionEvent
from app.security import summarize_for_log


def emit(
    evaluation_id: str,
    event_type: str,
    message: str,
    *,
    status: str | None = None,
    tool_name: str | None = None,
    tool_input_summary: dict[str, Any] | None = None,
    tool_output_summary: str | None = None,
    duration_ms: int | None = None,
    retry_attempt: int | None = None,
    source: str = "system",
    details: dict[str, Any] | None = None,
) -> ExecutionEvent:
    event = ExecutionEvent(
        evaluation_id=evaluation_id,
        event_type=event_type,  # type: ignore[arg-type]
        status=status,
        message=message,
        tool_name=tool_name,
        tool_input_summary=tool_input_summary,
        tool_output_summary=summarize_for_log(tool_output_summary) if tool_output_summary else None,
        duration_ms=duration_ms,
        retry_attempt=retry_attempt,
        source=source,  # type: ignore[arg-type]
        details=details or {},
    )
    return append_runtime_event(evaluation_id, event)


class Timer:
    def __init__(self) -> None:
        self.started = time.perf_counter()

    @property
    def ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)
