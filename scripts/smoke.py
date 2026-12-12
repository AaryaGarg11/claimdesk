"""Smoke test: file a claim, see it in the queue, reset, confirm it's gone.

    python scripts/smoke.py [http://localhost:8000]
"""

import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
CLAIM_ID = "SMOKE-1"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        text = r.read().decode()
    return json.loads(text) if text else None


def main():
    print("health:", call("GET", "/api/health"))
    call("POST", "/api/admin/reset", {})

    payload = {
        "claim_id": CLAIM_ID,
        "policy_no": "MP-1001",
        "claim_type": "accident",
        "incident_date": "2026-12-11",
        "reported_at": "2026-12-12T10:00:00",
        "garage_id": "G-01",
        "description": "Rear bumper hit in a car park.",
        "declarations": {
            "driver_had_valid_licence": True,
            "alcohol_involved": False,
            "commercial_use": False,
            "cause": "collision",
        },
        "documents_submitted": ["RC", "DRIVING_LICENCE", "PHOTOS"],
        "estimate": [
            {"item": "Rear bumper", "part_type": "plastic", "amount_inr": 7000},
            {"item": "Paint", "part_type": "paint", "amount_inr": 3000},
        ],
    }
    res = call("POST", "/api/claims", payload)
    print("filed:", res)
    assert res["claim_id"] == CLAIM_ID, "claim_id was not echoed"
    assert isinstance(res["estimated_payable_inr"], int), "engine must return a payout estimate"
    assert "ACK" in res["notifications"], "ACK must be sent on every filing"
    assert res["status"] in (
        "DOCS_PENDING",
        "MANUAL_REVIEW",
        "FAST_TRACK_APPROVED",
        "SENIOR_REVIEW",
    ), "unexpected triage status"

    queue = call("GET", "/api/claims")
    ids = [c["claim_id"] for c in queue]
    assert CLAIM_ID in ids, "filed claim is not in the ops queue"
    print("queue contains %s (%d claims)" % (CLAIM_ID, len(ids)))

    detail = call("GET", "/api/claims/" + CLAIM_ID)
    assert detail["status"] == res["status"]

    # ops round trip: note + status change must be audited
    call(
        "POST",
        "/api/claims/%s/notes" % CLAIM_ID,
        {"body": "Smoke test note", "actor": "ops:smoke"},
    )
    call(
        "PATCH",
        "/api/claims/%s/status" % CLAIM_ID,
        {"status": "MANUAL_REVIEW", "reason": "smoke test", "actor": "ops:smoke"},
    )
    detail = call("GET", "/api/claims/" + CLAIM_ID)
    assert detail["status"] == "MANUAL_REVIEW"
    assert any(n["body"] == "Smoke test note" for n in detail["notes"])
    assert detail["status_history"][-1]["from_status"] == res["status"]

    reset = call("POST", "/api/admin/reset", {})
    print("reset:", reset)
    ids = [c["claim_id"] for c in call("GET", "/api/claims")]
    assert CLAIM_ID not in ids, "reset did not clear the filed claim"
    assert len(ids) == 13, "reset did not restore the 13 seed claims"
    print("SMOKE PASS: filed, queued, audited, reset.")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as e:
        print("Could not reach the API at %s: %s" % (BASE, e))
        sys.exit(1)
