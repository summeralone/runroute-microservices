from uuid import UUID, uuid4

from fastapi import Depends, HTTPException

from services.common.api import (DEMO_ROUTE, DependencyFailure, Key, Paging, User, call,
                                 idempotent, internal, require, service_app)
from services.common.db import documents, engine, page, save, seed
from services.common.models import Profile, RouteInput
from .engine import DemoRoutingEngine, NoRoute, PreviewInput, PreviewResult, RoutingEngine

routes = documents("routes")
keys = documents("idempotency_records")
routing_engine: RoutingEngine = DemoRoutingEngine()


def seed_routes():
    seed(routes, DEMO_ROUTE, {"id": DEMO_ROUTE, "name": "Набережная", "distanceMeters": 5000,
                             "surface": "ASPHALT", "active": True})


app = service_app("route-service", seed_routes)


@app.get("/api/v1/routes")
def list_routes(actor: User, paging: Paging):
    with engine.connect() as conn:
        return page(conn, routes, paging, routes.c.data["active"].as_boolean().is_(True))


@app.post("/api/v1/routes", status_code=201)
def create_route(data: RouteInput, actor: User, key: Key):
    if actor[1] != "catalog-admin":
        raise HTTPException(403, "catalog-admin role required")
    payload = data.model_dump()

    with engine.begin() as conn:
        def create():
            route = {"id": str(uuid4()), **payload}
            save(conn, routes, route["id"], route)
            return route

        return idempotent(conn, keys, actor[0], key, payload, create)


@app.post("/api/v1/routes/preview", response_model=PreviewResult)
def preview(data: PreviewInput, actor: User):
    try:
        profile = call("profile", "GET", f"/internal/v1/profiles/{actor[0]}", model=Profile)
    except DependencyFailure as exc:
        raise HTTPException(404 if exc.status == 404 else 503, str(exc)) from exc
    if profile["id"] != actor[0]:
        raise HTTPException(503, "Profile service returned a different user")
    if not profile["active"]:
        raise HTTPException(403, "Active profile required")
    try:
        return routing_engine.preview(data, Profile.model_validate(profile))
    except NoRoute as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/v1/routes/{routeId}")
def get_route(routeId: UUID, actor: User):
    with engine.connect() as conn:
        return require(conn, routes, routeId)


@app.get("/internal/v1/routes/{routeId}", dependencies=[Depends(internal)])
def check_route(routeId: UUID):
    with engine.connect() as conn:
        return require(conn, routes, routeId)
