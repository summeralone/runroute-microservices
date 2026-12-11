import hmac
import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from http import HTTPStatus
from threading import Event, Thread
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteError

from .db import engine, get, lock, metadata, save

log = logging.getLogger("uvicorn.error")
ORGANIZER = "00000000-0000-4000-8000-000000000002"
INVITEE = "00000000-0000-4000-8000-000000000003"
DEMO_ROUTE = "00000000-0000-4000-8000-000000000001"
ADMIN = "00000000-0000-4000-8000-000000000008"


def bearer(authorization: Annotated[str | None, Header()] = None):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token or not token.isascii():
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    return token


def user(token: Annotated[str, Depends(bearer)]):
    for subject, role, setting in (
        (ORGANIZER, "user", "ORGANIZER_TOKEN"),
        (INVITEE, "user", "INVITEE_TOKEN"),
        (ADMIN, "catalog-admin", "ADMIN_TOKEN"),
    ):
        if hmac.compare_digest(token, os.environ[setting]):
            return subject, role
    raise HTTPException(401, "Invalid demo token", headers={"WWW-Authenticate": "Bearer"})


def internal(token: Annotated[str, Depends(bearer)]):
    if not hmac.compare_digest(token, os.environ["SERVICE_TOKEN"]):
        raise HTTPException(403, "Service token required")


def paging(page: Annotated[int, Query(ge=1)] = 1,
           size: Annotated[int, Query(ge=1, le=100)] = 20):
    return page, size


User = Annotated[tuple[str, str], Depends(user)]
Paging = Annotated[tuple[int, int], Depends(paging)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def idempotent(conn, table, actor, key, payload, create):
    record_id = f"{actor}:{key}"
    lock(conn, "idempotency", record_id)
    previous = get(conn, table, record_id)
    if previous:
        if previous["request"] != payload:
            raise HTTPException(409, "Idempotency-Key already used with a different body")
        return previous["response"]
    result = create()
    save(conn, table, record_id, {"request": payload, "response": result})
    return result


def require(conn, table, key):
    row = get(conn, table, str(key))
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def problem(status, detail, headers=None):
    correlation = str(uuid4())
    return JSONResponse(
        {"type": f"urn:runroute:error:{status}", "title": HTTPStatus(status).phrase,
         "status": status, "detail": detail, "instance": f"urn:uuid:{correlation}",
         "correlationId": correlation},
        status_code=status, media_type="application/problem+json", headers=headers,
    )


def service_app(title, seed: Callable | None = None, workers=()):
    @asynccontextmanager
    async def lifespan(app):
        metadata.create_all(engine)
        if seed:
            seed()
        stop = Event()
        threads = [Thread(target=worker, args=(stop,), daemon=True) for worker in workers]
        for thread in threads:
            thread.start()
        try:
            yield
        finally:
            stop.set()
            for thread in threads:
                thread.join(timeout=8)

    app = FastAPI(title=title, lifespan=lifespan)

    @app.get("/health", include_in_schema=False)
    def health():
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.exception_handler(StarletteError)
    async def http_error(request: Request, exc: StarletteError):
        return problem(exc.status_code, str(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        details = [f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in exc.errors()]
        return problem(400, "; ".join(details))

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        log.error("Database failure on %s: %s", request.url.path, type(exc).__name__)
        return problem(503, "Database temporarily unavailable")

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.error("Unexpected failure on %s: %s", request.url.path, type(exc).__name__)
        return problem(500, "Internal server error")

    return app


class DependencyFailure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def call(service, method, path, *, model: type[BaseModel] | None = None,
         expected=200, payload=None, headers=None):
    url = os.environ[f"{service.upper()}_URL"] + path
    auth = {"Authorization": f"Bearer {os.environ['SERVICE_TOKEN']}"}
    for attempt in range(1, 4):
        try:
            response = httpx.request(method, url, json=payload, timeout=2, headers=auth | (headers or {}))
            if response.status_code == expected:
                if model is None:
                    return None
                return model.model_validate_json(response.content, strict=True).model_dump(mode="json")
            status = response.status_code
            message = f"unexpected HTTP {status}"
        except (httpx.RequestError, ValueError) as exc:
            status = 503
            message = type(exc).__name__
        log.warning("%s %s %s attempt %s: %s", service, method, path, attempt, message)
        if status in {400, 401, 403, 404, 409}:
            break
    raise DependencyFailure(status, f"{service}: {message}")
