import uuid

from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    handle: str
    display_name: str


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
