from typing import Annotated, Protocol

from pydantic import BaseModel, Field

from services.common.models import Profile


class Coordinate(BaseModel):
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]


class PreviewInput(BaseModel):
    start: Coordinate
    finish: Coordinate


class PreviewResult(BaseModel):
    geometry: list[Coordinate]
    activity: str
    simulated: bool


class NoRoute(Exception):
    pass


class RoutingEngine(Protocol):
    def preview(self, request: PreviewInput, profile: Profile) -> PreviewResult: ...


class DemoRoutingEngine:
    def preview(self, request: PreviewInput, profile: Profile) -> PreviewResult:
        if request.start == request.finish:
            raise NoRoute("Start and finish must differ")
        return PreviewResult(geometry=[request.start, request.finish],
                             activity=profile.activity, simulated=True)
