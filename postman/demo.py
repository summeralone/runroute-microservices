"""Repeatable HTTP demonstration through the gateway."""
import argparse
import os
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

ROUTE = "00000000-0000-4000-8000-000000000001"
INVITEE = "00000000-0000-4000-8000-000000000003"


def send(client, method, path, status, role="organizer", *, headers=None, body=None, show=True):
    token = os.getenv(f"{role.upper()}_TOKEN", f"demo-{role}") if role else ""
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    response = client.request(method, path, headers=auth | (headers or {}), json=body)
    if response.status_code != status:
        raise SystemExit(f"{method} {path}: expected {status}, got {response.status_code}: {response.text}")
    if show:
        print(method, path, status, response.text)
    return response.json()


def run_scenario(client, fail):
    runs = "/api/v1/group-runs"
    invitations = "/api/v1/invitations"
    headers = {"Idempotency-Key": str(uuid4())}
    if fail:
        headers["X-Demo-Failure"] = "after-draft"
    body = {"routeId": ROUTE, "inviteeId": INVITEE,
            "startsAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}
    initial = send(client, "POST", runs, 202, headers=headers, body=body)
    repeated = send(client, "POST", runs, 202, headers=headers, body=body)
    assert repeated == initial
    send(client, "POST", runs, 409, headers=headers, body={**body, "routeId": str(uuid4())})

    run_id = initial["id"]
    final_status = "CANCELLED" if fail else "CONFIRMED"
    for _ in range(60):
        run = send(client, "GET", f"{runs}/{run_id}", 200, show=False)
        if run["status"] == final_status:
            invitation = client.get(
                f"{invitations}/{run_id}",
                headers={"Authorization": f"Bearer {os.getenv('INVITEE_TOKEN', 'demo-invitee')}"},
            )
            if fail or invitation.status_code == 200:
                break
        time.sleep(0.5)
    else:
        raise SystemExit(f"Run {run_id} did not reach {final_status} with expected invitation state")
    send(client, "GET", f"{runs}/{run_id}", 200)
    send(client, "GET", f"{invitations}/{run_id}", 404 if fail else 200, "invitee")
    print("Inspect the database rows for runId", run_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-failure", action="store_true")
    parser.add_argument("--url", default=os.getenv("RUNROUTE_URL", "http://127.0.0.1:8080"))
    options = parser.parse_args()
    with httpx.Client(base_url=options.url, timeout=10) as client:
        send(client, "GET", "/health", 200, None)
        send(client, "GET", "/api/v1/profiles/me", 200)
        send(client, "GET", "/api/v1/routes", 200)
        send(client, "GET", f"/api/v1/routes/{ROUTE}", 200)
        start = {"latitude": 47.2, "longitude": 39.7}
        finish = {"latitude": 47.21, "longitude": 39.71}
        send(client, "POST", "/api/v1/routes/preview", 200, body={"start": start, "finish": finish})
        send(client, "POST", "/api/v1/routes/preview", 400, body={"start": start, "finish": start})
        run_scenario(client, fail=False)
        if options.with_failure:
            run_scenario(client, fail=True)
        send(client, "GET", "/api/v1/invitations", 200, "invitee")
        send(client, "GET", "/api/v1/group-runs", 200)
        send(client, "GET", "/api/v1/routes", 401, None)


if __name__ == "__main__":
    main()
