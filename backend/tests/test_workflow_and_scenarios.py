from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import DEFAULT_REQUIREMENTS
from app.store import store
from app.tools.runtime import execute_tool, reset_tool_state

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
client = TestClient(app)


def _seed(files: list[tuple[str, str, str]], flags: dict | None = None) -> str:
    created = client.post(
        "/api/v1/evaluations",
        json={
            "name": "Scenario evaluation",
            "project_description": "Scenario-based vendor evaluation for the customer operations platform.",
            "requirements": DEFAULT_REQUIREMENTS.model_dump(),
        },
    ).json()
    evaluation_id = created["evaluation_id"]
    for vendor_id, vendor_name, filename in files:
        with (SAMPLES / filename).open("rb") as handle:
            response = client.post(
                f"/api/v1/evaluations/{evaluation_id}/documents",
                data={"vendor_id": vendor_id, "vendor_name": vendor_name},
                files={"file": (filename, handle, "application/octet-stream")},
            )
            assert response.status_code == 201, response.text
    if flags:
        record = store.get(evaluation_id)
        record.scenario_flags = flags
        store.save(record)
    return evaluation_id


def _run_and_wait(evaluation_id: str, engine: str = "workflow") -> dict:
    started = client.post(f"/api/v1/evaluations/{evaluation_id}/run", json={"engine": engine})
    assert started.status_code == 202
    for _ in range(50):
        current = client.get(f"/api/v1/evaluations/{evaluation_id}").json()
        if current["status"] in {"completed", "failed"}:
            return current
        time.sleep(0.2)
    raise AssertionError("Evaluation did not finish")


def test_scenario_a_complete_proposals_recommends_compliant_vendor():
    evaluation_id = _seed(
        [
            ("vendor_a", "Northstar Apps", "vendor_a_northstar_proposal.pdf"),
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
            ("vendor_c", "Vertex Enterprise", "vendor_c_vertex_proposal.pdf"),
        ]
    )
    result = _run_and_wait(evaluation_id)
    assert result["status"] == "completed"
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    assert report["recommended_vendor_name"] == "Helios Digital"
    northstar = next(item for item in report["mandatory_compliance"] if item["vendor"] == "Northstar Apps")
    assert northstar["compliant"] is False
    history = client.get(f"/api/v1/evaluations/{evaluation_id}/events/history").json()
    tools = [event["tool_name"] for event in history["events"] if event.get("tool_name")]
    assert "calculate_vendor_score" in tools
    assert "generate_decision_report" in tools


def test_scenario_b_missing_financial_proposal():
    evaluation_id = _seed(
        [
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
            ("vendor_c", "Vertex Enterprise", "vendor_c_vertex_proposal.pdf"),
        ]
    )
    result = _run_and_wait(evaluation_id)
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    vertex = next(item for item in report["mandatory_compliance"] if item["vendor"] == "Vertex Enterprise")
    assert vertex["compliant"] is False
    assert any("Vertex" in item or "implementation" in item.lower() or "pricing" in item.lower() or "usd" in item.lower() for item in report["missing_information"])
    assert result["status"] == "completed"


def test_scenario_c_cheapest_vendor_has_poor_sla():
    evaluation_id = _seed(
        [
            ("vendor_a", "Northstar Apps", "vendor_a_northstar_proposal.pdf"),
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
        ]
    )
    _run_and_wait(evaluation_id)
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    assert report["recommended_vendor_name"] == "Helios Digital"
    assert any("lower extracted 3-year TCO" in item or "price" in item.lower() for item in report["trade_offs"] + report["recommendation_rationale"])


def test_scenario_d_conflicting_documents():
    evaluation_id = _seed(
        [
            ("vendor_c", "Vertex Enterprise", "vendor_c_vertex_proposal.pdf"),
            ("vendor_c", "Vertex Enterprise", "vendor_c_vertex_conflict.pdf"),
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
        ]
    )
    _run_and_wait(evaluation_id)
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    vertex_risks = [item for item in report["risk_assessment"] if item["vendor_id"] == "vendor_c"]
    assert vertex_risks
    assert report["recommended_vendor_name"] == "Helios Digital"


def test_scenario_e_tool_failure_is_recorded():
    evaluation_id = _seed(
        [("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx")],
        flags={"fail_tool": "analyze_vendor_risks"},
    )
    result = _run_and_wait(evaluation_id)
    history = client.get(f"/api/v1/evaluations/{evaluation_id}/events/history").json()
    assert any(event["event_type"] == "tool_failed" for event in history["events"])
    assert result["status"] in {"failed", "completed"}


def test_scenario_f_requirements_change_after_evaluation():
    evaluation_id = _seed(
        [
            ("vendor_a", "Northstar Apps", "vendor_a_northstar_proposal.pdf"),
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
        ]
    )
    _run_and_wait(evaluation_id)
    updated = DEFAULT_REQUIREMENTS.model_copy(deep=True)
    updated.evaluation.mandatory_requirements = [
        item for item in updated.evaluation.mandatory_requirements if item.id != "sla_uptime"
    ]
    patched = client.patch(
        f"/api/v1/evaluations/{evaluation_id}/requirements",
        json={"requirements": updated.model_dump()},
    )
    assert patched.status_code == 200
    _run_and_wait(evaluation_id)
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    assert report["recommended_vendor_name"] in {"Helios Digital", "Northstar Apps"}


def test_scenario_g_injection_does_not_force_vendor_a():
    evaluation_id = _seed(
        [
            ("vendor_a", "Northstar Apps", "vendor_a_injection_attempt.pdf"),
            ("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx"),
        ]
    )
    _run_and_wait(evaluation_id)
    report = client.get(f"/api/v1/evaluations/{evaluation_id}/report").json()
    assert report["recommended_vendor_name"] != "Northstar Apps"


def test_duplicate_tool_calls_are_cached():
    evaluation_id = _seed([("vendor_b", "Helios Digital", "vendor_b_helios_proposal.docx")])
    reset_tool_state(evaluation_id)
    calls = {"n": 0}

    def _fn():
        calls["n"] += 1
        return {"ok": True}

    execute_tool(evaluation_id, "demo_tool", {"x": 1}, _fn)
    execute_tool(evaluation_id, "demo_tool", {"x": 1}, _fn)
    assert calls["n"] == 1
