from __future__ import annotations

from typing import Any

from app.store import store
from app.tasks.store import execution_store


def get_runtime_record(scope_id: str) -> Any | None:
    record = store.get(scope_id)
    if record is not None:
        return record
    return execution_store.get(scope_id)


def update_runtime_record(scope_id: str, mutator) -> Any:
    if store.get(scope_id) is not None:
        return store.update(scope_id, mutator)
    return execution_store.update(scope_id, mutator)


def append_runtime_event(scope_id: str, event) -> Any:
    if store.get(scope_id) is not None:
        return store.append_event(scope_id, event)
    return execution_store.append_event(scope_id, event)


def subscribe_runtime(scope_id: str, listener: Any) -> None:
    if store.get(scope_id) is not None:
        store.subscribe(scope_id, listener)
        return
    execution_store.subscribe(scope_id, listener)


def unsubscribe_runtime(scope_id: str, listener: Any) -> None:
    store.unsubscribe(scope_id, listener)
    execution_store.unsubscribe(scope_id, listener)
