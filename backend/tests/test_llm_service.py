from __future__ import annotations

import logging

import pytest

from app.config import Settings
from app.extraction.schemas import LLMExtractionPayload
from app.llm.errors import InvalidModelOutputError, ModelInvocationError
from app.llm.service import AzureLLMService, parse_token_usage


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text or ""

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def _settings(**overrides) -> Settings:
    values = {
        "mock_llm": False,
        "azure_openai_endpoint": "https://example.openai.azure.com/",
        "azure_openai_api_key": "secret-key-value",
        "azure_openai_api_version": "2025-04-01-preview",
        "azure_openai_deployment_name": "orch-deploy",
        "azure_openai_tool_deployment_name": "tool-deploy",
        "azure_openai_api_style": "responses",
        "llm_max_retries": 2,
        "llm_retry_backoff_seconds": 0,
    }
    values.update(overrides)
    return Settings(**values)


def test_structured_responses_call_validates_schema_and_records_usage():
    calls = []

    def http_post(url, headers, json, timeout):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse(
            200,
            {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '{"fields":[{"name":"pricing","status":"found","value":1200,"evidence":[]}]}',
                            }
                        ],
                    }
                ],
                "usage": {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
            },
        )

    service = AzureLLMService(settings=_settings(), http_post=http_post, sleep=lambda _: None)
    parsed, meta = service.complete_structured(
        system_prompt="Extract facts.",
        user_prompt="Document text",
        schema=LLMExtractionPayload,
        purpose="document_extraction",
    )
    assert parsed.fields[0].name == "pricing"
    assert meta.usage.available is True
    assert meta.usage.total_tokens == 18
    assert meta.deployment == "tool-deploy"
    assert "tool-deploy" in calls[0]["json"]["model"]
    assert calls[0]["headers"]["api-key"] == "secret-key-value"
    assert calls[0]["json"]["input"][0]["role"] == "system"


def test_missing_token_usage_is_recorded_as_unavailable():
    usage = parse_token_usage(None)
    assert usage.available is False
    assert usage.total_tokens is None
    assert usage.input_tokens is None
    assert "did not return" in (usage.note or "")


def test_invalid_model_json_is_distinguished_from_provider_errors():
    def http_post(url, headers, json, timeout):
        return FakeResponse(200, {"output_text": "not-json", "usage": {}})

    service = AzureLLMService(settings=_settings(llm_max_retries=0), http_post=http_post, sleep=lambda _: None)
    with pytest.raises(InvalidModelOutputError):
        service.complete_structured(
            system_prompt="Extract facts.",
            user_prompt="Document text",
            schema=LLMExtractionPayload,
            purpose="document_extraction",
        )


def test_transient_http_errors_are_retried_then_succeed():
    attempts = {"count": 0}

    def http_post(url, headers, json, timeout):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return FakeResponse(429, {"error": "rate limited"})
        return FakeResponse(
            200,
            {
                "output_text": '{"fields":[{"name":"pricing","status":"not_found","value":null}]}',
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            },
        )

    service = AzureLLMService(settings=_settings(), http_post=http_post, sleep=lambda _: None)
    parsed, meta = service.complete_structured(
        system_prompt="Extract facts.",
        user_prompt="Document text",
        schema=LLMExtractionPayload,
        purpose="document_extraction",
    )
    assert attempts["count"] == 2
    assert meta.attempts == 2
    assert parsed.fields[0].status == "not_found"
    assert meta.usage.available is True


def test_non_retryable_http_error_is_a_model_invocation_error():
    def http_post(url, headers, json, timeout):
        return FakeResponse(401, {"error": "unauthorized"})

    service = AzureLLMService(settings=_settings(llm_max_retries=2), http_post=http_post, sleep=lambda _: None)
    with pytest.raises(ModelInvocationError) as exc:
        service.complete_structured(
            system_prompt="Extract facts.",
            user_prompt="Document text",
            schema=LLMExtractionPayload,
            purpose="document_extraction",
        )
    assert exc.value.status_code == 401
    assert exc.value.retryable is False


def test_llm_logs_do_not_include_api_key_or_document_text(caplog):
    def http_post(url, headers, json, timeout):
        return FakeResponse(
            200,
            {"output_text": '{"fields":[]}', "usage": {"total_tokens": 4, "input_tokens": 2, "output_tokens": 2}},
        )

    service = AzureLLMService(settings=_settings(), http_post=http_post, sleep=lambda _: None)
    with caplog.at_level(logging.INFO):
        service.complete_structured(
            system_prompt="Extract facts.",
            user_prompt="CONFIDENTIAL DOCUMENT BODY",
            schema=LLMExtractionPayload,
            purpose="document_extraction",
        )
    joined = " ".join(record.getMessage() for record in caplog.records)
    assert "secret-key-value" not in joined
    assert "CONFIDENTIAL DOCUMENT BODY" not in joined
