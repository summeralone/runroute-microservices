import pytest
from pydantic import ValidationError

from services.common.models import Profile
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
