from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.auth import expire_session_for_tests, parse_session_token
from app.config import get_settings
from app.main import app
from auth_helpers import authenticate

ROOT = Path(__file__).resolve().parents[2]


def _fresh_client() -> TestClient:
    return TestClient(app)


def _csrf(client: TestClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_successful_admin_login():
    client = _fresh_client()
    token = _csrf(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "test-admin-password-not-for-production"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["username"] == "test-admin"
    assert "password" not in payload
    assert "test-admin-password-not-for-production" not in response.text
    assert client.cookies.get("abda_session")
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "test-admin"


def test_invalid_username_and_password():
    client = _fresh_client()
    token = _csrf(client)
    bad_user = client.post(
        "/api/v1/auth/login",
        json={"username": "unknown", "password": "test-admin-password-not-for-production"},
        headers={"X-CSRF-Token": token},
    )
    assert bad_user.status_code == 401
    bad_password = client.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "wrong-password"},
        headers={"X-CSRF-Token": token},
    )
    assert bad_password.status_code == 401
    assert "password" not in bad_password.json()


def test_missing_credentials():
    client = _fresh_client()
    token = _csrf(client)
    response = client.post("/api/v1/auth/login", json={}, headers={"X-CSRF-Token": token})
    assert response.status_code == 400


def test_logout_and_protected_api():
    client = _fresh_client()
    unauthenticated = client.get("/api/v1/evaluations")
    assert unauthenticated.status_code == 401
    authenticate(client)
    allowed = client.get("/api/v1/evaluations")
    assert allowed.status_code == 200
    token = client.cookies.get("abda_csrf")
    logged_out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": token})
    assert logged_out.status_code == 200
    blocked = client.get("/api/v1/evaluations")
    assert blocked.status_code == 401


def test_expired_session():
    client = _fresh_client()
    authenticate(client)
    session_cookie = client.cookies.get("abda_session")
    parsed = parse_session_token(session_cookie, get_settings().auth_secret_key)
    assert parsed is not None
    expire_session_for_tests(parsed[0])
    expired = client.get("/api/v1/auth/me")
    assert expired.status_code == 401


def test_csrf_required_for_login_and_mutations():
    client = _fresh_client()
    missing = client.post(
        "/api/v1/auth/login",
        json={"username": "test-admin", "password": "test-admin-password-not-for-production"},
    )
    assert missing.status_code == 403
    authenticate(client)
    created = client.post(
        "/api/v1/evaluations",
        json={"name": "CSRF evaluation", "requirements": {}},
        headers={"X-CSRF-Token": "wrong-token"},
    )
    assert created.status_code == 403


def test_login_rate_limit():
    client = _fresh_client()
    token = _csrf(client)
    last = None
    for _ in range(6):
        last = client.post(
            "/api/v1/auth/login",
            json={"username": "test-admin", "password": "wrong-password"},
            headers={"X-CSRF-Token": token},
        )
    assert last is not None
    assert last.status_code == 429


def test_password_is_never_returned_and_not_hardcoded():
    client = authenticate(_fresh_client())
    me = client.get("/api/v1/auth/me")
    status = client.get("/api/v1/auth/status")
    assert "password" not in me.text.lower()
    assert "test-admin-password-not-for-production" not in status.text
    source_files = [
        ROOT / "backend" / "app" / "auth.py",
        ROOT / "backend" / "app" / "api" / "auth_routes.py",
        ROOT / "backend" / "app" / "config.py",
        ROOT / "frontend" / "src" / "pages" / "SignIn.tsx",
    ]
    for path in source_files:
        if path.exists():
            text = path.read_text(encoding="utf-8")
            assert "test-admin-password-not-for-production" not in text
            assert "CHANGE_ME_TO_A_STRONG_PASSWORD" not in text or path.name == ".env.example"


def test_sse_requires_and_accepts_authenticated_session():
    anonymous = _fresh_client()
    blocked = anonymous.get("/api/v1/evaluations/eval_missing/events")
    assert blocked.status_code == 401

    client = authenticate(_fresh_client())
    created = client.post(
        "/api/v1/evaluations",
        json={
            "name": "SSE auth evaluation",
            "project_description": "Confirm authenticated event streaming.",
            "requirements": {
                "summary": "Select a vendor",
                "business_goals": [],
                "evaluation": {
                    "criteria": [{"id": "technical", "name": "Technical", "description": "Coverage", "weight": 1, "category": "technical"}],
                    "mandatory_requirements": [],
                    "constraints": [],
                    "weights_normalized": True,
                },
            },
        },
    )
    assert created.status_code == 201
    evaluation_id = created.json()["evaluation_id"]
    history = client.get(f"/api/v1/evaluations/{evaluation_id}/events/history")
    assert history.status_code == 200
