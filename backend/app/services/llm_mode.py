from __future__ import annotations

from app.config import get_settings


def llm_analysis_enabled() -> bool:
    settings = get_settings()
    if settings.mock_llm or settings.analysis_mode == "deterministic":
        return False
    if settings.analysis_mode == "llm":
        return True
    return not settings.missing_azure_fields()
