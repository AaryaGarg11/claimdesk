"""Seed and reset. Reset rebuilds the database from data/ with the original ids."""

import json

from sqlalchemy import delete

from . import loaders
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

TABLES = [
    AuditLog,
    Notification,
    StatusHistory,
    ClaimNote,
    ClaimFlag,
    ClaimDocument,
    EstimateLine,
    Claim,
    Garage,
    Policy,
]


def _clear(db):
    for model in TABLES:
        db.execute(delete(model))


def reset_to_seed(db):
    """Wipe everything and reload data/*.json exactly, preserving original ids."""
    _clear(db)
    db.flush()

    policies = {}
    for i, row in enumerate(loaders.load_policies(), start=1):
        p = Policy(id=i, **row)
        db.add(p)
        policies[row["policy_no"]] = i

    garages = {}
    for i, row in enumerate(loaders.load_garages(), start=1):
        g = Garage(id=i, **row)
        db.add(g)
        garages[row["garage_id"]] = row["garage_id"]

    db.flush()

    for i, c in enumerate(loaders.load_claims(), start=1):
        decl = c.get("declarations") or {}
        lines = c.get("estimate") or []
        gross = sum(int(x.get("amount_inr") or 0) for x in lines)
        status = c.get("status") or "SUBMITTED"
        reported = c.get("reported_at") or ""
        claim = Claim(
            id=i,
            claim_id=c["claim_id"],
            policy_id=policies[c["policy_no"]],
            garage_id=c.get("garage_id"),
            claim_type=c.get("claim_type"),
            incident_date=c.get("incident_date"),
            reported_at=reported,
            description=c.get("description") or "",
            driver_had_valid_licence=1 if decl.get("driver_had_valid_licence", True) else 0,
            alcohol_involved=1 if decl.get("alcohol_involved") else 0,
            commercial_use=1 if decl.get("commercial_use") else 0,
            cause=decl.get("cause") or "collision",
            status=status,
            status_updated_at=c.get("status_updated_at") or reported,
            created_at=reported,
            updated_at=c.get("status_updated_at") or reported,
            estimated_payable_inr=None,
            customer_pays_inr=None,
            gross_estimate_inr=gross,
            reminders_sent=int(c.get("reminders_sent") or 0),
            last_reminder_at=c.get("last_reminder_at"),
            approved_amount_inr=c.get("approved_amount_inr"),
        )
        db.add(claim)
        db.flush()

        for pos, line in enumerate(lines):
            db.add(
                EstimateLine(
                    claim_id=claim.id,
                    position=pos,
                    item=line.get("item"),
                    part_type=line.get("part_type"),
                    amount_inr=int(line.get("amount_inr") or 0),
                )
            )

        for doc in c.get("documents_submitted") or []:
            db.add(
                ClaimDocument(
                    claim_id=claim.id,
                    doc_code=doc,
                    submitted_at=reported,
                    added_by="seed",
                )
            )

        db.add(
            StatusHistory(
                claim_id=claim.id,
                from_status=None,
                to_status=status,
                actor="seed",
                reason="seeded claim",
                changed_at=claim.status_updated_at or reported,
            )
        )

    db.commit()

    return {
        "ok": True,
        "policies": db.query(Policy).count(),
        "garages": db.query(Garage).count(),
        "claims": db.query(Claim).count(),
    }
