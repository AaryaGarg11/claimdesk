"""SLA job (B5).

Pure with respect to time: the caller passes `now`. It is safe to run on a fresh
seed, on every tick, and while reset is running.
"""

from . import services
from .models import Claim, Notification, Policy, StatusHistory

REMINDER_AFTER_HOURS = 72
MAX_REMINDERS = 3
AUTO_CLOSE_AFTER_HOURS = 15 * 24
BREACH_AFTER_HOURS = 48
BREACH_STATUSES = ("MANUAL_REVIEW", "SENIOR_REVIEW")


def _policy_no(db, claim):
    p = db.query(Policy).filter(Policy.id == claim.policy_id).first()
    return p.policy_no if p else None


def run_sla(db, now, timeutil):
    now_s = timeutil.fmt(now)
    actions = []

    for c in db.query(Claim).order_by(Claim.id).all():
        if c.status == "DOCS_PENDING":
            anchor = c.last_reminder_at or c.status_updated_at
            since = timeutil.hours_between(anchor, now_s)
            reminders = c.reminders_sent or 0

            if reminders < MAX_REMINDERS and since is not None and since >= REMINDER_AFTER_HOURS:
                c.reminders_sent = reminders + 1
                c.last_reminder_at = now_s
                c.updated_at = now_s
                services.write_notification(
                    db, c.id, "REMINDER", _policy_no(db, c),
                    {"missing_documents": services.get_documents(db, c.id),
                     "reminder_number": c.reminders_sent},
                    now_s,
                )
                services.audit(db, c.id, "engine:sla", "REMINDER_SENT",
                               {"reminder_number": c.reminders_sent}, now_s)
                actions.append({"claim_id": c.claim_id, "action": "REMINDER_SENT"})
                continue

            since_status = timeutil.hours_between(c.status_updated_at, now_s)
            if reminders >= MAX_REMINDERS and since_status is not None and since_status >= AUTO_CLOSE_AFTER_HOURS:
                old = c.status
                c.status = "AUTO_CLOSED"
                c.status_updated_at = now_s
                c.updated_at = now_s
                db.add(StatusHistory(
                    claim_id=c.id, from_status=old, to_status="AUTO_CLOSED",
                    actor="engine:sla", reason="no response after 3 reminders",
                    changed_at=now_s,
                ))
                services.write_notification(db, c.id, "AUTO_CLOSED", _policy_no(db, c),
                                            {"reason": "no response after 3 reminders"}, now_s)
                services.audit(db, c.id, "engine:sla", "AUTO_CLOSED",
                               {"reminders_sent": reminders}, now_s)
                actions.append({"claim_id": c.claim_id, "action": "AUTO_CLOSED"})

        elif c.status in BREACH_STATUSES:
            since = timeutil.hours_between(c.status_updated_at, now_s)
            if since is None or since <= BREACH_AFTER_HOURS:
                continue
            already = (
                db.query(Notification)
                .filter(
                    Notification.claim_id == c.id,
                    Notification.template == "SLA_BREACH",
                    Notification.created_at >= (c.status_updated_at or ""),
                )
                .first()
            )
            if already:
                continue
            services.write_notification(
                db, c.id, "SLA_BREACH", _policy_no(db, c),
                {"hours_in_status": round(since, 1), "status": c.status}, now_s,
            )
            actions.append({"claim_id": c.claim_id, "action": "SLA_BREACH"})

    db.commit()
    return actions
