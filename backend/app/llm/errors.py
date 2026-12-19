from __future__ import annotations


class LLMError(RuntimeError):
    """Base error for model invocation and structured-output handling."""


class ModelInvocationError(LLMError):
    """The model provider could not complete the request."""

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class InvalidModelOutputError(LLMError):
    """The provider responded, but the payload was not valid structured output."""
