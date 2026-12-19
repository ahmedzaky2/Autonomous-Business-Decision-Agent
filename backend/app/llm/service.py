from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.llm.errors import InvalidModelOutputError, ModelInvocationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
HttpPost = Callable[..., Any]


class TokenUsage(BaseModel):
    available: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    note: str | None = None


class LLMStructuredResult(BaseModel):
    data: dict[str, Any]
    usage: TokenUsage
    deployment: str
    api_style: str
    attempts: int
    purpose: str = ""
    latency_ms: int | None = None
    retry_count: int | None = None
    success: bool = True
    estimated_cost: dict[str, Any] | None = None


class AzureLLMService:
    """Central Azure OpenAI client for tool-level structured reasoning.

    CrewAI orchestration continues to use `app.agents.llm.build_azure_llm`.
    This service is the only place LLM-powered tools should call Azure.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        http_post: HttpPost | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._http_post = http_post or self._default_post
        self._sleep = sleep or time.sleep

    def complete_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        purpose: str,
    ) -> tuple[T, LLMStructuredResult]:
        started = time.perf_counter()
        last_usage = TokenUsage(available=False, note="Token usage was not returned for this operation.")
        attempts = 0
        try:
            if self.settings.mock_llm:
                raise ModelInvocationError("MOCK_LLM=true; Azure OpenAI tool calls are disabled.")
            missing = self.settings.missing_azure_fields()
            if missing:
                raise ModelInvocationError(
                    "Azure OpenAI configuration is incomplete. Missing: " + ", ".join(missing)
                )

            last_invalid: InvalidModelOutputError | None = None
            max_attempts = max(1, self.settings.llm_max_retries + 1)
            while attempts < max_attempts:
                attempts += 1
                try:
                    payload, usage = self._invoke(system_prompt, user_prompt, purpose=purpose, attempt=attempts)
                    last_usage = usage
                    parsed = self._parse_structured(payload, schema)
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    result = LLMStructuredResult(
                        data=parsed.model_dump(),
                        usage=usage,
                        deployment=self.settings.tool_deployment_name,
                        api_style=self.settings.api_style,
                        attempts=attempts,
                        purpose=purpose,
                        latency_ms=latency_ms,
                        retry_count=max(0, attempts - 1),
                        success=True,
                    )
                    logger.info(
                        "LLM structured call succeeded purpose=%s deployment=%s attempts=%s tokens_available=%s latency_ms=%s",
                        purpose,
                        self.settings.tool_deployment_name,
                        attempts,
                        usage.available,
                        latency_ms,
                    )
                    self._persist_operation(result, success=True)
                    return parsed, result
                except InvalidModelOutputError as exc:
                    last_invalid = exc
                    logger.warning(
                        "LLM returned invalid structured output purpose=%s attempt=%s/%s",
                        purpose,
                        attempts,
                        max_attempts,
                    )
                    if attempts >= max_attempts:
                        break
                    self._sleep(self.settings.llm_retry_backoff_seconds)
                except ModelInvocationError as exc:
                    logger.warning(
                        "LLM invocation failed purpose=%s attempt=%s/%s retryable=%s status=%s",
                        purpose,
                        attempts,
                        max_attempts,
                        exc.retryable,
                        exc.status_code,
                    )
                    if not exc.retryable or attempts >= max_attempts:
                        raise
                    self._sleep(self.settings.llm_retry_backoff_seconds)
            raise last_invalid or InvalidModelOutputError("Model output could not be validated.")
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            failed = LLMStructuredResult(
                data={},
                usage=last_usage,
                deployment=self.settings.tool_deployment_name,
                api_style=self.settings.api_style,
                attempts=max(attempts, 1),
                purpose=purpose,
                latency_ms=latency_ms,
                retry_count=max(0, attempts - 1),
                success=False,
            )
            self._persist_operation(failed, success=False, error=str(exc))
            raise

    def _persist_operation(
        self,
        result: LLMStructuredResult,
        *,
        success: bool,
        error: str | None = None,
    ) -> None:
        from app.llm.usage import estimate_cost, record_llm_operation

        cost = estimate_cost(result.usage)
        result.estimated_cost = cost
        record_llm_operation(
            None,
            purpose=result.purpose,
            usage=result.usage,
            request_count=result.attempts,
            method="llm",
            deployment=result.deployment,
            latency_ms=result.latency_ms,
            retry_count=result.retry_count,
            success=success,
            error=error,
            source="provider",
        )

    def _invoke(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        purpose: str,
        attempt: int,
    ) -> tuple[dict[str, Any], TokenUsage]:
        url, body = self._request(system_prompt, user_prompt)
        headers = {
            "api-key": self.settings.azure_openai_api_key,
            "Content-Type": "application/json",
        }
        logger.info(
            "Invoking Azure OpenAI purpose=%s deployment=%s api_style=%s attempt=%s timeout=%s",
            purpose,
            self.settings.tool_deployment_name,
            self.settings.api_style,
            attempt,
            self.settings.azure_openai_timeout_seconds,
        )
        try:
            response = self._http_post(
                url,
                headers=headers,
                json=body,
                timeout=self.settings.azure_openai_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ModelInvocationError("Azure OpenAI request timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ModelInvocationError(f"Azure OpenAI request failed: {exc}", retryable=True) from exc

        status_code = getattr(response, "status_code", None)
        if status_code is None:
            raise ModelInvocationError("Azure OpenAI response was missing an HTTP status.")
        if status_code >= 400:
            retryable = status_code in RETRYABLE_STATUS
            raise ModelInvocationError(
                f"Azure OpenAI returned HTTP {status_code}.",
                status_code=status_code,
                retryable=retryable,
            )
        try:
            payload = response.json()
        except Exception as exc:
            raise InvalidModelOutputError("Azure OpenAI response was not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise InvalidModelOutputError("Azure OpenAI response JSON was not an object.")
        return payload, parse_token_usage(payload.get("usage"))

    def _request(self, system_prompt: str, user_prompt: str) -> tuple[str, dict[str, Any]]:
        endpoint = self.settings.azure_openai_endpoint.rstrip("/")
        version = self.settings.azure_openai_api_version
        deployment = self.settings.tool_deployment_name
        if self.settings.api_style == "completions":
            url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={version}"
            body: dict[str, Any] = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "max_completion_tokens": self.settings.azure_openai_max_completion_tokens,
            }
        else:
            url = f"{endpoint}/openai/responses?api-version={version}"
            body = {
                "model": deployment,
                "input": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "text": {"format": {"type": "json_object"}},
                "max_output_tokens": self.settings.azure_openai_max_completion_tokens,
            }
        if self.settings.azure_openai_temperature is not None:
            body["temperature"] = self.settings.azure_openai_temperature
        return url, body

    def _parse_structured(self, payload: dict[str, Any], schema: type[T]) -> T:
        text = extract_output_text(payload)
        data = parse_json_object(text)
        try:
            return schema.model_validate(data)
        except ValidationError as exc:
            raise InvalidModelOutputError("Model JSON did not match the required schema.") from exc

    @staticmethod
    def _default_post(url: str, **kwargs: Any) -> httpx.Response:
        return httpx.post(url, **kwargs)


def parse_token_usage(usage: Any) -> TokenUsage:
    if not isinstance(usage, dict) or not usage:
        return TokenUsage(available=False, note="Provider did not return token usage.")
    input_tokens = _optional_int(usage.get("input_tokens", usage.get("prompt_tokens")))
    output_tokens = _optional_int(usage.get("output_tokens", usage.get("completion_tokens")))
    total_tokens = _optional_int(usage.get("total_tokens"))
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    if input_tokens is None and output_tokens is None and total_tokens is None:
        return TokenUsage(available=False, note="Provider usage payload did not include token counts.")
    return TokenUsage(
        available=True,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    )


def extract_output_text(payload: dict[str, Any]) -> str:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text
    chunks: list[str] = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in {None, "message"}:
            continue
        content = item.get("content")
        if isinstance(content, str):
            chunks.append(content)
            continue
        for part in content or []:
            if isinstance(part, dict) and part.get("type") in {"output_text", "text"}:
                chunks.append(str(part.get("text") or ""))
    if chunks:
        return "".join(chunks)
    choices = payload.get("choices") or []
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str):
            return content
    raise InvalidModelOutputError("Azure OpenAI response did not contain model text.")


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise InvalidModelOutputError("Model output was not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise InvalidModelOutputError("Model output JSON must be an object.")
    return parsed


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_llm_service() -> AzureLLMService:
    return AzureLLMService()
