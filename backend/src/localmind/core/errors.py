import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from localmind.providers.base import (
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)

logger = logging.getLogger(__name__)


class AppError(Exception):
    """An error with a stable machine-readable code, rendered as the standard error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        retryable: bool = False,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        # Optional machine-readable context, e.g. the existing document for a duplicate.
        self.details = details


def provider_error_to_app_error(exc: ProviderError) -> AppError:
    if isinstance(exc, ProviderUnavailable):
        return AppError(
            "ai_runtime_unavailable",
            "The AI runtime is not reachable. Make sure Ollama is running.",
            status_code=503,
            retryable=True,
        )
    if isinstance(exc, ModelNotFound):
        return AppError(
            "model_not_found",
            f"Model '{exc.model}' is not installed in the AI runtime.",
            status_code=404,
        )
    return AppError(
        "generation_failed",
        "The AI runtime returned an error.",
        status_code=502,
        retryable=True,
    )


def error_body(err: AppError) -> dict[str, object]:
    body: dict[str, object] = {
        "code": err.code,
        "message": err.message,
        "retryable": err.retryable,
    }
    if err.details is not None:
        body["details"] = err.details
    return {"error": body}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_body(exc))

    @app.exception_handler(ProviderError)
    async def _provider_error(_: Request, exc: ProviderError) -> JSONResponse:
        logger.warning("AI provider error: %s", type(exc).__name__)
        err = provider_error_to_app_error(exc)
        return JSONResponse(status_code=err.status_code, content=error_body(err))
