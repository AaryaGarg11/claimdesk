import json
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from . import agent, engine, services, timeutil
from .config import API_PORT, CUSTOMER_URL, OPS_URL

UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
from .db import Base, SessionLocal, engine as db_engine, get_db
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
from .schemas import (
    ActorOnly,
    ClaimCreate,
    CopilotAsk,
    DocumentAdd,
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
    _start_scheduler()


_scheduler_started = False


def _start_scheduler():
    """One background tick. Disable with CLAIMDESK_SCHEDULER=0."""
    global _scheduler_started
    if _scheduler_started or os.getenv("CLAIMDESK_SCHEDULER", "1") == "0":
        return
    _scheduler_started = True

    def loop():
        while True:
            time.sleep(60)
            session = SessionLocal()
            try:
                run_sla(session, timeutil.now_naive(), timeutil)
            except Exception:
                pass
            finally:
                session.close()

    threading.Thread(target=loop, daemon=True, name="claimdesk-sla").start()


# ---------------------------------------------------------------- health

@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {
        "ok": True,
        "service": "claimdesk-api",
        "policies": db.query(Policy).count(),
        "garages": db.query(Garage).count(),
        "claims": db.query(Claim).count(),
        "engine_level": 2,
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


def _sync_flags(db, claim, decision, at):
    """Engine flags are replaced on every decision; ops flags are preserved."""
    db.query(ClaimFlag).filter(
        ClaimFlag.claim_id == claim.id, ClaimFlag.set_by.like("engine%")
    ).delete(synchronize_session=False)
    for flag in decision.flags:
        db.add(ClaimFlag(claim_id=claim.id, flag=flag, set_by="engine",
                         set_at=at, reason=decision.rule))


def _apply_line_pricing(db, claim, decision):
    if claim.claim_type == "theft":
        return
    rows = (
        db.query(EstimateLine)
        .filter(EstimateLine.claim_id == claim.id)
        .order_by(EstimateLine.position, EstimateLine.id)
        .all()
    )
    for pos, line in enumerate(rows):
        if pos < len(decision.lines):
            line.depreciation_rate_percent = decision.lines[pos]["depreciation_rate_percent"]
            line.net_allowed_inr = decision.lines[pos]["net_allowed_inr"]


def _retriage(db, claim, actor, now_s, reason):
    """Re-run the engine on the stored claim. The report date is never rewritten,
    so a late upload cannot launder a late-intimation flag."""
    now_dt = timeutil.parse(now_s)
    facts = services.claim_facts(db, claim)
    decision = engine.decide(facts, now_dt)

    old_status = claim.status
    claim.engine_rule = decision.rule
    claim.engine_decision = json.dumps(decision.as_dict())
    claim.engine_ran_at = now_s
    claim.estimated_payable_inr = decision.estimated_payable_inr
    claim.customer_pays_inr = decision.customer_pays_inr
    claim.updated_at = now_s

    if decision.status != old_status:
        claim.status = decision.status
        claim.status_updated_at = now_s
        db.add(
            StatusHistory(
                claim_id=claim.id,
                from_status=old_status,
                to_status=decision.status,
                actor=actor,
                reason=reason,
                changed_at=now_s,
            )
        )

    _sync_flags(db, claim, decision, now_s)
    _apply_line_pricing(db, claim, decision)

    p = db.query(Policy).filter(Policy.id == claim.policy_id).first()
    for template in decision.notifications:
        services.write_notification(db, claim.id, template, p.policy_no if p else None,
                                    {}, now_s)

    services.audit(db, claim.id, actor, "RETRIAGED",
                   {"before_status": old_status, "after_status": decision.status,
                    "rule": decision.rule,
                    "estimated_payable_inr": decision.estimated_payable_inr}, now_s)
    return decision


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

    # The claim type is one of the four products we actually insure.
    if body.claim_type not in engine.REQUIRED_DOCS:
        raise HTTPException(status_code=400, detail="Unknown claim type: %s" % body.claim_type)

    # Only real documents can be marked submitted; the upload and mark-received
    # endpoints already enforce this, so filing must not be the loose door.
    bad_docs = [d for d in body.documents_submitted if d not in engine.ALL_DOCS]
    if bad_docs:
        raise HTTPException(status_code=400, detail="Unknown document code: %s" % ", ".join(bad_docs))

    # Part types drive depreciation; an unknown one would silently pay more.
    bad_parts = [l.part_type for l in body.estimate if l.part_type not in engine.PART_TYPES]
    if bad_parts:
        raise HTTPException(status_code=400, detail="Unknown part type: %s" % ", ".join(sorted(set(bad_parts))))

    # Dates must be real dates. A typo like 0000-banana must answer 400,
    # not crash the engine with a 500.
    for label, value in (("Incident date", body.incident_date), ("Reported date", reported)):
        try:
            datetime.fromisoformat(str(value)[:10])
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="%s must be a real date (YYYY-MM-DD)." % label)

    # An incident cannot happen after it is reported. Judged on the claim's
    # own dates (reported_at), never the wall clock, so replays stay pure.
    if body.incident_date and reported[:10] < body.incident_date:
        raise HTTPException(
            status_code=400,
            detail="Incident date %s is after the reported date %s." % (body.incident_date, reported[:10]),
        )

    facts = services.build_facts(
        db,
        p,
        body.claim_type,
        body.incident_date,
        reported,
        body.garage_id,
        decl.model_dump(),
        body.documents_submitted,
        lines,
        claim_id=claim_id,
        description=body.description,
    )
    decision = engine.decide(facts, now)

    if not persist:
        return {
            "claim_id": claim_id,
            "status": decision.status,
            "flags": decision.flags,
            "estimated_payable_inr": decision.estimated_payable_inr,
            "customer_pays_inr": decision.customer_pays_inr,
            "missing_documents": decision.missing_documents,
            "notifications": decision.notifications,
            "gross_estimate_inr": gross,
            "documents_required": engine.required_documents(body.claim_type, decl.model_dump()),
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
        car_was_parked=(1 if decl.car_was_parked else 0) if decl.car_was_parked is not None else None,
        garage_name=body.garage_name,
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
        priced = decision.lines[pos] if body.claim_type != "theft" and pos < len(decision.lines) else None
        db.add(
            EstimateLine(
                claim_id=c.id,
                position=pos,
                item=line.item,
                part_type=line.part_type,
                amount_inr=int(line.amount_inr or 0),
                depreciation_rate_percent=priced["depreciation_rate_percent"] if priced else 0,
                net_allowed_inr=priced["net_allowed_inr"] if priced else int(line.amount_inr or 0),
            )
        )
    for doc in body.documents_submitted:
        db.add(ClaimDocument(claim_id=c.id, doc_code=doc, submitted_at=timeutil.fmt(now),
                             added_by="customer"))

    _sync_flags(db, c, decision, timeutil.fmt(now))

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
    return {
        "claim_id": c.claim_id,
        "status": c.status,
        "flags": services.get_flags_plain(db, c.id),
        "estimated_payable_inr": c.estimated_payable_inr,
        "customer_pays_inr": c.customer_pays_inr,
        "missing_documents": decision.missing_documents,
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


@app.get("/api/my/claims")
def my_claims(policy_no: str = "", reg_no: str = "", db: Session = Depends(get_db)):
    """Customer-facing list: every claim on one policy, friendliest fields only."""
    p = _resolve_policy(db, policy_no, reg_no)
    if not p:
        raise HTTPException(status_code=404, detail="No policy matches those details.")
    rows = (
        db.query(Claim)
        .filter(Claim.policy_id == p.id)
        .order_by(Claim.id.desc())
        .all()
    )
    return [
        {
            "claim_id": c.claim_id,
            "claim_type": c.claim_type,
            "incident_date": c.incident_date,
            "status": c.status,
            "estimated_payable_inr": c.estimated_payable_inr,
            "approved_amount_inr": c.approved_amount_inr,
            "created_at": c.created_at,
        }
        for c in rows
    ]


def _ensure_open(c):
    """Closed claims are history. Estimates, documents and recalcs cannot
    touch them — a settled claim must never resurrect through a side door."""
    if c.status in ("SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"):
        raise HTTPException(
            status_code=400,
            detail="This claim is %s and closed. Its estimate and documents can no longer change." % c.status.lower(),
        )


@app.post("/api/claims/{claim_id}/upload-document")
async def upload_document(
    claim_id: str,
    doc_code: str = Form(...),
    actor: str = Form("customer"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Attach a real file to a document. If the document is not on the claim
    yet, this counts as submitting it and re-runs triage."""
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    _ensure_open(c)
    code = doc_code.strip().upper()
    if code not in engine.ALL_DOCS:
        raise HTTPException(status_code=400, detail="Unknown document: %s" % doc_code)

    original = file.filename or "upload"
    safe = "".join(ch for ch in original if ch.isalnum() or ch in "._-")[:80] or "upload"
    suffix = Path(safe).suffix
    dest = UPLOAD_DIR / ("%s_%s%s" % (c.claim_id.replace("/", "-"), code, suffix))
    UPLOAD_DIR.mkdir(exist_ok=True)
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)

    now = timeutil.fmt(timeutil.now_naive())
    existing = (
        db.query(ClaimDocument)
        .filter(ClaimDocument.claim_id == c.id, ClaimDocument.doc_code == code)
        .first()
    )
    if existing:
        # The document was already declared; this attaches the real file to it.
        existing.file_name = safe
        existing.submitted_at = now
        existing.added_by = actor
        services.audit(db, c.id, actor, "DOCUMENT_FILE_ATTACHED",
                       {"doc_code": code, "file_name": safe}, now)
        db.commit()
        return services.get_claim(db, c.claim_id)

    db.add(ClaimDocument(claim_id=c.id, doc_code=code, file_name=safe,
                         submitted_at=now, added_by=actor))
    db.flush()
    _retriage(db, c, actor, now, "document uploaded: %s (%s)" % (code, safe))
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.get("/api/claims/{claim_id}/documents/{doc_code}/file")
def get_document_file(claim_id: str, doc_code: str, db: Session = Depends(get_db)):
    """Serves an uploaded document. Ops uses this to view photos."""
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    doc = (
        db.query(ClaimDocument)
        .filter(ClaimDocument.claim_id == c.id, ClaimDocument.doc_code == doc_code.upper())
        .first()
    )
    if not doc or not doc.file_name:
        raise HTTPException(status_code=404, detail="No file for that document.")
    path = UPLOAD_DIR / ("%s_%s%s" % (c.claim_id.replace("/", "-"), doc.doc_code,
                                      Path(doc.file_name).suffix))
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing on disk.")
    return FileResponse(path, filename=doc.file_name)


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


# ---------------------------------------------------------------- AI copilot (Level 3)

@app.post("/api/claims/{claim_id}/copilot")
def copilot_ask(claim_id: str, body: CopilotAsk, db: Session = Depends(get_db)):
    """The Level 3 agent. Reads and drafts only: the tools it may call are a
    whitelist of services.py read/draft functions, so it cannot approve money
    or reject a claim. Every tool call is audited and returned to the screen."""
    text = (body.message or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Ask a question first.")
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    if not agent.configured():
        raise HTTPException(
            status_code=400,
            detail="AI copilot is not configured. Set LLM_API_KEY and restart the backend.",
        )
    now = timeutil.fmt(timeutil.now_naive())
    try:
        reply, tool_calls = agent.run(db, c, text)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    services.audit(db, c.id, "ai:copilot", "AI_ASKED",
                   {"question": text[:300],
                    "tools_used": [t["tool"] for t in tool_calls],
                    "reply_chars": len(reply or "")},
                   now)
    db.commit()
    return {"reply": reply, "tool_calls": tool_calls}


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
    # A closed claim is closed. Settled, rejected, auto-closed and withdrawn
    # claims cannot be moved through the generic status endpoint — reopening
    # settled money or sneaking past the withdraw guards is not a thing.
    if c.status in ("SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"):
        raise HTTPException(
            status_code=400,
            detail="This claim is %s and closed. Its status can no longer change." % c.status.lower(),
        )
    if new == "WITHDRAWN":
        raise HTTPException(
            status_code=400,
            detail="Use POST /api/claims/{id}/withdraw to withdraw a claim.",
        )
    # Money decisions need a number: the approved amount is what the customer
    # is told and what settlement pays. "Approved" with no amount is a lie.
    APPROVAL_STATUSES = ("APPROVED", "FAST_TRACK_APPROVED", "SETTLED")
    if new in APPROVAL_STATUSES and body.approved_amount_inr is None:
        raise HTTPException(
            status_code=400,
            detail="An approved amount is required for %s. The customer is told this number." % new,
        )
    now = timeutil.fmt(timeutil.now_naive())
    old = c.status
    c.status = new
    c.status_updated_at = now
    c.updated_at = now
    if body.approved_amount_inr is not None:
        c.approved_amount_inr = int(body.approved_amount_inr)
    db.add(StatusHistory(claim_id=c.id, from_status=old, to_status=new,
                         actor=body.actor, reason=body.reason, changed_at=now))
    services.audit(db, c.id, body.actor, "STATUS_CHANGED",
                   {"from": old, "to": new, "reason": body.reason,
                    "approved_amount_inr": c.approved_amount_inr}, now)
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/notes")
def add_note(claim_id: str, body: NoteCreate, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    text = (body.body or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write something in the note first.")
    now = timeutil.fmt(timeutil.now_naive())
    db.add(ClaimNote(claim_id=c.id, body=text, author=body.actor,
                     is_internal=1 if body.is_internal else 0, created_at=now))
    services.audit(db, c.id, body.actor, "NOTE_ADDED", {"body": text}, now)
    c.updated_at = now
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.put("/api/claims/{claim_id}/estimate")
def replace_estimate(claim_id: str, body: EstimateReplace, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    _ensure_open(c)
    for line in body.lines:
        if line.part_type not in engine.PART_TYPES:
            raise HTTPException(status_code=400, detail="Unknown part type: %s" % line.part_type)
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
    _ensure_open(c)
    now = timeutil.fmt(timeutil.now_naive())
    _retriage(db, c, body.actor or "ops", now, "explicit recalculation")
    db.commit()
    return services.get_claim(db, c.claim_id)


@app.post("/api/claims/{claim_id}/documents")
def add_document(claim_id: str, body: DocumentAdd, db: Session = Depends(get_db)):
    c = services._claim_row(db, claim_id)
    if not c:
        raise HTTPException(status_code=404, detail="Claim not found")
    _ensure_open(c)
    code = body.doc_code.strip().upper()
    if code not in engine.ALL_DOCS:
        raise HTTPException(status_code=400, detail="Unknown document: %s" % body.doc_code)
    existing = (
        db.query(ClaimDocument)
        .filter(ClaimDocument.claim_id == c.id, ClaimDocument.doc_code == code)
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="%s is already on this claim." % code)
    now = timeutil.fmt(timeutil.now_naive())
    db.add(ClaimDocument(claim_id=c.id, doc_code=code, submitted_at=now, added_by=body.actor))
    db.flush()
    _retriage(db, c, body.actor, now, "document uploaded: %s" % code)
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
    # Withdrawal is a pre-approval right. Money that has been decided — paid,
    # rejected, or closed by the system — cannot be un-rung by withdrawing.
    if c.status in ("SETTLED", "REJECTED", "AUTO_CLOSED"):
        raise HTTPException(
            status_code=400,
            detail="This claim is %s and can no longer be withdrawn." % c.status.lower(),
        )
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
