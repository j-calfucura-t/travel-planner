"""The read-only MCP server, mounted at /mcp (stateless streamable HTTP, JSON responses).

Every tool resolves the acting user from the verified bearer token and authorizes the trip with
the same function as the REST routes, so a nonmember gets exactly what a missing trip gets.
No tool writes anything: they call the same read services as the REST API, in a thread with a
short database session. Results are JSON text; failures are tool errors with a plain message."""

import json
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal, TypeVar

import anyio
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field
from sqlalchemy.orm import Session, sessionmaker

from app.assistant import tokens
from app.auth.models import User
from app.config import Settings
from app.errors import AppError
from app.itinerary.service import itinerary_view
from app.providers.client import ProviderClient
from app.providers.errors import ProviderNotFound, ProviderUnavailable
from app.search import service as search_service
from app.trips import service as trip_service
from app.trips.deps import authorize

T = TypeVar("T")
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
TOOL_NAMES = (
    "list_my_trips",
    "get_trip",
    "get_itinerary_and_budget",
    "search_options",
    "get_offer",
)
TripId = Annotated[str, Field(description="The trip's id (from list_my_trips).")]
NOT_FOUND = "Trip not found."


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), default=str)


def _user_id() -> uuid.UUID:
    token = get_access_token()
    if token is None or token.subject is None:
        raise ToolError("Not authenticated.")  # the bearer middleware normally stops this earlier
    return uuid.UUID(token.subject)


def _trip_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ToolError(NOT_FOUND) from None


def build_mcp_server(
    sessions: sessionmaker[Session], provider: ProviderClient, settings: Settings
) -> MCPServer:
    server = MCPServer(
        name="travel-planner",
        instructions=(
            "Read-only access to the trips the authenticated user belongs to: trip details, the "
            "itinerary with costs, budget and issues, live option search, and current offer terms. "
            "Nothing here books or changes anything; prices are quotes, not bookings."
        ),
        token_verifier=tokens.Verifier(settings),
        auth=AuthSettings(
            issuer_url=settings.public_url,  # validated as a URL by AuthSettings
            resource_server_url=None,
            required_scopes=[tokens.READ_SCOPE],
        ),
    )

    async def run(work: Callable[[Session], T]) -> T:
        def in_thread() -> T:
            with sessions() as session:
                return work(session)

        try:
            return await anyio.to_thread.run_sync(in_thread)
        except AppError as exc:
            raise ToolError(exc.message) from None

    async def as_member(trip_id: str, work: Callable[[Session, uuid.UUID, str], T]) -> T:
        """Run `work(session, trip, role)` only if the token's user is a member of the trip."""
        user_id, trip = _user_id(), _trip_id(trip_id)

        def checked(session: Session) -> T:
            role = authorize(session, trip, user_id, "viewer")
            return work(session, trip, role)

        return await run(checked)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def list_my_trips() -> str:
        """List the trips you belong to, with dates and your role on each."""
        user_id = _user_id()

        def work(session: Session) -> Any:
            user = session.get(User, user_id)
            if user is None:
                raise ToolError("Not authenticated.")
            return [t.model_dump(mode="json") for t in trip_service.list_trips(session, user)]

        return _json(await run(work))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_trip(trip_id: TripId) -> str:
        """Trip details: name, home origin, travelers, budget (USD), ordered destinations with
        their date windows, members and roles."""

        def work(session: Session, trip: uuid.UUID, role: str) -> Any:
            return trip_service.get_trip(session, trip, role).model_dump(mode="json")

        return _json(await as_member(trip_id, work))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_itinerary_and_budget(trip_id: TripId) -> str:
        """The itinerary: selected items with schedules, quoted prices and booking status; open
        issues (missing stays or transport, conflicts, expired quotes); and the budget split into
        confirmed, at-risk and estimated costs, with the planning rules used."""

        def work(session: Session, trip: uuid.UUID, _role: str) -> Any:
            return itinerary_view(session, trip).model_dump(mode="json")

        return _json(await as_member(trip_id, work))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def search_options(
        trip_id: TripId,
        category: Annotated[
            Literal["transport", "accommodation", "activity"], Field(description="What to search.")
        ],
        destination: Annotated[
            int, Field(ge=0, description="Position of the trip destination, from 0 (get_trip).")
        ],
    ) -> str:
        """Search live provider offers for one trip destination, using the trip's dates, party
        size and origin. Returns status (complete, partial, empty or failed), ranked offers with
        the reasons for their rank, supplier warnings and quote expiry. Offers are quotes, not
        bookings."""

        def work(session: Session, trip: uuid.UUID, _role: str) -> Any:
            found = search_service.search(session, provider, trip, category, destination)
            return found.model_dump(mode="json")

        return _json(await as_member(trip_id, work))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_offer(
        trip_id: TripId,
        offer_id: Annotated[str, Field(description="The offer id, from search or the itinerary.")],
    ) -> str:
        """The current terms of one offer, fetched from the provider now: price, schedule,
        availability, restrictions and how long the quote is valid."""

        def work(session: Session, trip: uuid.UUID, _role: str) -> Any:
            try:
                fetched = provider.get_offer(offer_id)
            except ProviderNotFound:
                raise ToolError(f"The provider has no offer {offer_id!r}.") from None
            except ProviderUnavailable as exc:
                raise ToolError(
                    f"The travel provider is unavailable ({exc.reason}); the offer could not be "
                    "checked. Try again later."
                ) from None
            return {
                "offer": fetched.offer.model_dump(mode="json", by_alias=True),
                "fetched_at": fetched.fetched_at.isoformat(),
            }

        return _json(await as_member(trip_id, work))

    return server
