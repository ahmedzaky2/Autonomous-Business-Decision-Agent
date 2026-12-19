from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas import ExecutionEvent, utc_now
from app.tasks.models import TaskDefinition, TaskExecutionRecord


class TaskDefinitionStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @property
    def root(self) -> Path:
        path = get_settings().data_dir / "task_definitions"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _path(self, task_id: str) -> Path:
        return self.root / f"{task_id}.json"

    def _version_path(self, task_id: str, version: str) -> Path:
        folder = self.root / task_id
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{version}.json"

    def list(self) -> list[TaskDefinition]:
        with self._lock:
            records = []
            for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                records.append(TaskDefinition.model_validate_json(path.read_text(encoding="utf-8")))
            return records

    def get(self, task_id: str, version: str | None = None) -> TaskDefinition | None:
        with self._lock:
            if version:
                path = self._version_path(task_id, version)
                if path.exists():
                    return TaskDefinition.model_validate_json(path.read_text(encoding="utf-8"))
            path = self._path(task_id)
            if not path.exists():
                return None
            return TaskDefinition.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, record: TaskDefinition) -> TaskDefinition:
        record.updated_at = utc_now()
        with self._lock:
            payload = record.model_dump_json(indent=2)
            self._path(record.task_id).write_text(payload, encoding="utf-8")
            self._version_path(record.task_id, record.version).write_text(payload, encoding="utf-8")
        return record


class TaskExecutionStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[Any]] = {}

    @property
    def root(self) -> Path:
        path = get_settings().data_dir / "task_executions"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _path(self, execution_id: str) -> Path:
        return self.root / f"{execution_id}.json"

    def list(self) -> list[TaskExecutionRecord]:
        with self._lock:
            records = []
            for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                records.append(TaskExecutionRecord.model_validate_json(path.read_text(encoding="utf-8")))
            return records

    def get(self, execution_id: str) -> TaskExecutionRecord | None:
        path = self._path(execution_id)
        with self._lock:
            if not path.exists():
                return None
            return TaskExecutionRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, record: TaskExecutionRecord) -> TaskExecutionRecord:
        record.updated_at = utc_now()
        path = self._path(record.execution_id)
        with self._lock:
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return record

    def save_fields(self, execution_id: str, **fields: Any) -> TaskExecutionRecord:
        def _mutate(record: TaskExecutionRecord) -> None:
            for key, value in fields.items():
                setattr(record, key, value)

        return self.update(execution_id, _mutate)

    def update(self, execution_id: str, mutator) -> TaskExecutionRecord:
        with self._lock:
            path = self._path(execution_id)
            if not path.exists():
                raise KeyError(execution_id)
            record = TaskExecutionRecord.model_validate_json(path.read_text(encoding="utf-8"))
            mutator(record)
            record.updated_at = utc_now()
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            return record

    def append_event(self, execution_id: str, event: ExecutionEvent) -> ExecutionEvent:
        with self._lock:
            path = self._path(execution_id)
            if not path.exists():
                raise KeyError(execution_id)
            record = TaskExecutionRecord.model_validate_json(path.read_text(encoding="utf-8"))
            record.events.append(event)
            record.updated_at = utc_now()
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            subscribers = list(self._subscribers.get(execution_id, []))
        for queue in subscribers:
            queue.put(event)
        return event

    def subscribe(self, execution_id: str, queue: Any) -> None:
        with self._lock:
            self._subscribers.setdefault(execution_id, []).append(queue)

    def unsubscribe(self, execution_id: str, queue: Any) -> None:
        with self._lock:
            listeners = self._subscribers.get(execution_id, [])
            if queue in listeners:
                listeners.remove(queue)


definition_store = TaskDefinitionStore()
execution_store = TaskExecutionStore()
