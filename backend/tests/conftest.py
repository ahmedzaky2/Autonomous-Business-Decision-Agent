from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ["MOCK_LLM"] = "true"
os.environ["DATA_DIR"] = str(Path(__file__).resolve().parents[2] / "data" / "test")
os.environ["AZURE_OPENAI_ENDPOINT"] = ""
os.environ["AZURE_OPENAI_API_KEY"] = ""
os.environ["ADMIN_USERNAME"] = "test-admin"
os.environ["ADMIN_PASSWORD"] = "test-admin-password-not-for-production"
os.environ["AUTH_SECRET_KEY"] = "test-auth-secret-key-not-for-production"
os.environ["APP_ENV"] = "development"


@pytest.fixture(autouse=True)
def _reset_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ADMIN_USERNAME", "test-admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password-not-for-production")
    monkeypatch.setenv("AUTH_SECRET_KEY", "test-auth-secret-key-not-for-production")
    monkeypatch.setenv("APP_ENV", "development")
    from app.auth import initialize_auth, reset_auth_state
    from app.config import get_settings

    get_settings.cache_clear()
    reset_auth_state()
    initialize_auth()
    from fastapi.testclient import TestClient
    from auth_helpers import authenticate

    for module in list(sys.modules.values()):
        client = getattr(module, "client", None)
        if isinstance(client, TestClient):
            client.cookies.clear()
            authenticate(client)
    yield
    reset_auth_state()
    get_settings.cache_clear()
