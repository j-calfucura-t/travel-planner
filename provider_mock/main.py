"""Provider mock application factory: `uvicorn provider_mock.main:create_app --factory`."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from provider_mock import api, control, service
from provider_mock.config import Settings
from provider_mock.db import make_engine, make_session_factory
from provider_mock.errors import ProviderError, error_response

log = logging.getLogger("provider_mock")


class RequestIdMiddleware:
    """Assigns a requestId to every request; echoed in error bodies and X-Request-Id."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = f"req-{uuid4().hex[:16]}"
        scope.setdefault("state", {})["request_id"] = rid

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-Id"] = rid
            await send(message)

        await self.app(scope, receive, send_with_id)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(service.init_db, engine, sessions, settings)
        yield
        engine.dispose()

    # No trailing-slash redirects: 307 is not a contract status, and a redirect-following
    # client would re-send a POST.
    app = FastAPI(title="Travel Provider Mock", lifespan=lifespan, redirect_slashes=False)
    app.state.settings = settings
    app.state.sessions = sessions
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(ProviderError)
    async def provider_error(request: Request, exc: ProviderError) -> JSONResponse:
        log.info("provider error %s %s: %s", exc.status, exc.code, exc.message)
        return error_response(request, exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(request, 400, "BAD_REQUEST", "Invalid request parameters or body.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response(request, 404, "NOT_FOUND", "No such route.")
        # The contract's error codes have no method-not-allowed value (see assumptions).
        return error_response(
            request, exc.status_code, "BAD_REQUEST", str(exc.detail), dict(exc.headers or {})
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Stays 500, not 503: the contract says 503 creates no booking, and a crash after
        # commit would make that false. Clients must treat this outcome as unknown.
        log.exception("unexpected error")
        return error_response(
            request,
            500,
            "PROVIDER_UNAVAILABLE",
            "Unexpected provider error; the outcome is unknown. Reconcile by clientReference.",
        )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        """Liveness + database reachability. Outside the contract (not under /v1)."""
        with sessions() as session:
            session.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(api.router)
    if settings.control_enabled:
        app.include_router(control.router)
    return app
