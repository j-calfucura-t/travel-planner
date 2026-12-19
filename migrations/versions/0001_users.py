"""users table with the four seeded test identities

Revision ID: 0001
Revises:
Create Date: 2026-12-19
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Fixed ids so demos, docs and fixtures can refer to them. Roles are per trip.
TEST_IDENTITIES = [
    (uuid.UUID("0a0a0a0a-0000-4000-8000-000000000001"), "ana", "Ana (demo organizer)"),
    (uuid.UUID("0a0a0a0a-0000-4000-8000-000000000002"), "ben", "Ben (demo editor)"),
    (uuid.UUID("0a0a0a0a-0000-4000-8000-000000000003"), "cai", "Cai (demo viewer)"),
    (uuid.UUID("0a0a0a0a-0000-4000-8000-000000000004"), "dev", "Dev (not on the demo trip)"),
]


def upgrade() -> None:
    users = op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("handle", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(200), nullable=False),
    )
    op.bulk_insert(
        users, [{"id": i, "handle": h, "display_name": d} for i, h, d in TEST_IDENTITIES]
    )


def downgrade() -> None:
    op.drop_table("users")
