"""bookings and trip events

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-19 12:38:29.615448
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = ("booking_attempts", "booking_events")


def upgrade() -> None:
    op.create_table(
        "booking_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_title", sa.String(), nullable=False),
        sa.Column("offer_id", sa.String(length=128), nullable=False),
        sa.Column("client_reference", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_body", sa.Text(), nullable=False),
        sa.Column("expected_revision", sa.String(), nullable=False),
        sa.Column("expected_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_reference"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        op.f("ix_booking_attempts_item_id"), "booking_attempts", ["item_id"], unique=False
    )
    op.create_index(
        op.f("ix_booking_attempts_trip_id"), "booking_attempts", ["trip_id"], unique=False
    )
    op.create_table(
        "trip_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("ref_id", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_trip_events_trip_id"), "trip_events", ["trip_id"], unique=False)
    op.create_table(
        "booking_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("observation", sa.String(length=30), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
        sa.Column("provider_booking_id", sa.String(length=128), nullable=True),
        sa.Column("provider_booking", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("failure_code", sa.String(), nullable=True),
        sa.Column("failure_message", sa.String(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["booking_attempts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_booking_events_attempt_latest", "booking_events", ["attempt_id", "id"], unique=False
    )
    op.create_table(
        "booking_work",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checks", sa.Integer(), nullable=False),
        sa.Column("leased_until", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["booking_attempts.id"],
        ),
        sa.PrimaryKeyConstraint("attempt_id"),
    )
    op.create_index(
        op.f("ix_booking_work_next_check_at"), "booking_work", ["next_check_at"], unique=False
    )
    # History is insert-only: the database itself refuses to rewrite or erase it.
    op.execute(
        """
        CREATE FUNCTION reject_history_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
        END $$
        """
    )
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION reject_history_change()"
        )


def downgrade() -> None:
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
    op.execute("DROP FUNCTION reject_history_change()")
    op.drop_index(op.f("ix_booking_work_next_check_at"), table_name="booking_work")
    op.drop_table("booking_work")
    op.drop_index("ix_booking_events_attempt_latest", table_name="booking_events")
    op.drop_table("booking_events")
    op.drop_index(op.f("ix_trip_events_trip_id"), table_name="trip_events")
    op.drop_table("trip_events")
    op.drop_index(op.f("ix_booking_attempts_trip_id"), table_name="booking_attempts")
    op.drop_index(op.f("ix_booking_attempts_item_id"), table_name="booking_attempts")
    op.drop_table("booking_attempts")
