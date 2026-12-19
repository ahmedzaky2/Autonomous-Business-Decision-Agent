from __future__ import annotations

import logging

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def build_azure_llm(settings: Settings | None = None):
    settings = settings or get_settings()
    from crewai import LLM

    kwargs = {
        "model": f"azure/{settings.deployment_name}",
        "api_key": settings.azure_openai_api_key,
        "endpoint": settings.azure_openai_endpoint.rstrip("/"),
        "api_version": settings.azure_openai_api_version,
        "timeout": settings.azure_openai_timeout_seconds,
        "max_completion_tokens": settings.azure_openai_max_completion_tokens,
    }
    if settings.api_style == "responses":
        kwargs["api"] = "responses"
    # gpt-5.6-sol currently accepts only temperature=1. Pass it only when configured.
    if settings.azure_openai_temperature is not None:
        kwargs["temperature"] = settings.azure_openai_temperature

    logger.info(
        "Creating CrewAI Azure LLM for deployment '%s' (model label '%s', api='%s').",
        settings.deployment_name,
        settings.azure_openai_model or settings.deployment_name,
        settings.api_style,
    )
    return LLM(**kwargs)
