from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_evaluation_id: ContextVar[str | None] = ContextVar("llm_evaluation_id", default=None)
_tool_name: ContextVar[str | None] = ContextVar("llm_tool_name", default=None)
_provider_records: ContextVar[int] = ContextVar("llm_provider_records", default=0)


def current_evaluation_id() -> str | None:
    return _evaluation_id.get()


def current_tool_name() -> str | None:
    return _tool_name.get()


def provider_record_count() -> int:
    return _provider_records.get()


def mark_provider_record() -> None:
    _provider_records.set(_provider_records.get() + 1)


@contextmanager
def llm_operation_context(
    evaluation_id: str | None = None,
    tool_name: str | None = None,
) -> Iterator[None]:
    eval_token = _evaluation_id.set(evaluation_id if evaluation_id is not None else _evaluation_id.get())
    tool_token = _tool_name.set(tool_name if tool_name is not None else _tool_name.get())
    count_token = _provider_records.set(0)
    try:
        yield
    finally:
        _provider_records.reset(count_token)
        _tool_name.reset(tool_token)
        _evaluation_id.reset(eval_token)
