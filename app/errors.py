"""One error shape for the application API: {"error": {code, message, fields?}, "request_id"}."""

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}
        self.headers = headers or {}


def plain_message(error: Any) -> str:
    """A validation error as a user can act on it: no regexes, no "Value error," prefix.
    `error` is one entry of pydantic's `errors()`."""
    kind, context = error.get("type"), error.get("ctx") or {}
    if kind == "value_error" and "error" in context:
        return str(context["error"])  # our own ValueError text, already written for users
    if kind == "string_pattern_mismatch":
        if str(context.get("pattern", "")).endswith(r"\.[0-9]{2}$"):  # money amounts
            return "Enter an amount in USD with two decimals, for example 2500.00."
        return "This value is not in the expected format."
    return str(error["msg"])


def not_found(what: str = "Resource") -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} not found.")


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "request-unknown"))


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    *,
    fields: list[dict[str, str]] | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields is not None:
        error["fields"] = fields
    return JSONResponse(
        status_code=status,
        content={"error": error, "request_id": request_id(request), **(extra or {})},
        headers=headers,
    )
