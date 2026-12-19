from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import DEFAULT_REQUIREMENTS

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
client = TestClient(app)


def _create_eval() -> str:
    response = client.post(
        "/api/v1/evaluations",
        json={
            "name": "API evaluation",
            "project_description": "Evaluate customer operations vendors for a three-year platform.",
            "requirements": DEFAULT_REQUIREMENTS.model_dump(),
        },
    )
    assert response.status_code == 201
    return response.json()["evaluation_id"]


def test_health_and_create_evaluation():
    assert client.get("/api/v1/health").status_code == 200
    evaluation_id = _create_eval()
    listed = client.get("/api/v1/evaluations").json()
    assert listed["stats"]["total_evaluations"] >= 1
    detail = client.get(f"/api/v1/evaluations/{evaluation_id}")
    assert detail.status_code == 200


def test_upload_and_reject_invalid_file():
    evaluation_id = _create_eval()
    with (SAMPLES / "vendor_a_northstar_proposal.pdf").open("rb") as handle:
        uploaded = client.post(
            f"/api/v1/evaluations/{evaluation_id}/documents",
            data={"vendor_id": "vendor_a", "vendor_name": "Northstar Apps"},
            files={"file": ("vendor_a_northstar_proposal.pdf", handle, "application/pdf")},
        )
    assert uploaded.status_code == 201
    assert uploaded.json()["extraction_status"] == "extracted"

    rejected = client.post(
        f"/api/v1/evaluations/{evaluation_id}/documents",
        data={"vendor_id": "vendor_a"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert rejected.status_code == 400


def test_run_does_not_block_and_report_can_be_exported():
    evaluation_id = _create_eval()
    for vendor_id, filename in [
        ("vendor_a", "vendor_a_northstar_proposal.pdf"),
        ("vendor_b", "vendor_b_helios_proposal.docx"),
        ("vendor_c", "vendor_c_vertex_proposal.pdf"),
    ]:
        with (SAMPLES / filename).open("rb") as handle:
            response = client.post(
                f"/api/v1/evaluations/{evaluation_id}/documents",
                data={"vendor_id": vendor_id, "vendor_name": vendor_id},
                files={"file": (filename, handle, "application/octet-stream")},
            )
            assert response.status_code == 201

    started = client.post(f"/api/v1/evaluations/{evaluation_id}/run", json={"engine": "workflow"})
    assert started.status_code == 202

    report = None
    for _ in range(40):
        current = client.get(f"/api/v1/evaluations/{evaluation_id}").json()
        if current["status"] == "completed":
            report = client.get(f"/api/v1/evaluations/{evaluation_id}/report")
            break
        if current["status"] == "failed":
            raise AssertionError(current.get("error"))
        import time

        time.sleep(0.25)
    assert report is not None and report.status_code == 200
    payload = report.json()
    assert payload["disclaimer"]
    assert payload["recommended_vendor_name"] != "Northstar Apps"
    export = client.get(f"/api/v1/evaluations/{evaluation_id}/report/export")
    assert export.status_code == 200
    assert export.headers["content-type"] == "application/pdf"
