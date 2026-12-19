"""Imports every ORM module so Base.metadata is complete (Alembic autogenerate, tests)."""

from app.auth import models as auth_models
from app.itinerary import models as itinerary_models
from app.trips import models as trip_models

__all__ = ["auth_models", "itinerary_models", "trip_models"]
