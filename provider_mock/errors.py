"""Contract-shaped errors: every error body is {code, message, requestId}."""

from fastapi import Request
from fastapi.responses import JSONResponse


class ProviderError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


def bad_request(message: str) -> ProviderError:
    return ProviderError(400, "BAD_REQUEST", message)


def not_found() -> ProviderError:
    return ProviderError(
        404, "NOT_FOUND", "No visible record exists for the supplied identifier at lookup time."
    )


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "request-unknown"))


def error_response(
    request: Request, status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    rid = request_id(request)
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "requestId": rid},
        headers={**(headers or {}), "X-Request-Id": rid},
    )
