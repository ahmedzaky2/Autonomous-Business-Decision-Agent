from __future__ import annotations

import logging
import threading
import time

from app.config import get_settings
from app.events import emit
from app.execution import start_evaluation_job
from app.schemas import utc_now
from app.store import store
from app.tasks.runner import run_crew_task, run_mock_task
from app.tasks.services import load_definition
from app.tasks.store import execution_store
from app.tasks.workflow import run_generic_workflow

logger = logging.getLogger(__name__)
_jobs: dict[str, threading.Thread] = {}


def start_task_job(execution_id: str, engine: str) -> None:
    thread = threading.Thread(target=_run_job, args=(execution_id, engine), daemon=True, name=f"task-{execution_id}")
    _jobs[execution_id] = thread
    thread.start()


def _sync_vendor_execution(execution_id: str, evaluation_id: str) -> None:
    for _ in range(240):
        evaluation = store.get(evaluation_id)
        execution = execution_store.get(execution_id)
        if evaluation is None or execution is None:
            return
        if evaluation.status in {"completed", "failed"}:
            def _mutate(current):
                current.status = evaluation.status
                current.completed_at = evaluation.completed_at or utc_now()
                current.error = evaluation.error
                current.metrics = evaluation.metrics
                current.analysis = evaluation.analysis
                current.events = evaluation.events
                if evaluation.report is not None:
                    current.raw_output = evaluation.report.model_dump()
                    current.output = evaluation.report.model_dump()
                    current.output_validated = True
                    current.validation_errors = []

            execution_store.update(execution_id, _mutate)
            return
        time.sleep(0.5)


def _run_job(execution_id: str, engine: str) -> None:
    settings = get_settings()
    record = execution_store.get(execution_id)
    if record is None:
        return
    execution_store.save_fields(execution_id, status="running", started_at=utc_now(), engine=engine, error=None)
    try:
        definition = load_definition(record)
        if definition.domain == "vendor_evaluation":
            evaluation_id = record.linked_evaluation_id
            if not evaluation_id:
                raise RuntimeError("Vendor evaluation execution is missing a linked evaluation.")
            start_evaluation_job(evaluation_id, engine)
            _sync_vendor_execution(execution_id, evaluation_id)
            return
        if engine == "workflow":
            run_generic_workflow(execution_id, engine="workflow")
        elif engine == "mock" or settings.mock_llm:
            run_mock_task(execution_id)
        else:
            run_crew_task(execution_id)
    except Exception as exc:
        logger.exception("Task execution failed")
        current = execution_store.get(execution_id)
        if current:
            execution_store.save_fields(
                execution_id,
                status="failed",
                error=str(exc),
                completed_at=utc_now(),
                errors=list(current.errors or []) + [str(exc)],
            )
        emit(execution_id, "run_failed", f"Task execution failed: {exc}", status="failed", source="system")
    finally:
        _jobs.pop(execution_id, None)
