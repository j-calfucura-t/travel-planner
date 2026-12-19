"""Imports every ORM module so Base.metadata is complete (Alembic autogenerate, tests)."""

from app.auth import models as auth_models

__all__ = ["auth_models"]
