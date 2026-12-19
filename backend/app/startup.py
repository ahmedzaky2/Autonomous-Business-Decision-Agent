from __future__ import annotations

import logging

import httpx

from app.auth import AuthConfigurationError, initialize_auth, validate_auth_configuration
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class ConfigurationError(RuntimeError):
    pass


def check_startup_configuration(settings: Settings | None = None) -> dict[str, object]:
    settings = settings or get_settings()
    try:
        validate_auth_configuration(settings)
        initialize_auth(settings)
    except AuthConfigurationError as exc:
        raise ConfigurationError(str(exc)) from exc
    report: dict[str, object] = {
        "mock_llm": settings.mock_llm,
        "admin_configured": True,
        "deployment_name": settings.deployment_name,
        "tool_deployment_name": settings.tool_deployment_name,
        "extraction_mode": settings.extraction_mode,
        "model_name": settings.azure_openai_model or None,
        "api_style": settings.api_style,
        "api_version": settings.azure_openai_api_version,
        "temperature": settings.azure_openai_temperature,
        "azure_ready": False,
    }

    if settings.mock_llm:
        logger.info("MOCK_LLM=true; Azure OpenAI will not be required.")
        return report

    missing = settings.missing_azure_fields()
    if missing:
        raise ConfigurationError(
            "Azure OpenAI configuration is incomplete. Missing: "
            + ", ".join(missing)
            + ". Set MOCK_LLM=true to run without Azure."
        )

    endpoint = settings.azure_openai_endpoint.rstrip("/")
    url = f"{endpoint}/openai/models?api-version={settings.azure_openai_api_version}"
    try:
        response = httpx.get(
            url,
            headers={"api-key": settings.azure_openai_api_key},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise ConfigurationError(
            f"Unable to reach Azure OpenAI endpoint '{endpoint}': {exc}"
        ) from exc

    if response.status_code in {401, 403}:
        raise ConfigurationError(
            "Azure OpenAI rejected the API key. Check AZURE_OPENAI_API_KEY."
        )
    if response.status_code >= 400:
        raise ConfigurationError(
            "Azure OpenAI startup check failed with status "
            f"{response.status_code}: {response.text[:300]}"
        )

    payload = response.json()
    model_ids = {
        item.get("id")
        for item in payload.get("data", [])
        if isinstance(item, dict)
    }
    report["azure_ready"] = True
    report["deployment_listed"] = settings.deployment_name in model_ids
    if settings.azure_openai_model and settings.azure_openai_model not in model_ids:
        logger.warning(
            "Configured AZURE_OPENAI_MODEL '%s' was not listed by the models API. "
            "The deployment name '%s' will still be used for requests.",
            settings.azure_openai_model,
            settings.deployment_name,
        )
    if settings.deployment_name not in model_ids:
        logger.warning(
            "Deployment '%s' was not listed by /openai/models. "
            "Requests will still target this deployment name.",
            settings.deployment_name,
        )

    logger.info(
        "Azure OpenAI configuration check passed for deployment '%s' using API style '%s'.",
        settings.deployment_name,
        settings.api_style,
    )
    return report
