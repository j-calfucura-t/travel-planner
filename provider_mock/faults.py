"""Injected faults (configured via /_control). Counted faults expire after `remaining` uses."""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from provider_mock.models import OperationFaultRow, SupplierFaultRow


@dataclass(frozen=True)
class Fault:
    mode: str
    delay_ms: int
    retry_after: int


def consume_operation_fault(session: Session, operation: str) -> Fault | None:
    row = session.scalar(
        select(OperationFaultRow)
        .where(
            OperationFaultRow.operation == operation,
            or_(OperationFaultRow.remaining.is_(None), OperationFaultRow.remaining > 0),
        )
        .with_for_update()
    )
    if row is None:
        session.rollback()
        return None
    if row.remaining is not None:
        row.remaining -= 1
    fault = Fault(row.mode, row.delay_ms, row.retry_after)
    session.commit()
    return fault


def consume_supplier_faults(session: Session, provider_ids: list[str]) -> dict[str, Fault]:
    rows = session.scalars(
        select(SupplierFaultRow)
        .where(
            SupplierFaultRow.provider_id.in_(provider_ids),
            SupplierFaultRow.mode != "ok",
            or_(SupplierFaultRow.remaining.is_(None), SupplierFaultRow.remaining > 0),
        )
        .with_for_update()
    ).all()
    faults: dict[str, Fault] = {}
    for row in rows:
        if row.remaining is not None:
            row.remaining -= 1
        faults[row.provider_id] = Fault(row.mode, row.delay_ms, row.retry_after)
    session.commit()
    return faults
