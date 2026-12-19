from __future__ import annotations

from fastapi.testclient import TestClient


def authenticate(client: TestClient, username: str = "test-admin", password: str = "test-admin-password-not-for-production") -> TestClient:
    csrf = client.get("/api/v1/auth/csrf")
    token = csrf.json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )
    if response.status_code != 200:
        raise AssertionError(f"Test login failed: {response.status_code} {response.text}")

    if getattr(client, "_abda_wrapped", False):
        return client

    original = client.request

    def wrapped(method, url, **kwargs):
        headers = dict(kwargs.get("headers") or {})
        csrf_token = client.cookies.get("abda_csrf")
        if csrf_token and str(method).upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("X-CSRF-Token", csrf_token)
        kwargs["headers"] = headers
        return original(method, url, **kwargs)

    client.request = wrapped  # type: ignore[method-assign]
    client._abda_wrapped = True  # type: ignore[attr-defined]
    return client
