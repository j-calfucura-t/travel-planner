"""Trip-scoped search: the trip decides destination dates, party size and origin; the provider
is asked live (no cache); results are ranked against the current plan."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.errors import AppError
from app.itinerary.schemas import MoneyOut
from app.itinerary.service import planning_facts
from app.providers.client import ProviderClient
from app.providers.errors import ProviderUnavailable
from app.search.ranking import Candidate, RankContext, rank
from app.search.schemas import FailureCode, FailureOut, QueryOut, ResultOut, SearchOut, WarningOut

FAILURE_MESSAGES = {
    "RATE_LIMITED": "The travel provider is busy. Try the search again shortly.",
    "PROVIDER_TIMEOUT": "The travel provider did not answer in time. Try the search again.",
    "PROVIDER_UNAVAILABLE": "No supplier could answer this search. Try again later.",
}


def _failure(exc: ProviderUnavailable) -> FailureOut:
    code: FailureCode
    if exc.reason == "rate_limited":
        code = "RATE_LIMITED"
    elif exc.reason == "timeout":
        code = "PROVIDER_TIMEOUT"
    else:
        code = "PROVIDER_UNAVAILABLE"
    return FailureOut(
        code=code,
        message=FAILURE_MESSAGES[code],
        retry_after=(exc.retry_after or 1) if code == "RATE_LIMITED" else None,
    )


def search(
    session: Session, provider: ProviderClient, trip_id: uuid.UUID, category: str, position: int
) -> SearchOut:
    facts = planning_facts(session, trip_id, datetime.now(UTC))
    destinations = facts.trip_facts.destinations
    if position >= len(destinations):
        session.rollback()
        raise AppError(
            422,
            "UNKNOWN_DESTINATION",
            f"The trip has {len(destinations)} destinations (positions 0 to "
            f"{len(destinations) - 1}).",
        )
    window = destinations[position]
    origin = None
    if category == "transport":
        origin = facts.trip_facts.origin if position == 0 else destinations[position - 1].name
    query = QueryOut(
        category=category,
        destination=window.name,
        destination_position=position,
        origin=origin,
        starts_on=window.starts_on,
        ends_on=window.ends_on,
        travelers=facts.trip_facts.travelers,
    )
    context = RankContext(
        window=window,
        remaining_budget=facts.summary.remaining_worst_case,
        items=facts.item_facts,
    )
    session.rollback()  # no transaction is held across the provider call

    try:
        result = provider.search_offers(
            category=category,
            destination=window.name,
            starts_on=window.starts_on,
            ends_on=window.ends_on,
            travelers=query.travelers,
            origin=origin,
        )
    except ProviderUnavailable as exc:
        return SearchOut(
            status="failed",
            query=query,
            searched_at=None,
            retrieved_at=datetime.now(UTC),
            quotes_valid_until=None,
            warnings=[],
            failure=_failure(exc),
            results=[],
        )

    offers = {o.id: o for o in result.offers}
    ranked = rank(
        [
            Candidate(
                offer_id=o.id,
                title=o.title,
                category=o.category,
                destination=o.destination,
                starts_at=o.starts_at,
                ends_at=o.ends_at,
                price=o.price.amount,
                available=o.available,
            )
            for o in result.offers
        ],
        context,
    )
    status = "partial" if result.partial else ("empty" if not result.offers else "complete")
    return SearchOut(
        status=status,
        query=query,
        searched_at=result.searched_at,
        retrieved_at=datetime.now(UTC),
        quotes_valid_until=min((o.valid_until for o in result.offers), default=None),
        warnings=[
            WarningOut(provider_id=w.provider_id, code=w.code, message=w.message)
            for w in result.warnings
        ],
        failure=None,
        results=[
            ResultOut(
                offer_id=r.candidate.offer_id,
                provider_id=(o := offers[r.candidate.offer_id]).provider_id,
                category=o.category,
                title=o.title,
                description=o.description,
                destination=o.destination,
                origin=o.origin,
                starts_at=o.starts_at,
                ends_at=o.ends_at,
                travelers=o.travelers,
                price=MoneyOut(amount=f"{o.price.amount:.2f}"),
                available=o.available,
                restrictions=list(o.restrictions),
                revision=o.revision,
                valid_until=o.valid_until,
                rank=r.rank,
                fits_window=r.fits_window,
                within_budget=r.within_budget,
                conflicts=list(r.conflicts),
                reasons=list(r.reasons),
            )
            for r in ranked
        ],
    )
