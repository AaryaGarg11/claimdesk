"""Service layer.

Each function here is deliberately shaped like an agent tool: small input,
JSON-able output, no SQLAlchemy objects escaping. Level 3 agent wiring calls
these and nothing else. Routers call the same functions.
"""

import json

from sqlalchemy import func

from . import engine, timeutil
from .models import (
    AuditLog,
    Claim,
    ClaimDocument,
    ClaimFlag,
    ClaimNote,
    EstimateLine,
    Garage,
    Notification,
    Policy,
    StatusHistory,
)


# ---------------------------------------------------------------- reads

def get_policy(db, policy_no):
    p = db.query(Policy).filter(Policy.policy_no == policy_no).first()
    if not p:
        return None
    return {
        "policy_no": p.policy_no,
        "holder_first_name": p.holder_first_name,
        "city": p.city,
        "make_model": p.make_model,
        "reg_no": p.reg_no,
        "first_registration_date": p.first_registration_date,
        "idv_inr": p.idv_inr,
        "start_date": p.start_date,
        "end_date": p.end_date,
        "zero_dep_addon": bool(p.zero_dep_addon),
        "ncb_percent": p.ncb_percent,
        "base_od_premium_inr": p.base_od_premium_inr,
    }


def find_policy_by_reg(db, reg_no):
    return db.query(Policy).filter(func.lower(Policy.reg_no) == reg_no.lower()).first()


def get_garage(db, garage_id):
    g = db.query(Garage).filter(Garage.garage_id == garage_id).first()
    if not g:
        return None
    return {
        "garage_id": g.garage_id,
        "name": g.name,
        "city": g.city,
        "network": bool(g.network),
        "cashless": bool(g.network),
    }


def _claim_row(db, claim_id):
    return (
        db.query(Claim)
        .filter((Claim.claim_id == claim_id) | (Claim.id == _maybe_int(claim_id)))
        .first()
    )


def _maybe_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return -1


def get_flags(db, claim_pk):
    rows = db.query(ClaimFlag).filter(ClaimFlag.claim_id == claim_pk).all()
    return [{"flag": r.flag, "set_by": r.set_by, "set_at": r.set_at, "reason": r.reason} for r in rows]


def get_flags_plain(db, claim_pk):
    return [r["flag"] for r in get_flags(db, claim_pk)]


def get_estimate_lines(db, claim_pk):
    rows = (
        db.query(EstimateLine)
        .filter(EstimateLine.claim_id == claim_pk)
        .order_by(EstimateLine.position, EstimateLine.id)
        .all()
    )
    return [
        {
            "id": r.id,
            "position": r.position,
            "item": r.item,
            "part_type": r.part_type,
            "amount_inr": r.amount_inr,
            "depreciation_rate_percent": r.depreciation_rate_percent,
            "net_allowed_inr": r.net_allowed_inr,
        }
        for r in rows
    ]


def get_documents(db, claim_pk):
    rows = db.query(ClaimDocument).filter(ClaimDocument.claim_id == claim_pk).all()
    return [r.doc_code for r in rows]


def claim_facts(db, claim):
    p = db.query(Policy).filter(Policy.id == claim.policy_id).first()
    g = db.query(Garage).filter(Garage.garage_id == claim.garage_id).first()
    lines = get_estimate_lines(db, claim.id)
    return {
        "claim_type": claim.claim_type,
        "incident_date": claim.incident_date,
        "reported_at": claim.reported_at,
        "network_garage": bool(g.network) if g else False,
        "idv_inr": p.idv_inr if p else None,
        "ncb_percent": p.ncb_percent if p else None,
        "zero_dep_addon": bool(p.zero_dep_addon) if p else False,
        "start_date": p.start_date if p else None,
        "end_date": p.end_date if p else None,
        "gross_estimate_inr": sum(l["amount_inr"] for l in lines),
        "documents_submitted": get_documents(db, claim.id),
        "declarations": {
            "driver_had_valid_licence": bool(claim.driver_had_valid_licence),
            "alcohol_involved": bool(claim.alcohol_involved),
            "commercial_use": bool(claim.commercial_use),
            "cause": claim.cause,
        },
    }


def calc_payout(db, claim):
    """L1 returns the stored value; L2 computes it from the decision."""
    gross = claim.gross_estimate_inr
    payable = claim.estimated_payable_inr
    return {
        "gross_estimate_inr": gross,
        "estimated_payable_inr": payable,
        "customer_pays_inr": None if payable is None or gross is None else gross - payable,
    }


def get_claim(db, claim_id, now_dt=None):
    c = _claim_row(db, claim_id)
    if not c:
        return None
    if now_dt is None:
        now_dt = timeutil.now_naive()
    p = db.query(Policy).filter(Policy.id == c.policy_id).first()
    g = get_garage(db, c.garage_id)
    history = (
        db.query(StatusHistory)
        .filter(StatusHistory.claim_id == c.id)
        .order_by(StatusHistory.changed_at, StatusHistory.id)
        .all()
    )
    notes = (
        db.query(ClaimNote)
        .filter(ClaimNote.claim_id == c.id)
        .order_by(ClaimNote.created_at)
        .all()
    )
    audit = (
        db.query(AuditLog)
        .filter(AuditLog.claim_id == c.id)
        .order_by(AuditLog.created_at, AuditLog.id)
        .all()
    )
    outbox = (
        db.query(Notification)
        .filter(Notification.claim_id == c.id)
        .order_by(Notification.id)
        .all()
    )
    decision = None
    if c.engine_decision:
        try:
            decision = json.loads(c.engine_decision)
        except ValueError:
            decision = None
    return {
        "id": c.id,
        "claim_id": c.claim_id,
        "policy_no": p.policy_no if p else None,
        "holder_first_name": p.holder_first_name if p else None,
        "city": p.city if p else None,
        "make_model": p.make_model if p else None,
        "reg_no": p.reg_no if p else None,
        "idv_inr": p.idv_inr if p else None,
        "ncb_percent": p.ncb_percent if p else None,
        "zero_dep_addon": bool(p.zero_dep_addon) if p else False,
        "claim_type": c.claim_type,
        "incident_date": c.incident_date,
        "reported_at": c.reported_at,
        "description": c.description,
        "garage": g,
        "declarations": {
            "driver_had_valid_licence": bool(c.driver_had_valid_licence),
            "alcohol_involved": bool(c.alcohol_involved),
            "commercial_use": bool(c.commercial_use),
            "cause": c.cause,
        },
        "status": c.status,
        "status_updated_at": c.status_updated_at,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
        "estimated_payable_inr": c.estimated_payable_inr,
        "customer_pays_inr": (
            None if c.estimated_payable_inr is None or c.gross_estimate_inr is None
            else c.gross_estimate_inr - c.estimated_payable_inr
        ),
        "gross_estimate_inr": c.gross_estimate_inr,
        "approved_amount_inr": c.approved_amount_inr,
        "reminders_sent": c.reminders_sent or 0,
        "last_reminder_at": c.last_reminder_at,
        "flags": get_flags_plain(db, c.id),
        "flag_details": get_flags(db, c.id),
        "documents_submitted": get_documents(db, c.id),
        "documents_required": engine.required_documents(c.claim_type),
        "documents_missing": engine.missing_documents(c.claim_type, get_documents(db, c.id)),
        "estimate_lines": get_estimate_lines(db, c.id),
        "decision": decision,
        "status_history": [
            {
                "from_status": h.from_status,
                "to_status": h.to_status,
                "actor": h.actor,
                "reason": h.reason,
                "changed_at": h.changed_at,
            }
            for h in history
        ],
        "notes": [
            {
                "body": n.body,
                "author": n.author,
                "is_internal": bool(n.is_internal),
                "created_at": n.created_at,
            }
            for n in notes
        ],
        "audit": [
            {
                "actor": a.actor,
                "action": a.action,
                "detail": _json(a.detail_json),
                "created_at": a.created_at,
            }
            for a in audit
        ],
        "outbox": [_notif_row(n) for n in outbox],
        "sla": timeutil.sla_block(c, now_dt),
        "priority": priority_for(c, now_dt),
    }


def _json(s):
    try:
        return json.loads(s or "{}")
    except ValueError:
        return {}


def _notif_row(n):
    return {
        "id": n.id,
        "template": n.template,
        "status": n.status,
        "created_at": n.created_at,
        "payload": _json(n.payload_json),
    }


# ---------------------------------------------------------------- priority

TIER = {
    "SENIOR_REVIEW": 2,
    "MANUAL_REVIEW": 3,
    "REJECT_RECOMMENDED": 4,
    "CUSTOMER_CONFIRMATION_PENDING": 5,
    "DOCS_PENDING": 6,
    "FAST_TRACK_APPROVED": 7,
    "APPROVED": 7,
    "SETTLED": 8,
    "REJECTED": 8,
    "AUTO_CLOSED": 8,
    "WITHDRAWN": 8,
    "SUBMITTED": 7,
}

TIER_LABEL = {
    1: "SLA breach",
    2: "senior review",
    3: "manual review",
    4: "rejection to confirm",
    5: "customer decision",
    6: "awaiting documents",
    7: "to approve",
    8: "closed",
}


def priority_for(claim, now_dt):
    sla = timeutil.sla_block(claim, now_dt)
    tier = 1 if sla["breached"] else TIER.get(claim.status, 7)
    if tier == 1:
        reason = "SLA breached: %sh in status" % sla["age_hours"]
    else:
        reason = "%s for %sh" % (TIER_LABEL.get(tier, "queue"), sla["age_hours"])
    return {"tier": tier, "label": TIER_LABEL.get(tier, "queue"), "reason": reason}


def list_claims(db, filters, now_dt):
    q = db.query(Claim)
    if filters.get("status"):
        wanted = [s.strip().upper() for s in filters["status"].split(",") if s.strip()]
        q = q.filter(Claim.status.in_(wanted))
    if filters.get("type"):
        q = q.filter(Claim.claim_type == filters["type"])
    if filters.get("garage"):
        q = q.filter(Claim.garage_id == filters["garage"])
    if filters.get("search"):
        s = filters["search"].strip()
        q = q.join(Policy, Policy.id == Claim.policy_id).filter(
            (Claim.claim_id.ilike("%" + s + "%"))
            | (Policy.policy_no.ilike("%" + s + "%"))
            | (Policy.reg_no.ilike("%" + s + "%"))
        )
    rows = q.all()
    if filters.get("flag"):
        want = filters["flag"].upper()
        rows = [c for c in rows if want in get_flags_plain(db, c.id)]
    out = []
    for c in rows:
        pr = priority_for(c, now_dt)
        p = db.query(Policy).filter(Policy.id == c.policy_id).first()
        out.append(
            {
                "id": c.id,
                "claim_id": c.claim_id,
                "policy_no": p.policy_no if p else None,
                "reg_no": p.reg_no if p else None,
                "holder_first_name": p.holder_first_name if p else None,
                "claim_type": c.claim_type,
                "incident_date": c.incident_date,
                "garage_id": c.garage_id,
                "status": c.status,
                "status_updated_at": c.status_updated_at,
                "estimated_payable_inr": c.estimated_payable_inr,
                "customer_pays_inr": (
                    None if c.estimated_payable_inr is None or c.gross_estimate_inr is None
                    else c.gross_estimate_inr - c.estimated_payable_inr
                ),
                "gross_estimate_inr": c.gross_estimate_inr,
                "flags": get_flags_plain(db, c.id),
                "priority": pr,
                "sla": timeutil.sla_block(c, now_dt),
            }
        )
    out.sort(key=lambda r: (r["priority"]["tier"], r["status_updated_at"] or ""))
    return out


# ---------------------------------------------------------------- writes

def audit(db, claim_pk, actor, action, detail, at):
    db.add(AuditLog(claim_id=claim_pk, actor=actor, action=action,
                    detail_json=json.dumps(detail or {}), created_at=at))


def write_notification(db, claim_pk, template, policy_no, payload, at):
    db.add(Notification(claim_id=claim_pk, template=template, policy_no=policy_no,
                        payload_json=json.dumps(payload or {}), status="sent", created_at=at))


def draft_customer_message(claim_status, claim_id, extra=None):
    """L1 templates. L2 keeps the same shape, richer bodies."""
    base = {"ACK": "We have received claim %s." % claim_id}
    body = base.get(claim_status, "Update on claim %s." % claim_id)
    if extra:
        body = body + " " + extra
    return {"template": claim_status, "body": body}
