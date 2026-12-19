from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas import EvaluationRecord, ExecutionEvent, utc_now


class EvaluationStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[Any]] = {}

    @property
    def root(self) -> Path:
        return get_settings().data_dir / "evaluations"

    def _path(self, evaluation_id: str) -> Path:
        return self.root / f"{evaluation_id}.json"

    def list(self) -> list[EvaluationRecord]:
        with self._lock:
            records = []
            for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                records.append(EvaluationRecord.model_validate_json(path.read_text(encoding="utf-8")))
            return records

    def get(self, evaluation_id: str) -> EvaluationRecord | None:
        path = self._path(evaluation_id)
        with self._lock:
            if not path.exists():
                return None
            return EvaluationRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, record: EvaluationRecord) -> EvaluationRecord:
        record.updated_at = utc_now()
        path = self._path(record.evaluation_id)
        with self._lock:
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return record

    def save_fields(self, evaluation_id: str, **fields: Any) -> EvaluationRecord:
        """Update selected record fields without replacing concurrent analysis writes."""

        def _mutate(record: EvaluationRecord) -> None:
            for key, value in fields.items():
                setattr(record, key, value)

        return self.update(evaluation_id, _mutate)

    def update(self, evaluation_id: str, mutator) -> EvaluationRecord:
        with self._lock:
            path = self._path(evaluation_id)
            if not path.exists():
                raise KeyError(evaluation_id)
            record = EvaluationRecord.model_validate_json(path.read_text(encoding="utf-8"))
            mutator(record)
            record.updated_at = utc_now()
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            return record

    def delete(self, evaluation_id: str) -> None:
        path = self._path(evaluation_id)
        with self._lock:
            if path.exists():
                path.unlink()

    def append_event(self, evaluation_id: str, event: ExecutionEvent) -> ExecutionEvent:
        with self._lock:
            path = self._path(evaluation_id)
            if not path.exists():
                raise KeyError(evaluation_id)
            record = EvaluationRecord.model_validate_json(path.read_text(encoding="utf-8"))
            record.events.append(event)
            record.updated_at = utc_now()
            path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            subscribers = list(self._subscribers.get(evaluation_id, []))
        for queue in subscribers:
            queue.put(event)
        return event

    def subscribe(self, evaluation_id: str, queue: Any) -> None:
        with self._lock:
            self._subscribers.setdefault(evaluation_id, []).append(queue)

    def unsubscribe(self, evaluation_id: str, queue: Any) -> None:
        with self._lock:
            listeners = self._subscribers.get(evaluation_id, [])
            if queue in listeners:
                listeners.remove(queue)


store = EvaluationStore()
