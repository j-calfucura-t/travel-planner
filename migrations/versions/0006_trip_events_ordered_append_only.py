"""trip events ordered index and append only

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19 17:31:23.106314
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Streams read "events of trip T after id N, in id order".
    op.drop_index("ix_trip_events_trip_id", table_name="trip_events")
    op.create_index("ix_trip_events_trip_id_id", "trip_events", ["trip_id", "id"])
    # Insert-only like the other histories (function created in 0004).
    op.execute(
        "CREATE TRIGGER trip_events_append_only BEFORE UPDATE OR DELETE ON trip_events "
        "FOR EACH ROW EXECUTE FUNCTION reject_history_change()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trip_events_append_only ON trip_events")
    op.drop_index("ix_trip_events_trip_id_id", table_name="trip_events")
    op.create_index("ix_trip_events_trip_id", "trip_events", ["trip_id"])
