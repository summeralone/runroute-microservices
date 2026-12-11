import time
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from services.common import broker
from services.common.api import DependencyFailure, call, log
from services.common.db import documents, engine, get, save
from services.common.models import Invitation, Profile, Route

runs = documents("group_runs")
operations = documents("saga_operations")
keys = documents("idempotency_records")
outbox = documents("outbox_messages")
INVITATIONS = "/internal/v1/invitations"


def next_row(conn, table, *conditions):
    return conn.execute(
        select(table.c.id, table.c.data).where(*conditions).order_by(table.c.id)
        .limit(1).with_for_update(skip_locked=True)
    ).first()


def verify_active(service, collection, key, model):
    label = service.upper()
    try:
        item = call(service, "GET", f"/internal/v1/{collection}/{key}", model=model)
    except DependencyFailure as exc:
        return f"{label}_NOT_FOUND" if exc.status == 404 else f"{label}_UNAVAILABLE"
    if item["id"] != key:
        return f"{label}_INVALID_RESPONSE"
    if not item["active"]:
        return f"{label}_INACTIVE"
    return None


def prepare(run, operation):
    checks = [
        ("route", "routes", run["routeId"], Route),
        ("profile", "profiles", run["organizerId"], Profile),
        ("profile", "profiles", run["inviteeId"], Profile),
    ]
    for check in checks:
        reason = verify_active(*check)
        if reason:
            return reason, False

    payload = {field: run[field] for field in ("routeId", "inviteeId", "organizerId", "startsAt")}
    headers = {"X-Demo-Failure": "after-draft"} if operation["demoFailure"] else {}
    try:
        invitation = call("notification", "PUT", f"{INVITATIONS}/{run['id']}",
                          model=Invitation, payload=payload, headers=headers)
    except DependencyFailure as exc:
        return ("INVITATION_TIMEOUT" if exc.status == 503 else "INVITATION_REJECTED"), True
    if invitation != {**payload, "runId": run["id"], "status": "DRAFT"}:
        return "INVITATION_INVALID_RESPONSE", True
    return None, False


def advance(conn, run_id, operation):
    if operation["phase"] == "COMPENSATE":
        try:
            call("notification", "DELETE", f"{INVITATIONS}/{run_id}", expected=204)
            operation["phase"] = "DONE"
        except DependencyFailure:
            operation["nextAttempt"] = time.time() + 2
        save(conn, operations, run_id, operation)
        return

    run = get(conn, runs, run_id)
    reason, compensate = prepare(run, operation)
    run["status"] = "CANCELLED" if reason else "CONFIRMED"
    payload = {key: value for key, value in run.items() if key not in {"id", "status"}}
    payload["runId"] = run_id
    if reason:
        run["reason"] = payload["reason"] = reason
    event_id = str(uuid4())
    event = {
        "eventId": event_id, "eventType": broker.CANCELLED if reason else broker.CONFIRMED,
        "occurredAt": datetime.now(timezone.utc).isoformat(), "schemaVersion": 1,
        "correlationId": run_id, "payload": payload,
    }
    operation["phase"] = "COMPENSATE" if compensate else "DONE"
    save(conn, runs, run_id, run)
    save(conn, operations, run_id, operation)
    save(conn, outbox, event_id, {"event": event, "sent": False})
    log.info("Run %s -> %s (%s)", run_id, run["status"], reason or "ok")


def saga_worker(stop):
    while not stop.is_set():
        try:
            with engine.begin() as conn:
                row = next_row(conn, operations, operations.c.data["phase"].as_string() != "DONE",
                               operations.c.data["nextAttempt"].as_float() <= time.time())
                if row:
                    advance(conn, *row)
            if not row:
                stop.wait(0.25)
        except Exception:
            log.exception("Saga worker failed")
            stop.wait(1)


def outbox_worker(stop):
    producer = broker.producer()
    while not stop.is_set():
        try:
            with engine.begin() as conn:
                first_compensation_pending = select(operations.c.id).where(
                    operations.c.data["phase"].as_string() == "COMPENSATE",
                    operations.c.data["nextAttempt"].as_float() == 0,
                )
                row = next_row(
                    conn, outbox, outbox.c.data["sent"].as_boolean().is_(False),
                    outbox.c.data["event"]["correlationId"].as_string()
                    .not_in(first_compensation_pending),
                )
                if row:
                    event_id, record = row
                    broker.publish(producer, record["event"])
                    save(conn, outbox, event_id, {**record, "sent": True})
            if not row:
                stop.wait(0.25)
        except Exception:
            log.exception("Outbox publisher failed")
            stop.wait(1)
