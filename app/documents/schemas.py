"""Document API shapes."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Status = Literal["queued", "running", "ready", "failed"]


class DocumentOut(BaseModel):
    id: uuid.UUID
    trip_id: uuid.UUID
    status: Status
    as_of: datetime  # the moment the trip information was read
    trip_version: int
    requested_by: uuid.UUID
    requested_at: datetime
    attempts: int  # generation attempts so far
    error: str | None  # why the latest attempt failed, if it did
    sha256: str | None  # of the file, once ready
    size_bytes: int | None
    download_url: str | None  # only when ready
