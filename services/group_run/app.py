import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, Header, HTTPException

from services.common.api import Key, Paging, User, idempotent, internal, require, service_app
from services.common.db import engine, page, save
from services.common.models import RunInput
from .saga import keys, operations, outbox_worker, runs, saga_worker

app = service_app("group-run-service", workers=(saga_worker, outbox_worker))


@app.post("/api/v1/group-runs", status_code=202)
def create_run(data: RunInput, actor: User, key: Key,
               x_demo_failure: str | None = Header(default=None)):
    if x_demo_failure and (os.getenv("DEMO_FAILURES") != "1" or x_demo_failure != "after-draft"):
        raise HTTPException(400, "Demo failure mode unavailable")
    payload = data.model_dump(mode="json")
    organizer = actor[0]
    with engine.begin() as conn:
        def create():
            if data.startsAt <= datetime.now(timezone.utc):
                raise HTTPException(400, "startsAt must be in the future")
            if payload["inviteeId"] == organizer:
                raise HTTPException(400, "Organizer cannot invite themselves")
            run_id = str(uuid4())
            run = {"id": run_id, **payload, "organizerId": organizer, "status": "PENDING"}
            save(conn, runs, run_id, run)
            save(conn, operations, run_id, {
                "phase": "PENDING", "demoFailure": bool(x_demo_failure), "nextAttempt": 0,
            })
            return run

        return idempotent(conn, keys, organizer, key,
                          {"body": payload, "demoFailure": bool(x_demo_failure)}, create)


@app.get("/api/v1/group-runs")
def list_runs(actor: User, paging: Paging):
    with engine.connect() as conn:
        return page(conn, runs, paging, runs.c.data["organizerId"].as_string() == actor[0])


@app.get("/api/v1/group-runs/{runId}")
def get_run(runId: UUID, actor: User):
    with engine.connect() as conn:
        run = require(conn, runs, runId)
        if run["organizerId"] != actor[0]:
            raise HTTPException(403, "Only the organizer can read this run")
        return run


@app.get("/internal/v1/group-runs/{runId}", dependencies=[Depends(internal)])
def inspect_run(runId: UUID):
    with engine.connect() as conn:
        return require(conn, runs, runId)
