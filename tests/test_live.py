import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml
from jsonschema import Draft4Validator, FormatChecker

pytestmark = pytest.mark.skipif(os.getenv("RUNROUTE_LIVE") != "1", reason="requires Docker Compose")
BASE = os.getenv("RUNROUTE_URL", "http://127.0.0.1:8080")
SERVICES = {"profile", "route", "group-run", "notification", "gateway",
            "postgres", "kafka", "kafka-init", "kafka-ui"}
ROUTE = "00000000-0000-4000-8000-000000000001"
ORGANIZER = "00000000-0000-4000-8000-000000000002"
INVITEE = "00000000-0000-4000-8000-000000000003"
RUNS = "/api/v1/group-runs"
INVITATIONS = "/api/v1/invitations"
ROUTES = "/api/v1/routes"
PROFILE = "/api/v1/profiles/me"
TOKENS = {role: os.getenv(f"{role.upper()}_TOKEN", f"demo-{role}")
          for role in ("organizer", "invitee", "admin", "service")}


def compose(*args, check=True):
    return subprocess.run(["docker", "compose", *args], check=check, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120)


def sql(database, query):
    return compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", database, "-Atc", query).stdout.strip()


def record(database, table, row_id):
    return json.loads(sql(database, f"select data from {table} where id='{row_id}'") or "null")


@lru_cache
def spec(service):
    return yaml.safe_load(Path(f"api/lab4/{service}-service.yaml").read_text(encoding="utf-8"))


def validate(document, schema, value):
    Draft4Validator({"components": document["components"], **schema},
                    format_checker=FormatChecker()).validate(value)


def checked(response, service, path, method, status):
    assert response.status_code == status, response.text
    if status == 204:
        assert not response.content
        return None
    content = spec(service)["paths"][path][method]["responses"][str(status)]["content"]
    media = response.headers["content-type"].split(";")[0]
    value = response.json()
    validate(spec(service), content[media]["schema"], value)
    return value


def request(method, path, role="organizer", **kwargs):
    headers = kwargs.pop("headers", {})
    if role:
        headers["Authorization"] = f"Bearer {TOKENS[role]}"
    return httpx.request(method, BASE + path, headers=headers, timeout=15, **kwargs)


def internal_request(service, method, path, payload=None):
    script = (
        "import httpx,json,sys; "
        "r=httpx.request(sys.argv[1], 'http://'+sys.argv[2]+':8000'+sys.argv[3], "
        "json=json.loads(sys.argv[4]), headers={'Authorization':'Bearer '+sys.argv[5]}); "
        "print(json.dumps([r.status_code,dict(r.headers),r.text]))"
    )
    output = compose("exec", "-T", "group-run", "python", "-c", script,
                     method, service, path, json.dumps(payload), TOKENS["service"]).stdout
    status, headers, body = json.loads(output)
    return httpx.Response(status, headers=headers, content=body.encode())


def wait_for(check, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        result = check()
        if result:
            return result
        time.sleep(0.2)
    pytest.fail("Condition was not reached before timeout")


def next_run():
    return {"routeId": ROUTE, "inviteeId": INVITEE,
            "startsAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace("+00:00", "Z")}


def begin_run(payload, key, fail=False):
    headers = {"Idempotency-Key": key}
    if fail:
        headers["X-Demo-Failure"] = "after-draft"
    return request("POST", RUNS, headers=headers, json=payload)


def test_containers_gateway_and_isolation():
    rows = [json.loads(row) for row in compose("ps", "--all", "--format", "json").stdout.splitlines()]
    by_service = {row["Service"]: row for row in rows if row["Service"] in SERVICES}
    assert set(by_service) == SERVICES
    initializer = by_service.pop("kafka-init")
    assert initializer["State"] == "exited" and initializer["ExitCode"] == 0
    assert all(row["Health"] == "healthy" for row in by_service.values())
    published = {row["Service"] for row in by_service.values()
                 if any(port["PublishedPort"] for port in row["Publishers"] or [])}
    assert published == {"gateway", "kafka-ui"}
    ui = os.getenv("RUNROUTE_KAFKA_UI_URL", "http://127.0.0.1:8081")
    assert httpx.get(ui + "/actuator/health", timeout=10).json()["status"] == "UP"
    for topic in ("runroute.group-runs.v1", "runroute.group-runs.invalid.v1"):
        response = httpx.get(f"{ui}/api/clusters/runroute/topics/{topic}", timeout=10)
        assert response.status_code == 200, response.text
        assert response.json()["name"] == topic
    assert request("GET", "/health").json() == {"status": "ok"}
    response = request("GET", f"/internal/v1/routes/{ROUTE}", role="service")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    command = [
        "exec", "-T", "profile", "python", "-c",
        "import os,psycopg; psycopg.connect(os.environ['DATABASE_URL'].replace("
        "'postgresql+psycopg','postgresql').rsplit('/',1)[0]+'/route')",
    ]
    cross_db = compose(*command, check=False)
    assert cross_db.returncode != 0
    assert "permission denied for database" in cross_db.stderr


def test_catalog_profiles_and_preview():
    original = checked(request("GET", PROFILE), "profile", PROFILE, "get", 200)
    update = {field: original[field] for field in ("displayName", "activity", "active")}
    try:
        for _ in range(2):
            changed = checked(request("PUT", PROFILE, json={**update, "activity": "WALK"}),
                              "profile", PROFILE, "put", 200)
            assert changed["activity"] == "WALK"
        assert checked(internal_request("profile", "GET", f"/internal/v1/profiles/{ORGANIZER}"),
                       "profile", "/internal/v1/profiles/{userId}", "get", 200) == changed
        preview_path = f"{ROUTES}/preview"
        start = {"latitude": 47.2, "longitude": 39.7}
        finish = {"latitude": 47.21, "longitude": 39.71}
        preview = checked(request("POST", preview_path, json={"start": start, "finish": finish}),
                          "route", preview_path, "post", 200)
        assert preview == {"geometry": [start, finish], "activity": "WALK", "simulated": True}
        checked(request("POST", preview_path, json={"start": start, "finish": start}),
                "route", preview_path, "post", 400)
    finally:
        request("PUT", PROFILE, json=update).raise_for_status()

    checked(request("GET", ROUTES), "route", ROUTES, "get", 200)
    checked(request("GET", f"{ROUTES}/{ROUTE}"), "route", ROUTES + "/{routeId}", "get", 200)
    checked(internal_request("route", "GET", f"/internal/v1/routes/{ROUTE}"),
            "route", "/internal/v1/routes/{routeId}", "get", 200)
    body = {"name": "Integration route", "distanceMeters": 1500, "surface": "DIRT", "active": True}
    headers = {"Idempotency-Key": str(uuid4())}
    checked(request("POST", ROUTES, json=body, headers=headers.copy()), "route", ROUTES, "post", 403)
    responses = [request("POST", ROUTES, "admin", json=body, headers=headers.copy()) for _ in range(2)]
    assert checked(responses[0], "route", ROUTES, "post", 201) == responses[1].json()
    checked(request("POST", ROUTES, "admin", json={**body, "active": False}, headers=headers.copy()),
            "route", ROUTES, "post", 409)
    checked(request("GET", ROUTES, role=None), "route", ROUTES, "get", 401)
    checked(request("GET", ROUTES + "?size=101"), "route", ROUTES, "get", 400)


def state(run_id):
    return {table: record(db, table, run_id) for db, table in (
        ("group_run", "group_runs"), ("group_run", "saga_operations"),
        ("notification", "invitations"),
    )}


def event_for(run_id, event_type):
    row = sql("group_run", "select data from outbox_messages "
              f"where data->'event'->>'correlationId'='{run_id}' and data->>'sent'='true'")
    if row:
        event = json.loads(row)["event"]
        if event["eventType"] == event_type and record("notification", "processed_events", event["eventId"]):
            schema = "GroupRunConfirmed" if event_type.endswith(".confirmed") else "GroupRunCancelled"
            for service in ("notification", "group-run"):
                document = spec(service)
                validate(document, document["components"]["schemas"][schema], event)
            asyncapi = yaml.safe_load(Path("api/lab4/asyncapi.yaml").read_text(encoding="utf-8"))
            validate(asyncapi, asyncapi["components"]["messages"][schema]["payload"], event)
            return event
    return None


def publish_event(event):
    script = (
        "import json,sys; from services.common import broker; "
        "print(broker.publish(broker.producer(), json.loads(sys.argv[1]))[1])"
    )
    return int(compose("exec", "-T", "group-run", "python", "-c", script,
                       json.dumps(event)).stdout)


def replay_event(event):
    offset = publish_event(event)
    # Kafka's committed offset is the next offset to read.
    def committed():
        output = compose(
            "exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
            "--bootstrap-server", "kafka:9092", "--group", "runroute-notification-v1", "--describe",
        ).stdout
        return any(len(fields) >= 4 and fields[1] == "runroute.group-runs.v1"
                   and fields[3].isdigit() and int(fields[3]) > offset
                   for fields in map(str.split, output.splitlines()))

    wait_for(committed)
    assert sql("notification", f"select count(*) from processed_events where id='{event['eventId']}'") == "1"


def ui_record(event_id):
    ui = os.getenv("RUNROUTE_KAFKA_UI_URL", "http://127.0.0.1:8081")
    url = f"{ui}/api/clusters/runroute/topics/runroute.group-runs.v1/messages/v2"
    with httpx.stream("GET", url, params={"limit": 30}, timeout=15) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            item = json.loads(line.removeprefix("data:"))
            if item["type"] == "MESSAGE":
                row = item["message"]
                event = json.loads(row["value"])
                if event["eventId"] == event_id:
                    return {"key": row["key"], "event": event}
    pytest.fail(f"Kafka UI did not return event {event_id}")


def kafka_record(event):
    script = """import json,sys,time
from confluent_kafka import Consumer, TopicPartition
from services.common import broker
import os

c = Consumer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
              "group.id": "runroute-verification", "enable.auto.commit": False})
p = TopicPartition(broker.TOPIC, 0)
low, high = c.get_watermark_offsets(p, timeout=5)
p.offset = max(low, high - 100)
c.assign([p])
try:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        msg = c.poll(0.5)
        if msg is not None and not msg.error():
            body = json.loads(msg.value())
            if body["eventId"] == sys.argv[1]:
                print(json.dumps({"key": msg.key().decode(), "event": body}))
                break
finally:
    c.close()
"""
    output = compose("exec", "-T", "group-run", "python", "-c", script, event["eventId"]).stdout
    return json.loads(output)


@pytest.mark.parametrize("fail", [False, True], ids=["success", "compensation"])
def test_saga_and_duplicate_delivery(fail):
    payload = next_run()
    key = str(uuid4())
    matches = f"where data->'request'->'body'->>'startsAt'='{payload['startsAt']}'"
    assert sql("group_run", f"select count(*) from idempotency_records {matches}") == "0"
    before = {
        table: sql(db, f"select count(*) from {table} where data->>'startsAt'='{payload['startsAt']}'")
        for db, table in (("group_run", "group_runs"), ("notification", "invitations"))
    }
    assert before == {"group_runs": "0", "invitations": "0"}
    print("BEFORE", json.dumps(before))
    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(lambda _: begin_run(payload, key, fail), range(4)))
    initial = checked(responses[0], "group-run", RUNS, "post", 202)
    assert initial["status"] == "PENDING"
    assert all(resp.status_code == 202 and resp.json() == initial for resp in responses)
    run_id = initial["id"]
    assert sql("group_run", f"select count(*) from idempotency_records {matches}") == "1"
    if fail:
        wait_for(lambda: (record("notification", "invitations", run_id) or {}).get("status") == "DRAFT")
        print("DRAFT", json.dumps(state(run_id), ensure_ascii=True))
    event_type = "group-run.cancelled" if fail else "group-run.confirmed"
    event = wait_for(lambda: event_for(run_id, event_type))
    final = state(run_id)
    print("FINAL", json.dumps(final, ensure_ascii=True))
    assert final["saga_operations"]["phase"] == "DONE"
    assert final["group_runs"]["status"] == ("CANCELLED" if fail else "CONFIRMED")
    assert final["invitations"]["status"] == ("CANCELLED" if fail else "VISIBLE")
    if fail:
        assert final["group_runs"]["reason"] == "INVITATION_TIMEOUT"
        assert f"Compensation DELETE committed for {run_id}" in compose("logs", "notification").stdout

    actual = kafka_record(event)
    assert actual == {"key": run_id, "event": event}
    assert ui_record(event["eventId"]) == actual
    print("KAFKA", json.dumps(actual))
    replay_event(event)
    if fail:
        late = {**event, "eventType": "group-run.confirmed", "eventId": str(uuid4()),
                "payload": {key: value for key, value in event["payload"].items() if key != "reason"}}
        script = ("import sys; from services.notification.app import event_model, process_event; "
                  "process_event(event_model.validate_json(sys.argv[1]))")
        compose("exec", "-T", "notification", "python", "-c", script, json.dumps(late))
        assert record("notification", "processed_events", late["eventId"])
    assert state(run_id) == final
    replay = checked(begin_run(payload, key, fail), "group-run", RUNS, "post", 202)
    assert replay == initial
    checked(begin_run({**payload, "routeId": str(uuid4())}, key, fail), "group-run", RUNS, "post", 409)

    checked(request("GET", f"{RUNS}/{run_id}"), "group-run", RUNS + "/{runId}", "get", 200)
    checked(request("GET", RUNS), "group-run", RUNS, "get", 200)
    checked(internal_request("group-run", "GET", f"/internal/v1/group-runs/{run_id}"),
            "group-run", "/internal/v1/group-runs/{runId}", "get", 200)
    checked(request("GET", f"{INVITATIONS}/{run_id}", "invitee"), "notification",
            INVITATIONS + "/{runId}", "get", 404 if fail else 200)
    checked(request("GET", INVITATIONS, "invitee"), "notification", INVITATIONS, "get", 200)


def test_notification_tombstone_blocks_late_put():
    run_id = str(uuid4())
    path = "/internal/v1/invitations/{runId}"
    concrete = path.format(runId=run_id)
    payload = {**next_run(), "organizerId": ORGANIZER}
    draft = checked(internal_request("notification", "PUT", concrete, payload),
                    "notification", path, "put", 200)
    repeat = checked(internal_request("notification", "PUT", concrete, payload),
                     "notification", path, "put", 200)
    assert draft == repeat and draft["status"] == "DRAFT"
    for _ in range(2):
        checked(internal_request("notification", "DELETE", concrete), "notification", path, "delete", 204)
    checked(internal_request("notification", "PUT", concrete, payload), "notification", path, "put", 409)
    assert record("notification", "invitations", run_id)["status"] == "CANCELLED"
    tombstone_id = str(uuid4())
    tombstone = path.format(runId=tombstone_id)
    checked(internal_request("notification", "DELETE", tombstone), "notification", path, "delete", 204)
    checked(internal_request("notification", "PUT", tombstone, payload), "notification", path, "put", 409)
    assert record("notification", "invitations", tombstone_id) == {
        "runId": tombstone_id, "status": "CANCELLED",
    }


def test_unavailability_and_restart_persistence():
    initial = checked(begin_run(next_run(), str(uuid4())), "group-run", RUNS, "post", 202)
    run_id = initial["id"]
    wait_for(lambda: event_for(run_id, "group-run.confirmed"))
    compose("stop", "route")
    try:
        checked(request("GET", ROUTES), "route", ROUTES, "get", 503)
        outage = checked(begin_run(next_run(), str(uuid4())), "group-run", RUNS, "post", 202)
        failure = wait_for(lambda: event_for(outage["id"], "group-run.cancelled"))
        assert failure["payload"]["reason"] == "ROUTE_UNAVAILABLE"
    finally:
        compose("start", "route")
        wait_for(lambda: request("GET", ROUTES).status_code == 200)
    compose("restart", "postgres", "group-run", "notification", "kafka")
    wait_for(lambda: request("GET", f"{INVITATIONS}/{run_id}", "invitee").status_code == 200)
    assert request("GET", f"{RUNS}/{run_id}").json()["status"] == "CONFIRMED"
    assert record("notification", "invitations", run_id)["status"] == "VISIBLE"

def test_outbox_recovers_after_kafka_outage():
    compose("stop", "kafka")
    try:
        initial = checked(begin_run(next_run(), str(uuid4())), "group-run", RUNS, "post", 202)
        run_id = initial["id"]
        wait_for(lambda: request("GET", f"{RUNS}/{run_id}").json().get("status") == "CONFIRMED")
        assert record("notification", "invitations", run_id)["status"] == "DRAFT"
        assert sql("group_run", "select data->>'sent' from outbox_messages "
                   f"where data->'event'->>'correlationId'='{run_id}'") == "false"
    finally:
        compose("start", "kafka")
    assert wait_for(lambda: event_for(run_id, "group-run.confirmed"), seconds=60)
    checked(request("GET", f"{INVITATIONS}/{run_id}", "invitee"), "notification",
            INVITATIONS + "/{runId}", "get", 200)
