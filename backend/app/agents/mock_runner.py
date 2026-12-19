from __future__ import annotations

import time
from typing import Any

from app.events import emit
from app.schemas import utc_now
from app.store import store
from app.workflow.baseline import run_workflow_evaluation


def run_mock_evaluation(evaluation_id: str) -> dict[str, Any]:
    """Deterministic stand-in used when Azure is unavailable. Uses the same tools and report schema."""
    emit(
        evaluation_id,
        "agent_decision",
        "Mock mode is active. The system will execute the evaluation tools without calling Azure OpenAI.",
        source="agent",
    )
    started = time.perf_counter()
    report = run_workflow_evaluation(evaluation_id)
    record = store.get(evaluation_id)
    if record:
        metrics = dict(record.metrics or {})
        metrics["engine"] = "mock"
        metrics["duration_ms"] = int((time.perf_counter() - started) * 1000)
        store.save_fields(
            evaluation_id,
            engine="mock",
            metrics=metrics,
            status="completed",
            completed_at=utc_now(),
        )
    return report
