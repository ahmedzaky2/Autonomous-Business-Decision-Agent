from __future__ import annotations

import logging
import threading

from app.agents.mock_runner import run_mock_evaluation
from app.agents.runner import run_crew_evaluation
from app.config import get_settings
from app.events import emit
from app.schemas import utc_now
from app.store import store
from app.workflow.baseline import run_workflow_evaluation

logger = logging.getLogger(__name__)
_jobs: dict[str, threading.Thread] = {}


def start_evaluation_job(evaluation_id: str, engine: str) -> None:
    thread = threading.Thread(
        target=_run_job,
        args=(evaluation_id, engine),
        daemon=True,
        name=f"eval-{evaluation_id}",
    )
    _jobs[evaluation_id] = thread
    thread.start()


def _run_job(evaluation_id: str, engine: str) -> None:
    settings = get_settings()
    record = store.get(evaluation_id)
    if record is None:
        return
    store.save_fields(
        evaluation_id,
        status="running",
        started_at=utc_now(),
        engine=engine,
        error=None,
    )
    try:
        if engine == "workflow":
            run_workflow_evaluation(evaluation_id)
        elif engine == "mock" or settings.mock_llm:
            run_mock_evaluation(evaluation_id)
        else:
            run_crew_evaluation(evaluation_id)
    except Exception as exc:
        logger.exception("Evaluation job failed")
        record = store.get(evaluation_id)
        if record:
            store.save_fields(
                evaluation_id,
                status="failed",
                error=str(exc),
                completed_at=utc_now(),
            )
        emit(
            evaluation_id,
            "run_failed",
            f"Evaluation failed: {exc}",
            status="failed",
            source="system",
        )
    finally:
        _jobs.pop(evaluation_id, None)
