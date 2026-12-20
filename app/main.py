"""Application factory: `uvicorn app.main:create_app --factory`."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.assistant import api as assistant_api
from app.assistant.llm import make_llm
from app.assistant.llm.base import LLMClient
from app.assistant.mcp_server import build_mcp_server
from app.auth import api as auth_api
from app.auth.deps import require_csrf_header
from app.bookings import api as bookings_api
from app.config import Settings
from app.db import make_engine, make_session_factory
from app.documents import api as documents_api
from app.errors import AppError, error_response, plain_message
from app.events import api as events_api
from app.itinerary import api as itinerary_api
from app.providers.deps import make_provider_client
from app.search import api as search_api
from app.trips import api as trips_api

log = logging.getLogger("app")
ROOT = Path(__file__).resolve().parents[1]


class RequestIdMiddleware:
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


def _migration_head() -> str | None:
    config = Config()
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head()


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    provider = make_provider_client(settings)
    mcp = build_mcp_server(sessions, provider, settings)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/", stateless_http=True, json_response=True
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield
        provider.close()
        engine.dispose()

    app = FastAPI(
        title="Travel Planner API",
        lifespan=lifespan,
        redirect_slashes=False,
        dependencies=[Depends(require_csrf_header)],
    )
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.provider = provider
    app.state.llm = llm or make_llm(settings)
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            request, exc.status, exc.code, exc.message, extra=exc.extra, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {"loc": ".".join(str(p) for p in e["loc"] if p != "body"), "msg": plain_message(e)}
            for e in exc.errors()
        ]
        return error_response(
            request, 422, "VALIDATION_FAILED", "Some fields are invalid.", fields=fields
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return error_response(
            request, exc.status_code, code, str(exc.detail), headers=dict(exc.headers or {})
        )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> dict[str, str]:
        """Ready when the database answers and its schema is at the latest migration."""
        try:
            with engine.connect() as conn:
                current = MigrationContext.configure(conn).get_current_revision()
        except SQLAlchemyError as exc:
            raise AppError(503, "NOT_READY", "Database unreachable.") from exc
        if current != _migration_head():
            raise AppError(503, "NOT_READY", f"Database at migration {current}, not head.")
        return {"status": "ready", "migrations": "at_head"}

    app.include_router(auth_api.router)
    app.include_router(trips_api.router)
    app.include_router(itinerary_api.router)
    app.include_router(bookings_api.router)
    app.include_router(search_api.router)
    app.include_router(documents_api.router)
    app.include_router(events_api.router)
    app.include_router(assistant_api.router)
    app.mount("/mcp", mcp_app)  # read-only MCP tools; bearer token, not the session cookie
    if settings.dev_login_enabled:
        app.include_router(auth_api.dev_login_router)
    return app
