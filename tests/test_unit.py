import pytest
from pydantic import ValidationError

from services.common.models import Cancelled, Preferences, Profile, RunInput
from services.route.engine import DemoRoutingEngine, NoRoute, PreviewInput

PROFILE = Profile(id="00000000-0000-4000-8000-000000000002",
                  displayName="Runner", active=True, activity="WALK")


def test_preview_is_deterministic_and_uses_preferences():
    request = PreviewInput(start={"latitude": 10, "longitude": 20},
                           finish={"latitude": 11, "longitude": 21})
    engine = DemoRoutingEngine()
    result = engine.preview(request, PROFILE)
    assert result == engine.preview(request, PROFILE)
    assert result.simulated and result.activity == "WALK"
    assert result.geometry == [request.start, request.finish]


def test_preview_rejects_identical_points():
    point = {"latitude": 10, "longitude": 20}
    with pytest.raises(NoRoute):
        DemoRoutingEngine().preview(PreviewInput(start=point, finish=point), PROFILE)


def test_coordinates_are_bounded():
    with pytest.raises(ValidationError):
        PreviewInput(start={"latitude": 91, "longitude": 20},
                     finish={"latitude": 10, "longitude": 20})

def test_profile_preferences_reject_non_boolean_active_flag():
    with pytest.raises(ValidationError, match="active"):
        Preferences(displayName="Runner", activity="WALK", active="false")


def test_group_run_requires_timezone_in_start_time():
    with pytest.raises(ValidationError, match="timezone"):
        RunInput(routeId=PROFILE.id, inviteeId=PROFILE.id, startsAt="2027-01-01T10:00:00")


def test_notification_cancellation_requires_reason():
    with pytest.raises(ValidationError, match="reason"):
        Cancelled(
            eventId=PROFILE.id,
            correlationId=PROFILE.id,
            occurredAt="2027-01-01T10:00:00Z",
            schemaVersion=1,
            eventType="group-run.cancelled",
            payload={
                "runId": PROFILE.id,
                "routeId": PROFILE.id,
                "inviteeId": PROFILE.id,
                "organizerId": PROFILE.id,
                "startsAt": "2027-01-01T11:00:00Z",
            },
        )
