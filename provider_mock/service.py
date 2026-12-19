"""Provider mock business logic. Each public function owns its transaction."""

import hashlib
import json
import time
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from provider_mock import catalog, clock, faults
from provider_mock.config import Settings
from provider_mock.db import Base
from provider_mock.errors import ProviderError, bad_request, not_found
from provider_mock.models import BookingRow, ClockRow, IdempotencyKeyRow, OfferRow
from provider_mock.schemas import CreateBookingRequest, SearchRequest, format_amount

JsonDict = dict[str, Any]


# --- dataset lifecycle ---------------------------------------------------------------------


def init_db(engine: Engine, sessions: sessionmaker[Session], settings: Settings) -> None:
    """Create tables and load fixtures on first start. Existing data is kept across restarts."""
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(4010)"))
        Base.metadata.create_all(conn)
    with sessions() as session:
        if session.scalar(select(func.count()).select_from(OfferRow)) == 0:
            _load_fixtures(session, settings)
            session.commit()


def reset_dataset(session: Session, settings: Settings) -> None:
    """Deliberate fixture reset: clears bookings, idempotency records, faults and the clock."""
    session.execute(
        text(
            "TRUNCATE idempotency_keys, bookings, offers, supplier_faults, operation_faults, clock"
        )
    )
    _load_fixtures(session, settings)
    session.commit()


def _load_fixtures(session: Session, settings: Settings) -> None:
    if session.get(ClockRow, 1) is None:
        session.add(ClockRow(id=1, offset_us=0, frozen_at=None))
        session.flush()
    session.add_all(catalog.build_offer_rows(clock.now(session), settings.quote_validity_seconds))


# --- serialization -------------------------------------------------------------------------


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _iso_local(dt: datetime, offset_minutes: int) -> str:
    return dt.astimezone(timezone(timedelta(minutes=offset_minutes))).isoformat()


def offer_to_contract(row: OfferRow) -> JsonDict:
    body: JsonDict = {
        "id": row.id,
        "providerId": row.provider_id,
        "category": row.category,
        "title": row.title,
        "description": row.description,
        "destination": row.destination,
        "startsAt": _iso_local(row.starts_at, row.starts_offset_minutes),
        "endsAt": _iso_local(row.ends_at, row.ends_offset_minutes),
        "travelers": row.travelers,
        "price": {"amount": format_amount(row.price), "currency": "USD"},
        "revision": row.revision,
        "available": row.available,
        "validUntil": iso_utc(row.valid_until),
        "restrictions": list(row.restrictions),
    }
    if row.origin is not None:
        body["origin"] = row.origin
    return body


def booking_to_contract(row: BookingRow) -> JsonDict:
    body: JsonDict = {
        "id": row.id,
        "clientReference": row.client_reference,
        "offer": row.offer_snapshot,
        "status": row.status,
        "createdAt": iso_utc(row.created_at),
        "updatedAt": iso_utc(row.updated_at),
    }
    if row.status == "failed" and row.failure is not None:
        body["failure"] = row.failure
    return body


def request_hash(req: CreateBookingRequest) -> str:
    """Semantic identity of a booking request: canonical JSON, so property order is irrelevant."""
    canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


# --- offers --------------------------------------------------------------------------------


def _refresh_if_expired(session: Session, row: OfferRow, now: datetime, validity: int) -> None:
    """Re-quote an expired but still available offer: new revision, future validUntil."""
    if not row.available or now < row.valid_until:
        return
    session.execute(
        update(OfferRow)
        .where(OfferRow.id == row.id, OfferRow.revision_no == row.revision_no)
        .values(revision_no=row.revision_no + 1, valid_until=now + timedelta(seconds=validity))
    )
    session.refresh(row)


def get_offer(session: Session, offer_id: str, settings: Settings) -> JsonDict:
    row = session.get(OfferRow, offer_id)
    if row is None:
        raise not_found()
    _refresh_if_expired(session, row, clock.now(session), settings.quote_validity_seconds)
    session.commit()
    return offer_to_contract(row)


# --- search --------------------------------------------------------------------------------

_WARNING_MESSAGES = {
    "PROVIDER_UNAVAILABLE": "did not complete the search.",
    "PROVIDER_TIMEOUT": "did not respond within the search time budget.",
    "RATE_LIMITED": "rate limit was reached.",
}


def _local_date(dt: datetime, offset_minutes: int) -> date:
    return dt.astimezone(timezone(timedelta(minutes=offset_minutes))).date()


def search_offers(session: Session, req: SearchRequest, settings: Settings) -> JsonDict:
    """Query each supplier supporting the category, applying injected supplier faults.

    partial is true exactly when at least one queried supplier failed and one succeeded.
    """
    suppliers = catalog.suppliers()
    if req.providerId is not None and req.providerId not in suppliers:
        raise bad_request(f"Unknown providerId {req.providerId!r}.")
    queried = [req.providerId] if req.providerId else list(suppliers)
    queried = [p for p in queried if req.category in suppliers[p]]

    injected = faults.consume_supplier_faults(session, queried)
    budget = settings.supplier_timeout_ms
    succeeded: list[str] = []
    failed: list[tuple[str, str]] = []
    wait_ms = 0
    for provider_id in queried:
        fault = injected.get(provider_id)
        if fault is None:
            succeeded.append(provider_id)
        elif fault.mode == "fail":
            failed.append((provider_id, "PROVIDER_UNAVAILABLE"))
        elif fault.mode == "rate_limit":
            failed.append((provider_id, "RATE_LIMITED"))
        elif fault.mode == "slow" and fault.delay_ms > budget:
            wait_ms = max(wait_ms, budget)
            failed.append((provider_id, "PROVIDER_TIMEOUT"))
        else:  # slow, within budget
            wait_ms = max(wait_ms, fault.delay_ms)
            succeeded.append(provider_id)
    if wait_ms:
        time.sleep(wait_ms / 1000)  # suppliers are queried in parallel: the slowest one counts

    if queried and not succeeded:
        if len(queried) == 1 and failed[0][1] == "RATE_LIMITED":
            retry_after = injected[queried[0]].retry_after
            raise ProviderError(
                429,
                "RATE_LIMITED",
                "The provider rate limit was reached.",
                {"Retry-After": str(retry_after)},
            )
        raise ProviderError(
            503, "PROVIDER_UNAVAILABLE", "No queried supplier completed the search."
        )

    now = clock.now(session)
    query = select(OfferRow).where(
        OfferRow.provider_id.in_(succeeded),
        OfferRow.category == req.category,
        OfferRow.travelers == req.travelers,
        func.lower(OfferRow.destination) == req.destination.strip().lower(),
    )
    if req.category == "transport" and req.origin is not None:
        query = query.where(func.lower(OfferRow.origin) == req.origin.strip().lower())
    rows = [
        row
        for row in session.scalars(query.order_by(OfferRow.starts_at, OfferRow.price, OfferRow.id))
        if _local_date(row.starts_at, row.starts_offset_minutes) >= req.startsOn
        and _local_date(row.ends_at, row.ends_offset_minutes) <= req.endsOn
    ]
    for row in rows:
        _refresh_if_expired(session, row, now, settings.quote_validity_seconds)
    session.commit()

    partial = bool(failed) and bool(succeeded)
    return {
        "offers": [offer_to_contract(row) for row in rows],
        "partial": partial,
        "warnings": [
            {
                "providerId": provider_id,
                "code": code,
                "message": f"Supplier {provider_id} {_WARNING_MESSAGES[code]}",
            }
            for provider_id, code in failed
        ]
        if partial
        else [],
        "searchedAt": iso_utc(now),
    }


# --- bookings ------------------------------------------------------------------------------


def _check_terms(offer: OfferRow, req: CreateBookingRequest, now: datetime) -> None:
    if not offer.available or offer.inventory <= 0:
        raise ProviderError(409, "OFFER_UNAVAILABLE", "The offer is no longer available.")
    if (
        now >= offer.valid_until
        or req.expectedOfferRevision != offer.revision
        or req.expectedPrice.decimal() != offer.price
    ):
        raise ProviderError(
            409,
            "OFFER_CHANGED",
            "Price, quote revision, or quote validity changed; review the latest offer.",
        )


def _new_booking(
    caller: str, req: CreateBookingRequest, offer: OfferRow, now: datetime
) -> BookingRow:
    booking = BookingRow(
        id=f"bk-{uuid4().hex[:20]}",
        caller=caller,
        client_reference=req.clientReference,
        offer_id=offer.id,
        offer_snapshot=offer_to_contract(offer),
        status=offer.outcome_status,
        failure=None,
        created_at=now,
        updated_at=now,
        resolve_at=None,
        final_status=None,
        final_failure=None,
    )
    failure = (
        {
            "code": offer.outcome_failure_code or "SUPPLIER_DECLINED",
            "message": offer.outcome_failure_message or "The supplier declined the booking.",
        }
        if (offer.outcome_status == "failed" or offer.outcome_resolves_to == "failed")
        else None
    )
    if offer.outcome_status == "failed":
        booking.failure = failure
    elif offer.outcome_status == "pending":
        booking.resolve_at = now + timedelta(seconds=offer.outcome_pending_seconds)
        booking.final_status = offer.outcome_resolves_to or "confirmed"
        booking.final_failure = failure
    return booking


def _consume_inventory(offer: OfferRow) -> None:
    offer.inventory -= 1
    if offer.inventory <= 0:
        offer.available = False
        offer.revision_no += 1  # availability is part of the quoted terms


def create_booking(
    session: Session, caller: str, idempotency_key: str, req: CreateBookingRequest
) -> tuple[JsonDict, int]:
    """Returns (booking, http_status): 201 new acceptance, 200 idempotent replay.

    Requests sharing a (caller, key) or (caller, clientReference) are serialized by
    transaction-scoped advisory locks, so a request that loses a race sees the winner's
    committed booking and replays it (or gets REFERENCE_CONFLICT) instead of re-checking
    offer terms the winner just changed. The unique constraints remain the last line of
    defense: a violation rolls back and re-runs the checks.
    """
    digest = request_hash(req)
    for _ in range(3):
        try:
            return _create_booking_once(session, caller, idempotency_key, req, digest)
        except IntegrityError:
            session.rollback()
    raise ProviderError(
        503, "PROVIDER_UNAVAILABLE", "Booking could not be processed; retry with the same key."
    )


def _replay_if_key_known(
    session: Session, caller: str, key: str, digest: str, now: datetime
) -> tuple[JsonDict, int] | None:
    existing = session.scalar(
        select(IdempotencyKeyRow)
        .where(IdempotencyKeyRow.caller == caller, IdempotencyKeyRow.key == key)
        .execution_options(populate_existing=True)
    )
    if existing is None:
        return None
    if existing.request_hash != digest:
        raise ProviderError(
            409, "IDEMPOTENCY_CONFLICT", "This key was already used with a different request body."
        )
    booking = session.get_one(BookingRow, existing.booking_id)
    _resolve_pending(session, booking, now)
    session.commit()
    return booking_to_contract(booking), 200


def _advisory_lock_id(kind: str, caller: str, value: str) -> int:
    digest = hashlib.sha256(f"{kind}\x00{caller}\x00{value}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _create_booking_once(
    session: Session, caller: str, key: str, req: CreateBookingRequest, digest: str
) -> tuple[JsonDict, int]:
    # 0. Serialize requests for the same key, then the same reference. The fixed order
    #    (key before reference) means two requests can never wait on each other in a cycle.
    for kind, value in (("key", key), ("ref", req.clientReference)):
        session.execute(select(func.pg_advisory_xact_lock(_advisory_lock_id(kind, caller, value))))
    now = clock.now(session)  # read after waiting, so expiry is checked at the real time

    # 1. Resolve the caller's idempotency key before looking at current offer terms.
    replay = _replay_if_key_known(session, caller, key, digest, now)
    if replay is not None:
        return replay

    # 2. A reference already bound to an accepted request never gets another booking.
    taken = session.scalar(
        select(BookingRow.id).where(
            BookingRow.caller == caller, BookingRow.client_reference == req.clientReference
        )
    )
    if taken is not None:
        raise ProviderError(
            409,
            "REFERENCE_CONFLICT",
            "This client reference belongs to an existing booking request.",
        )

    # 3. Atomic compare against current terms: the row lock serializes acceptances per offer.
    offer = session.scalar(
        select(OfferRow)
        .where(OfferRow.id == req.offerId)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if offer is None:
        raise not_found()
    _check_terms(offer, req, now)

    # 4. Accept: booking + key in the same transaction as the inventory change.
    booking = _new_booking(caller, req, offer, now)
    _consume_inventory(offer)
    session.add(booking)
    session.flush()
    session.add(
        IdempotencyKeyRow(
            caller=caller, key=key, request_hash=digest, booking_id=booking.id, created_at=now
        )
    )
    session.commit()
    return booking_to_contract(booking), 201


def _resolve_pending(session: Session, row: BookingRow, now: datetime) -> None:
    """Apply a scheduled outcome once its time has come. Terminal states never change."""
    if row.status != "pending" or row.resolve_at is None or now < row.resolve_at:
        return
    session.execute(
        update(BookingRow)
        .where(BookingRow.id == row.id, BookingRow.status == "pending")
        .values(status=row.final_status, failure=row.final_failure, updated_at=row.resolve_at)
    )
    session.refresh(row)


def _visible(session: Session, row: BookingRow | None) -> JsonDict:
    if row is None:
        raise not_found()
    _resolve_pending(session, row, clock.now(session))
    session.commit()
    return booking_to_contract(row)


def get_booking(session: Session, caller: str, booking_id: str) -> JsonDict:
    row = session.scalar(
        select(BookingRow).where(BookingRow.id == booking_id, BookingRow.caller == caller)
    )
    return _visible(session, row)


def get_booking_by_reference(session: Session, caller: str, reference: str) -> JsonDict:
    row = session.scalar(
        select(BookingRow).where(
            BookingRow.client_reference == reference, BookingRow.caller == caller
        )
    )
    return _visible(session, row)
