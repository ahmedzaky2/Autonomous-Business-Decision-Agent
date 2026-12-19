from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ["MOCK_LLM"] = "true"
os.environ["DATA_DIR"] = str(Path(__file__).resolve().parents[2] / "data" / "test")
os.environ["AZURE_OPENAI_ENDPOINT"] = ""
os.environ["AZURE_OPENAI_API_KEY"] = ""


@pytest.fixture(autouse=True)
def _reset_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
