"""The trip information a document represents, frozen at request time. Pure: no IO.

The snapshot is stored with the document and never changes; the file is rendered from it.
Its hash identifies the content (not the request time), so two requests for the same trip
state share one document."""

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

FORMAT = "tp-document-v1"
TRIP_FIELDS = ("id", "name", "origin", "travelers", "budget", "currency", "starts_on", "ends_on")
ITEM_FIELDS = (
    "id",
    "category",
    "title",
    "destination",
    "origin",
    "starts_at",
    "ends_at",
    "travelers",
    "price",
    "offer_id",
    "provider_id",
    "restrictions",
    "booking",
)
NOT_HASHED = ("as_of",)


def build_snapshot(
    trip: Mapping[str, Any], itinerary: Mapping[str, Any], as_of: datetime
) -> dict[str, Any]:
    """From the JSON forms of the trip and itinerary views (read in one transaction)."""
    return {
        "format": FORMAT,
        "as_of": as_of.isoformat(),
        "trip_version": itinerary["version"],
        "trip": {
            **{field: trip[field] for field in TRIP_FIELDS},
            "destinations": [
                {k: d[k] for k in ("name", "starts_on", "ends_on")} for d in trip["destinations"]
            ],
        },
        "items": [{field: item[field] for field in ITEM_FIELDS} for item in itinerary["items"]],
        "budget": dict(itinerary["budget"]),
        "issues": [{k: i[k] for k in ("code", "severity", "message")} for i in itinerary["issues"]],
    }


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot_hash(snapshot: Mapping[str, Any]) -> str:
    content = {k: v for k, v in snapshot.items() if k not in NOT_HASHED}
    return hashlib.sha256(canonical_json(content).encode()).hexdigest()
