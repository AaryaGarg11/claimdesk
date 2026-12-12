import json
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from . import engine, services, timeutil
from .config import API_PORT, CUSTOMER_URL, OPS_URL
from .db import Base, engine as db_engine, get_db
from .models import (
    AuditLog,
    Claim,
    ClaimDocument,
    ClaimNote,
    EstimateLine,
    Garage,
    Notification,
    Policy,
    StatusHistory,
)
from .schemas import (
    ActorOnly,
    ClaimCreate,
    EstimateReplace,
    NoteCreate,
    SlaRequest,
    StatusChange,
)
from .seed import reset_to_seed
from .sla import run_sla

app = FastAPI(title="ClaimDesk API", version="1.0.0")
Base.metadata.create_all(bind=db_engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[CUSTOMER_URL, OPS_URL, "http://127.0.0.1:3000", "http://127.0.0.1:3001"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup():
    Base.metadata.create_all(bind=db_engine)
    db = next(get_db())
    try:
        if db.query(Policy).count() == 0:
            reset_to_seed(db)
    finally:
        db.close()


# ---------------------------------------------------------------- health

@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {
        "ok": True,
        "service": "claimdesk-api",
        "policies": db.query(Policy).count(),
        "garages": db.query(Garage).count(),
        "claims": db.query(Claim).count(),
        "engine_level": 1,
    }


# ---------------------------------------------------------------- admin

@app.post("/api/admin/reset")
def admin_reset(db: Session = Depends(get_db)):
    return reset_to_seed(db)


@app.post("/api/admin/run-sla")
def admin_run_sla(body: Optional[SlaRequest] = None, db: Session = Depends(get_db)):
    try:
        now = timeutil.parse(body.now) if body and body.now else timeutil.now_naive()
        actions = run_sla(db, now, timeutil)
        return {"actions": actions, "now": timeutil.fmt(now)}
    except Exception as exc:  # never 500 on this endpoint
        return {"actions": [], "error": str(exc)}


# ---------------------------------------------------------------- catalog

@app.get("/api/policies")
def list_policies(db: Session = Depends(get_db)):
    rows = db.query(Policy).order_by(Policy.id).all()
    return [services.get_policy(db, p.policy_no) for p in rows]


@app.get("/api/garages")
def list_garages(db: Session = Depends(get_db)):
    rows = db.query(Garage).order_by(Garage.id).all()
    return [services.get_garage(db, g.garage_id) for g in rows]


def _resolve_policy(db, policy_no=None, reg_no=None):
    if policy_no:
        p = db.query(Policy).filter(Policy.policy_no == policy_no).first()
        if p:
            return p
    if reg_no:
        p = services.find_policy_by_reg(db, reg_no)
        if p:
            return p
    return None


@app.get("/api/policies/lookup")
def lookup_policy(policy_no: str = "", reg_no: str = "", db: Session = Depends(get_db)):
    p = _resolve_policy(db, policy_no, reg_no)
    if not p:
        raise HTTPException(status_code=404, detail="No policy matches those details.")
    if policy_no and reg_no and p.policy_no.lower() != policy_no.lower():
        raise HTTPException(status_code=404, detail="That registration does not match this policy.")
    return services.get_policy(db, p.policy_no)


# ---------------------------------------------------------------- create

def _next_claim_id(db):
    rows = db.query(Claim.claim_id).all()
    biggest = 0
    for (cid,) in rows:
        try:
            biggest = max(biggest, int(str(cid).split("-")[-1]))
        except ValueError:
            continue
    return "CL-%04d" % (biggest + 1)


def _build_claim(db, body: ClaimCreate, persist: bool, now):
    p = _resolve_policy(db, body.policy_no)
    if not p:
        raise HTTPException(status_code=400, detail="Unknown policy_no: %s" % body.policy_no)
    if body.garage_id:
        g = db.query(Garage).filter(Garage.garage_id == body.garage_id).first()
        if not g:
            raise HTTPException(status_code=400, detail="Unknown garage_id: %s" % body.garage_id)

    lines = [l for l in body.estimate]
    gross = sum(int(l.amount_inr or 0) for l in lines)
    claim_id = body.claim_id or _next_claim_id(db)
    reported = body.reported_at or timeutil.fmt(now)
    decl = body.declarations

    facts = {
        "claim_type": body.claim_type,
        "incident_date": body.incident_date,
        "reported_at": reported,
        "network_garage": bool(g.network) if body.garage_id else False,
        "idv_inr": p.idv_inr,
        "ncb_percent": p.ncb_percent,
        "zero_dep_addon": bool(p.zero_dep_addon),
        "start_date": p.start_date,
        "end_date": p.end_date,
        "gross_estimate_inr": gross,
        "documents_submitted": body.documents_submitted,
        "declarations": decl.model_dump(),
    }
    decision = engine.decide(facts, now)

    if not persist:
        missing = engine.missing_documents(body.claim_type, body.documents_submitted)
        return {
            "claim_id": claim_id,
            "status": decision.status,
            "flags": decision.flags,
            "estimated_payable_inr": decision.estimated_payable_inr,
            "customer_pays_inr": decision.customer_pays_inr,
            "missing_documents": missing,
            "notifications": decision.notifications,
            "gross_estimate_inr": gross,
            "documents_required": engine.required_documents(body.claim_type),
            "garage": services.get_garage(db, body.garage_id) if body.garage_id else None,
            "decision": decision.as_dict(),
            "preview": True,
        }

    c = Claim(
        claim_id=claim_id,
        policy_id=p.id,
        garage_id=body.garage_id,
        claim_type=body.claim_type,
        incident_date=body.incident_date,
        reported_at=reported,
        description=body.description or "",
        driver_had_valid_licence=1 if decl.driver_had_valid_licence else 0,
        alcohol_involved=1 if decl.alcohol_involved else 0,
        commercial_use=1 if decl.commercial_use else 0,
        cause=decl.cause,
        status=decision.status,
        status_updated_at=timeutil.fmt(now),
        created_at=timeutil.fmt(now),
        updated_at=timeutil.fmt(now),
        estimated_payable_inr=decision.estimated_payable_inr,
        customer_pays_inr=(
            None if decision.estimated_payable_inr is None
            else gross - decision.estimated_payable_inr
        ),
        gross_estimate_inr=gross,
        engine_rule=decision.rule,
        engine_decision=json.dumps(decision.as_dict()),
        engine_ran_at=timeutil.fmt(now),
    )
    db.add(c)
    db.flush()

    for pos, line in enumerate(lines):
        db.add(
            EstimateLine(
                claim_id=c.id,
                position=pos,
                item=line.item,
                part_type=line.part_type,
                amount_inr=int(line.amount_inr or 0),
            )
        )
    for doc in body.documents_submitted:
        db.add(ClaimDocument(claim_id=c.id, doc_code=doc, submitted_at=timeutil.fmt(now),
                             added_by="customer"))

    db.add(
        StatusHistory(
            claim_id=c.id,
            from_status=None,
            to_status=decision.status,
            actor="customer",
            reason="claim submitted",
            changed_at=timeutil.fmt(now),
        )
    )
    services.audit(db, c.id, "customer", "CLAIM_SUBMITTED",
                   {"claim_type": body.claim_type, "gross_estimate_inr": gross}, timeutil.fmt(now))

    # ACK is mandatory on every filing, including a recommended rejection.
    services.write_notification(db, c.id, "ACK", p.policy_no,
                                {"body": "We have received claim %s." % claim_id},
                                timeutil.fmt(now))
    for n in decision.notifications:
        if n == "ACK":
            continue
        services.write_notification(db, c.id, n, p.policy_no, {}, timeutil.fmt(now))

    db.commit()

    notifications = ["ACK"] + [n for n in decision.notifications if n != "ACK"]
    missing = engine.missing_documents(body.claim_type, body.documents_submitted)
    return {
        "claim_id": c.claim_id,
        "status": c.status,
        "flags": services.get_flags_plain(db, c.id),
        "estimated_payable_inr": c.estimated_payable_inr,
        "customer_pays_inr": c.customer_pays_inr,
        "missing_documents": missing,
        "notifications": notifications,
    }


@app.post("/api/claims")
def create_claim(body: ClaimCreate, db: Session = Depends(get_db)):
    return _build_claim(db, body, True, timeutil.now_naive())


@app.post("/api/claims/preview")
def preview_claim(body: ClaimCreate, db: Session = Depends(get_db)):
    """Runs the engine and writes nothing. The customer's Review screen."""
    return _build_claim(db, body, False, timeutil.now_naive())


# ---------------------------------------------------------------- read

@app.get("/api/claims")
def list_claims(
    status: str = Query(default=""),
    flag: str = Query(default=""),
    garage: str = Query(default=""),
    type: str = Query(default=""),
    search: str = Query(default=""),
    db: Session = Depends(get_db),
):
    filters = {"status": status, "flag": flag, "garage": garage, "type": type, "search": search}
    return services.list_claims(db, filters, timeutil.now_naive())


@app.get("/api/claims/{claim_id}")
def claim_detail(claim_id: str, db: Session = Depends(get_db)):
    c = services.get_claim(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    return c


@app.get("/api/claims/{claim_id}/outbox")
def claim_outbox(claim_id: str, db: Session = Depends(get_db)):
    c = services.get_claim(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    return c["outbox"]


@app.get("/api/outbox")
def outbox(db: Session = Depends(get_db)):
    rows = db.query(Notification).order_by(Notification.id.desc()).all()
    return [
        {
            "claim_id": (db.query(Claim).filter(Claim.id == n.claim_id).first().claim_id
                         if n.claim_id else None),
            "template": n.template,
            "status": n.status,
            "created_at": n.created_at,
            "payload": services._json(n.payload_json),
        }
        for n in rows
    ]


# ---------------------------------------------------------------- write

@app.patch("/api/claims/{claim_id}/status")
def change_status(claim_id: str, body: StatusChange, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    new = body.status.strip().upper()
    if new not in engine.STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status: %s" % body.status)
    if new == "REJECTED":
        raise HTTPException(
            status_code=400,
            detail="Use POST /api/claims/{id}/confirm-rejection. Rejections are never sent automatically.",
        )
    if new == c.status:
        raise HTTPException(status_code=400, detail="Claim is already in %s" % new)
    now = timeutil.fmt(timeutil.now_naive())
    old = c.status
    c.status = new
    c.status_updated_at = now
    c.updated_at = now
    db.add(StatusHistory(claim_id=c.id, from_status=old, to_status=new,
                         actor=body.actor, reason=body.reason, changed_at=now))
    services.audit(db, c.id, body.actor, "STATUS_CHANGED",
                   {"from": old, "to": new, "reason": body.reason}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/notes")
def add_note(claim_id: str, body: NoteCreate, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    now = timeutil.fmt(timeutil.now_naive())
    db.add(ClaimNote(claim_id=c.id, body=body.body, author=body.actor,
                     is_internal=1 if body.is_internal else 0, created_at=now))
    services.audit(db, c.id, body.actor, "NOTE_ADDED", {"body": body.body}, now)
    c.updated_at = now
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.put("/api/claims/{claim_id}/estimate")
def replace_estimate(claim_id: str, body: EstimateReplace, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    now = timeutil.fmt(timeutil.now_naive())
    db.query(EstimateLine).filter(EstimateLine.claim_id == c.id).delete()
    total = 0
    for pos, line in enumerate(body.lines):
        total += int(line.amount_inr or 0)
        db.add(EstimateLine(claim_id=c.id, position=pos, item=line.item,
                            part_type=line.part_type, amount_inr=int(line.amount_inr or 0)))
    c.gross_estimate_inr = total
    c.updated_at = now
    services.audit(db, c.id, body.actor, "ESTIMATE_REPLACED",
                   {"lines": len(body.lines), "gross_estimate_inr": total}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/recalculate")
def recalculate(claim_id: str, body: Optional[ActorOnly] = None, db: Session = Depends(get_db)):
    body = body or ActorOnly()
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    now_dt = timeutil.now_naive()
    now = timeutil.fmt(now_dt)
    facts = services.claim_facts(db, c)
    decision = engine.decide(facts, now_dt)
    old_status = c.status
    c.engine_rule = decision.rule
    c.engine_decision = json.dumps(decision.as_dict())
    c.engine_ran_at = now
    c.updated_at = now
    services.audit(db, c.id, body.actor or "ops", "RECALCULATED",
                   {"before_status": old_status, "engine_status": decision.status,
                    "note": "engine result recorded; status not auto-changed"}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/confirm-rejection")
def confirm_rejection(claim_id: str, body: Optional[ActorOnly] = None, db: Session = Depends(get_db)):
    body = body or ActorOnly()
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    if c.status not in ("REJECT_RECOMMENDED", "MANUAL_REVIEW"):
        raise HTTPException(
            status_code=400,
            detail="Only a recommended rejection can be confirmed (current: %s)" % c.status,
        )
    now = timeutil.fmt(timeutil.now_naive())
    old = c.status
    c.status = "REJECTED"
    c.status_updated_at = now
    c.updated_at = now
    db.add(StatusHistory(claim_id=c.id, from_status=old, to_status="REJECTED",
                         actor=body.actor, reason=body.reason, changed_at=now))
    services.audit(db, c.id, body.actor, "REJECTION_CONFIRMED",
                   {"from": old, "reason": body.reason}, now)
    p = db.query(Policy).filter(Policy.id == c.policy_id).first()
    services.write_notification(db, c.id, "REJECTED", p.policy_no if p else None,
                                {"reason": body.reason or ""}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/withdraw")
def withdraw(claim_id: str, body: Optional[ActorOnly] = None, db: Session = Depends(get_db)):
    body = body or ActorOnly()
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    if c.status == "WITHDRAWN":
        raise HTTPException(status_code=400, detail="Claim is already withdrawn")
    now = timeutil.fmt(timeutil.now_naive())
    old = c.status
    c.status = "WITHDRAWN"
    c.status_updated_at = now
    c.updated_at = now
    db.add(StatusHistory(claim_id=c.id, from_status=old, to_status="WITHDRAWN",
                         actor=body.actor, reason=body.reason, changed_at=now))
    services.audit(db, c.id, body.actor, "CLAIM_WITHDRAWN",
                   {"from": old, "reason": body.reason,
                    "ncb_preserved": True}, now)
    p = db.query(Policy).filter(Policy.id == c.policy_id).first()
    services.write_notification(db, c.id, "WITHDRAWN", p.policy_no if p else None,
                                {"ncb_preserved": True}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=API_PORT)
