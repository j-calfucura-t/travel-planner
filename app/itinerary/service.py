"""Itinerary use cases. Each write fetches provider data first, then owns one short transaction
that bumps the trip version (optimistic concurrency) together with the change."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bookings.queries import ItemBooking, has_active_attempt, latest_by_item
from app.errors import AppError, not_found
from app.events import service as events
from app.itinerary.checks import RULES, DestinationWindow, ItemFacts, TripFacts, find_issues
from app.itinerary.models import ItineraryItem
from app.itinerary.schemas import (
    BudgetLineOut,
    BudgetOut,
    IssueOut,
    ItemBookingOut,
    ItemOut,
    ItineraryOut,
    MoneyOut,
)
from app.pricing.budget import BudgetSummary, CostItem, summarize
from app.providers.client import ProviderClient
from app.providers.errors import ProviderNotFound, ProviderUnavailable
from app.providers.schemas import OfferResult
from app.trips.models import Trip
from app.trips.service import bump_version, load_trip


def _now() -> datetime:
    return datetime.now(UTC)


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _offset_minutes(value: datetime) -> int:
    offset = value.utcoffset()
    assert offset is not None  # the contract parser only accepts aware datetimes
    return int(offset.total_seconds() // 60)


def _local(instant: datetime, offset_minutes: int) -> datetime:
    return instant.astimezone(timezone(timedelta(minutes=offset_minutes)))


def _items(session: Session, trip_id: uuid.UUID) -> list[ItineraryItem]:
    return list(
        session.scalars(
            select(ItineraryItem)
            .where(ItineraryItem.trip_id == trip_id)
            .order_by(ItineraryItem.position)
        )
    )


def _item_view(item: ItineraryItem, booking: ItemBooking | None) -> ItemOut:
    return ItemOut(
        id=item.id,
        position=item.position,
        offer_id=item.offer_id,
        provider_id=item.provider_id,
        category=item.category,
        title=item.title,
        destination=item.destination,
        origin=item.origin,
        starts_at=_local(item.starts_at, item.starts_offset_minutes),
        ends_at=_local(item.ends_at, item.ends_offset_minutes),
        travelers=item.travelers,
        price=MoneyOut(amount=_money(item.price)),
        revision=item.revision,
        valid_until=item.valid_until,
        available=item.available,
        restrictions=item.restrictions,
        offer=item.offer_snapshot,
        added_by=item.added_by,
        added_at=item.added_at,
        booking=(
            ItemBookingOut(
                attempt_id=booking.attempt_id,
                status=booking.status,
                active=booking.active,
                booked_price=MoneyOut(amount=_money(booking.booked_price)),
            )
            if booking
            else None
        ),
    )


def _item_facts(item: ItineraryItem, booking: ItemBooking | None) -> ItemFacts:
    return ItemFacts(
        item_id=str(item.id),
        category=item.category,
        title=item.title,
        destination=item.destination,
        origin=item.origin,
        starts_at=_local(item.starts_at, item.starts_offset_minutes),
        ends_at=_local(item.ends_at, item.ends_offset_minutes),
        travelers=item.travelers,
        valid_until=item.valid_until,
        available=item.available,
        booked=booking is not None and booking.active,  # in flight or confirmed
    )


def _trip_facts(trip: Trip) -> TripFacts:
    return TripFacts(
        travelers=trip.travelers,
        origin=trip.origin,
        destinations=tuple(
            DestinationWindow(name=d.name, starts_on=d.starts_on, ends_on=d.ends_on)
            for d in trip.destinations
        ),
    )


@dataclass(frozen=True)
class PlanningFacts:
    """Everything derived from the current plan; shared by the itinerary view and search."""

    trip: Trip
    items: list[ItineraryItem]
    bookings: dict[uuid.UUID, ItemBooking]
    trip_facts: TripFacts
    item_facts: list[ItemFacts]
    summary: BudgetSummary


def planning_facts(session: Session, trip_id: uuid.UUID, now: datetime) -> PlanningFacts:
    trip = load_trip(session, trip_id)
    items = _items(session, trip_id)
    bookings = latest_by_item(session, trip_id)
    summary = summarize(
        [
            CostItem(
                item_id=str(i.id),
                title=i.title,
                estimate=i.price,
                quote_expired=i.valid_until <= now,
                booking_state=bookings[i.id].status if i.id in bookings else "none",
                booked_price=bookings[i.id].booked_price if i.id in bookings else None,
            )
            for i in items
        ],
        trip.budget,
    )
    return PlanningFacts(
        trip=trip,
        items=items,
        bookings=bookings,
        trip_facts=_trip_facts(trip),
        item_facts=[_item_facts(i, bookings.get(i.id)) for i in items],
        summary=summary,
    )


def itinerary_view(session: Session, trip_id: uuid.UUID) -> ItineraryOut:
    now = _now()
    facts = planning_facts(session, trip_id, now)
    trip, items, bookings, summary = facts.trip, facts.items, facts.bookings, facts.summary
    issues = find_issues(facts.trip_facts, facts.item_facts, now)
    percent = summary.worst_case_percent_of_budget
    return ItineraryOut(
        trip_id=trip.id,
        version=trip.version,
        items=[_item_view(i, bookings.get(i.id)) for i in items],
        issues=[
            IssueOut(
                code=issue.code,
                severity=issue.severity,
                message=issue.message,
                item_ids=list(issue.item_ids),
            )
            for issue in issues
        ],
        budget=BudgetOut(
            budget=_money(summary.budget),
            confirmed=_money(summary.confirmed),
            at_risk=_money(summary.at_risk),
            estimate=_money(summary.estimate),
            worst_case=_money(summary.worst_case),
            remaining_after_confirmed=_money(summary.remaining_after_confirmed),
            remaining_worst_case=_money(summary.remaining_worst_case),
            over_budget_confirmed=summary.over_budget_confirmed,
            over_budget_worst_case=summary.over_budget_worst_case,
            worst_case_percent_of_budget=None if percent is None else _money(percent),
            lines=[
                BudgetLineOut(
                    item_id=line.item_id,
                    title=line.title,
                    amount=_money(line.amount),
                    bucket=line.bucket,
                    quote_expired=line.quote_expired,
                )
                for line in summary.lines
            ],
        ),
        rules=RULES,
    )


def _current(session: Session, trip_id: uuid.UUID) -> object:
    return itinerary_view(session, trip_id).model_dump(mode="json")


def fetch_offer(provider: ProviderClient, offer_id: str) -> OfferResult:
    """Ask the provider for the offer's current terms. Called outside any DB transaction."""
    try:
        return provider.get_offer(offer_id)
    except ProviderNotFound as exc:
        raise AppError(422, "OFFER_NOT_FOUND", f"The provider has no offer {offer_id!r}.") from exc
    except ProviderUnavailable as exc:
        if exc.reason == "rate_limited":
            retry_after = exc.retry_after or 1
            raise AppError(
                503,
                "PROVIDER_RATE_LIMITED",
                "The travel provider is busy. Nothing was saved; try again shortly.",
                extra={"retry_after": retry_after},
                headers={"Retry-After": str(retry_after)},
            ) from exc
        if exc.reason == "timeout":
            raise AppError(
                503,
                "PROVIDER_TIMEOUT",
                "The travel provider did not answer in time. Nothing was saved; try again.",
            ) from exc
        raise AppError(
            503,
            "PROVIDER_UNAVAILABLE",
            "The travel provider is unavailable. Nothing was saved; try again later.",
        ) from exc


def add_item(
    session: Session,
    trip_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
    fetched: OfferResult,
) -> ItineraryOut:
    offer = fetched.offer
    if not offer.available:
        raise AppError(422, "OFFER_UNAVAILABLE", "The provider reports this offer as unavailable.")
    version = bump_version(session, trip_id, expected_version, lambda: _current(session, trip_id))
    trip = load_trip(session, trip_id)  # the bump holds the trip row lock until commit
    if offer.travelers != trip.travelers:
        session.rollback()
        raise AppError(
            422,
            "TRAVELERS_MISMATCH",
            f"The offer is for {offer.travelers} travelers; the trip has {trip.travelers}.",
        )
    position = session.scalar(
        select(func.count()).select_from(ItineraryItem).where(ItineraryItem.trip_id == trip_id)
    )
    session.add(
        ItineraryItem(
            id=uuid.uuid4(),
            trip_id=trip_id,
            position=int(position or 0),
            offer_id=offer.id,
            provider_id=offer.provider_id,
            category=offer.category,
            title=offer.title,
            destination=offer.destination,
            origin=offer.origin,
            starts_at=offer.starts_at,
            starts_offset_minutes=_offset_minutes(offer.starts_at),
            ends_at=offer.ends_at,
            ends_offset_minutes=_offset_minutes(offer.ends_at),
            travelers=offer.travelers,
            price=offer.price.amount,
            revision=offer.revision,
            valid_until=offer.valid_until,
            available=offer.available,
            restrictions=list(offer.restrictions),
            offer_snapshot=fetched.raw,
            fetched_at=fetched.fetched_at,
            added_by=user_id,
            added_at=_now(),
        )
    )
    events.record(session, trip_id, "itinerary", str(version), _now())  # last: see record
    session.commit()
    return itinerary_view(session, trip_id)


def remove_item(
    session: Session, trip_id: uuid.UUID, item_id: uuid.UUID, expected_version: int
) -> ItineraryOut:
    version = bump_version(session, trip_id, expected_version, lambda: _current(session, trip_id))
    # Lock the item like a booking request does: a booking and a removal of the same item
    # are serialized, so a booked item is never removed and a removed item never booked.
    target = session.scalar(
        select(ItineraryItem)
        .where(ItineraryItem.id == item_id, ItineraryItem.trip_id == trip_id)
        .with_for_update()
    )
    if target is None:
        session.rollback()
        raise not_found("Itinerary item")
    if has_active_attempt(session, item_id):
        session.rollback()
        raise AppError(
            409,
            "BOOKING_ACTIVE",
            "This option has a booking that is confirmed or still being resolved, so it cannot "
            "be removed. Its booking stays visible under Bookings.",
            extra={"current": _current(session, trip_id)},
        )
    items = _items(session, trip_id)
    session.delete(target)
    for position, item in enumerate(i for i in items if i.id != item_id):
        item.position = position
    events.record(session, trip_id, "itinerary", str(version), _now())  # last: see record
    session.commit()
    return itinerary_view(session, trip_id)


def reorder_items(
    session: Session, trip_id: uuid.UUID, expected_version: int, item_ids: list[uuid.UUID]
) -> ItineraryOut:
    version = bump_version(session, trip_id, expected_version, lambda: _current(session, trip_id))
    items = {i.id: i for i in _items(session, trip_id)}
    if len(item_ids) != len(items) or set(item_ids) != set(items):
        session.rollback()
        raise AppError(
            422,
            "ITEMS_MISMATCH",
            "item_ids must list every current itinerary item exactly once.",
            extra={"current": _current(session, trip_id)},
        )
    for position, item_id in enumerate(item_ids):
        items[item_id].position = position
    events.record(session, trip_id, "itinerary", str(version), _now())  # last: see record
    session.commit()
    return itinerary_view(session, trip_id)
