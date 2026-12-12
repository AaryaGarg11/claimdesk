from datetime import datetime, timedelta

IST_FORMAT = "%Y-%m-%dT%H:%M:%S"


def parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", ""))
    except ValueError:
        return None


def fmt(dt):
    return dt.strftime(IST_FORMAT) if dt else None


def now_naive():
    """The only place the wall clock is read. Routers call this and pass it in."""
    return datetime.now().replace(microsecond=0)


def add_hours(value, hours):
    base = parse(value)
    if base is None:
        return None
    return fmt(base + timedelta(hours=hours))


def hours_between(start, end):
    a, b = parse(start), parse(end)
    if a is None or b is None:
        return None
    return (b - a).total_seconds() / 3600.0


# Defensible Level 1 placeholders; Level 2 owns the real cadence.
SLA_HOURS = {
    "SUBMITTED": 24,
    "DOCS_PENDING": 48,
    "CUSTOMER_CONFIRMATION_PENDING": 24,
    "MANUAL_REVIEW": 24,
    "SENIOR_REVIEW": 48,
    "REJECT_RECOMMENDED": 24,
    "FAST_TRACK_APPROVED": 24,
    "APPROVED": 24,
}
AUTO_CLOSE_HOURS = 24 * 7

# Terminal statuses: the story is over, the SLA clock stops. No reminders,
# no breach, no next-due — a settled claim can never be "late".
TERMINAL_STATUSES = ("SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN")


def sla_block(claim, now_dt):
    if claim.status in TERMINAL_STATUSES:
        return {
            "reminders_sent": claim.reminders_sent or 0,
            "last_reminder_at": claim.last_reminder_at,
            "next_due": None,
            "auto_close_at": None,
            "breached": False,
            "age_hours": round(hours_between(claim.status_updated_at, fmt(now_dt)) or 0, 1),
        }
    due = add_hours(claim.status_updated_at, SLA_HOURS.get(claim.status, 24))
    auto_close = add_hours(claim.status_updated_at, AUTO_CLOSE_HOURS)
    breached = False
    if claim.status in ("DOCS_PENDING", "CUSTOMER_CONFIRMATION_PENDING"):
        h = hours_between(claim.status_updated_at, fmt(now_dt))
        breached = h is not None and h > AUTO_CLOSE_HOURS
    else:
        h = hours_between(claim.status_updated_at, fmt(now_dt))
        breached = h is not None and h > SLA_HOURS.get(claim.status, 24)
    return {
        "reminders_sent": claim.reminders_sent or 0,
        "last_reminder_at": claim.last_reminder_at,
        "next_due": due,
        "auto_close_at": auto_close if claim.status == "DOCS_PENDING" else None,
        "breached": breached,
        "age_hours": round(hours_between(claim.status_updated_at, fmt(now_dt)) or 0, 1),
    }
