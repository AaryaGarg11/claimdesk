"""Read the kit JSON from data/ and log any key we do not consume."""

import json
import logging

from .config import DATA_DIR

log = logging.getLogger("claimdesk.loader")

POLICY_KEYS = {
    "policy_no",
    "holder_first_name",
    "city",
    "vehicle",
    "idv_inr",
    "start_date",
    "end_date",
    "zero_dep_addon",
    "ncb_percent",
    "base_od_premium_inr",
}
VEHICLE_KEYS = {"make_model", "reg_no", "first_registration_date"}
GARAGE_KEYS = {"garage_id", "name", "city", "network"}
CLAIM_KEYS = {
    "claim_id",
    "policy_no",
    "claim_type",
    "incident_date",
    "reported_at",
    "garage_id",
    "description",
    "declarations",
    "documents_submitted",
    "estimate",
    "status",
    "status_updated_at",
    "reminders_sent",
    "last_reminder_at",
    "approved_amount_inr",
}


def _read(name):
    path = DATA_DIR / name
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _complain(name, keys, allowed):
    extra = sorted(set(keys) - allowed)
    if extra:
        log.warning("%s: unconsumed keys %s", name, extra)
    return extra


def _unwrap(raw, key):
    if isinstance(raw, dict):
        _complain("top-level", raw.keys(), {key})
        return raw.get(key, [])
    return raw


def load_policies():
    out = []
    for p in _unwrap(_read("policies.json"), "policies"):
        _complain("policy " + str(p.get("policy_no")), p.keys(), POLICY_KEYS)
        v = p.get("vehicle") or {}
        _complain("vehicle " + str(p.get("policy_no")), v.keys(), VEHICLE_KEYS)
        out.append(
            {
                "policy_no": p["policy_no"],
                "holder_first_name": p.get("holder_first_name"),
                "city": p.get("city"),
                "make_model": v.get("make_model"),
                "reg_no": v.get("reg_no"),
                "first_registration_date": v.get("first_registration_date"),
                "idv_inr": p.get("idv_inr") or 0,
                "start_date": p.get("start_date"),
                "end_date": p.get("end_date"),
                "zero_dep_addon": 1 if p.get("zero_dep_addon") else 0,
                "ncb_percent": p.get("ncb_percent") or 0,
                "base_od_premium_inr": p.get("base_od_premium_inr") or 0,
            }
        )
    return out


def load_garages():
    out = []
    for g in _unwrap(_read("garages.json"), "garages"):
        _complain("garage " + str(g.get("garage_id")), g.keys(), GARAGE_KEYS)
        out.append(
            {
                "garage_id": g["garage_id"],
                "name": g.get("name"),
                "city": g.get("city"),
                "network": 1 if g.get("network") else 0,
            }
        )
    return out


def load_claims(name="seed_claims.json"):
    out = []
    for c in _unwrap(_read(name), "claims"):
        _complain("claim " + str(c.get("claim_id")), c.keys(), CLAIM_KEYS)
        out.append(c)
    return out
