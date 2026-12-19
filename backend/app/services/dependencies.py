from __future__ import annotations

import threading
import time
from typing import Any, Callable

_lock = threading.RLock()
_inflight: dict[str, dict[str, "_Stage"]] = {}


class DependencyError(RuntimeError):
    pass


class _Stage:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.error: BaseException | None = None
        self.started_at = time.perf_counter()


DEPENDENCY_RULES = {
    "extract": [],
    "compare": ["extract"],
    "risks": ["extract"],
    "score": ["extract", "compare", "risks"],
    "evidence": ["extract"],
    "report": ["extract", "compare", "risks", "evidence"],
}


def stage_key(stage: str, entity_id: str | None = None) -> str:
    return f"{stage}:{entity_id}" if entity_id else stage


def reset_dependencies(evaluation_id: str) -> None:
    with _lock:
        _inflight.pop(evaluation_id, None)


def is_inflight(evaluation_id: str, stage: str, entity_id: str | None = None) -> bool:
    with _lock:
        return stage_key(stage, entity_id) in _inflight.get(evaluation_id, {})


def wait_for_stage(
    evaluation_id: str,
    stage: str,
    entity_id: str | None = None,
    timeout: float = 180.0,
) -> None:
    key = stage_key(stage, entity_id)
    with _lock:
        item = _inflight.get(evaluation_id, {}).get(key)
    if item is None:
        return
    if not item.event.wait(timeout):
        raise DependencyError(f"Timed out waiting for {key} on evaluation {evaluation_id}.")
    if item.error is not None:
        raise DependencyError(f"{key} failed: {item.error}") from item.error


def begin_stage(evaluation_id: str, stage: str, entity_id: str | None = None) -> bool:
    key = stage_key(stage, entity_id)
    with _lock:
        bucket = _inflight.setdefault(evaluation_id, {})
        if key in bucket:
            return False
        bucket[key] = _Stage()
        return True


def end_stage(
    evaluation_id: str,
    stage: str,
    entity_id: str | None = None,
    error: BaseException | None = None,
) -> None:
    key = stage_key(stage, entity_id)
    with _lock:
        item = _inflight.get(evaluation_id, {}).get(key)
        if item is None:
            return
        item.error = error
        item.event.set()
        _inflight.get(evaluation_id, {}).pop(key, None)
        if not _inflight.get(evaluation_id):
            _inflight.pop(evaluation_id, None)


def run_stage(
    evaluation_id: str,
    stage: str,
    producer: Callable[[], Any],
    *,
    entity_id: str | None = None,
    wait_for: list[tuple[str, str | None]] | None = None,
    timeout: float = 180.0,
) -> Any:
    """Run a stage once. Concurrent callers wait for the in-flight producer."""
    for dep_stage, dep_entity in wait_for or []:
        wait_for_stage(evaluation_id, dep_stage, dep_entity, timeout=timeout)

    key = stage_key(stage, entity_id)
    owner = False
    with _lock:
        bucket = _inflight.setdefault(evaluation_id, {})
        existing = bucket.get(key)
        if existing is None:
            existing = _Stage()
            bucket[key] = existing
            owner = True
    if not owner:
        wait_for_stage(evaluation_id, stage, entity_id, timeout=timeout)
        return None
    try:
        result = producer()
        existing.event.set()
        return result
    except BaseException as exc:
        existing.error = exc
        existing.event.set()
        raise
    finally:
        with _lock:
            bucket = _inflight.get(evaluation_id, {})
            current = bucket.get(key)
            if current is existing:
                bucket.pop(key, None)
            if not bucket:
                _inflight.pop(evaluation_id, None)
