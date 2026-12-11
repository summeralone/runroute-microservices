import os
import time
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Response
from pydantic import TypeAdapter, ValidationError

from services.common import broker
from services.common.api import Paging, User, internal, log, require, service_app
from services.common.db import documents, engine, get, lock, page, save
from services.common.models import Cancelled, Confirmed, InvitationInput

invitations = documents("invitations")
processed = documents("processed_events")
event_model = TypeAdapter(Confirmed | Cancelled)


def cancel(conn, run_id):
    existing = get(conn, invitations, run_id) or {"runId": run_id}
    save(conn, invitations, run_id, {**existing, "status": "CANCELLED"})


def process_event(event):
    event_id = str(event.eventId)
    run_id = str(event.payload.runId)
    with engine.begin() as conn:
        lock(conn, "event", event_id)
        if get(conn, processed, event_id):
            return
        lock(conn, "invitation", run_id)
        existing = get(conn, invitations, run_id)
        if isinstance(event, Cancelled):
            cancel(conn, run_id)
        elif not existing:
            raise RuntimeError("Confirmed event arrived without a draft")
        elif existing["status"] == "DRAFT":
            payload = event.payload.model_dump(mode="json")
            if existing != {**payload, "status": "DRAFT"}:
                raise ValueError("Confirmed event payload differs from the draft")
            save(conn, invitations, run_id, {**existing, "status": "VISIBLE"})
        save(conn, processed, event_id, {"runId": run_id, "eventType": event.eventType})


def process_message(message):
    event = event_model.validate_json(message.value() or b"", strict=True)
    run_id = str(event.payload.runId)
    if message.key() != run_id.encode() or event.correlationId != event.payload.runId:
        raise ValueError("Invalid Kafka key or correlation ID")
    process_event(event)


def consume(stop):
    quarantine = broker.producer()
    while not stop.is_set():
        consumer = broker.consumer()
        try:
            consumer.subscribe([broker.TOPIC])
            while not stop.is_set():
                message = consumer.poll(0.5)
                if message is None:
                    continue
                if message.error():
                    raise RuntimeError(str(message.error()))
                try:
                    process_message(message)
                except (ValidationError, ValueError):
                    log.exception("Invalid Kafka event at %s:%s", message.partition(), message.offset())
                    broker.quarantine(quarantine, message)
                offsets = consumer.commit(message=message, asynchronous=False)
                for offset in offsets:
                    if offset.error is not None:
                        raise RuntimeError(str(offset.error))
        except Exception:
            log.exception("Notification consumer will resume from the committed offset")
        finally:
            consumer.close()
        stop.wait(1)


app = service_app("notification-service", workers=(consume,))


@app.put("/internal/v1/invitations/{runId}", dependencies=[Depends(internal)])
def prepare(runId: UUID, data: InvitationInput,
            x_demo_failure: Annotated[str | None, Header()] = None):
    run_id = str(runId)
    payload = {"runId": run_id, **data.model_dump(mode="json")}
    with engine.begin() as conn:
        lock(conn, "invitation", run_id)
        existing = get(conn, invitations, run_id)
        if existing:
            if existing["status"] == "CANCELLED" or any(existing[k] != v for k, v in payload.items()):
                raise HTTPException(409, "Invitation cancelled or payload differs")
            result = existing
        else:
            result = {**payload, "status": "DRAFT"}
            save(conn, invitations, run_id, result)
    if os.getenv("DEMO_FAILURES") == "1" and x_demo_failure == "after-draft":
        log.info("Demo timeout after committing invitation %s", run_id)
        time.sleep(2.5)
    return result


@app.delete("/internal/v1/invitations/{runId}", status_code=204, dependencies=[Depends(internal)])
def revoke(runId: UUID):
    run_id = str(runId)
    with engine.begin() as conn:
        lock(conn, "invitation", run_id)
        cancel(conn, run_id)
    log.info("Compensation DELETE committed for %s", run_id)
    return Response(status_code=204)


@app.get("/api/v1/invitations")
def list_invitations(actor: User, paging: Paging):
    with engine.connect() as conn:
        return page(conn, invitations, paging,
                    invitations.c.data["inviteeId"].as_string() == actor[0],
                    invitations.c.data["status"].as_string() == "VISIBLE")


@app.get("/api/v1/invitations/{runId}")
def get_invitation(runId: UUID, actor: User):
    with engine.connect() as conn:
        item = require(conn, invitations, runId)
        if item["status"] != "VISIBLE" or item["inviteeId"] != actor[0]:
            raise HTTPException(404, "Visible invitation not found")
        return item
