from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StrictBool


class Preferences(BaseModel):
    displayName: Annotated[str, Field(min_length=1, max_length=80)]
    activity: Literal["RUN", "WALK"]
    active: StrictBool


class Profile(Preferences):
    id: UUID


class RouteInput(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    distanceMeters: Annotated[int, Field(strict=True, ge=1)]
    surface: Literal["ASPHALT", "DIRT", "MIXED"]
    active: StrictBool


class Route(RouteInput):
    id: UUID


class RunInput(BaseModel):
    routeId: UUID
    inviteeId: UUID
    startsAt: AwareDatetime


class InvitationInput(RunInput):
    organizerId: UUID


class Invitation(InvitationInput):
    runId: UUID
    status: Literal["DRAFT", "VISIBLE", "CANCELLED"]


class ConfirmedPayload(InvitationInput):
    runId: UUID


class CancelledPayload(ConfirmedPayload):
    reason: str


class Event(BaseModel):
    eventId: UUID
    occurredAt: AwareDatetime
    schemaVersion: Literal[1]
    correlationId: UUID


class Confirmed(Event):
    eventType: Literal["group-run.confirmed"]
    payload: ConfirmedPayload


class Cancelled(Event):
    eventType: Literal["group-run.cancelled"]
    payload: CancelledPayload
