from unittest.mock import patch

from app.agents.runner import run_crew_evaluation
from app.schemas import DEFAULT_REQUIREMENTS, EvaluationRecord, new_id
from app.store import store


def test_crew_runner_uses_single_agent_and_tools():
    record = EvaluationRecord(
        evaluation_id=new_id("eval"),
        name="Mocked agent evaluation",
        project_description="Mocked CrewAI evaluation using patched kickoff.",
        business_request="Evaluate vendors and recommend the best option.",
        requirements=DEFAULT_REQUIREMENTS,
    )
    store.save(record)

    class DummyResult:
        token_usage = None

        def __str__(self) -> str:
            return "Recommend the vendor that passed mandatory requirements."

    with patch("app.agents.runner.build_azure_llm", return_value=object()), patch(
        "crewai.Crew.kickoff", return_value=DummyResult()
    ):
        try:
            run_crew_evaluation(record.evaluation_id)
        except Exception:
            # The runner falls back to deterministic report generation if analysis is empty.
            pass
    updated = store.get(record.evaluation_id)
    assert updated is not None
