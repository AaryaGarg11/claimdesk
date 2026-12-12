"""run_sla(now) is a pure seam.

Level 1: no rules implemented, so it reports nothing. Level 2 fills the same
signature. It is safe on a fresh seed and never raises.
"""


def run_sla(db, now, timeutil):
    # Level 2: reminders for DOCS_PENDING, auto-close, breach alerts.
    # Level 1 intentionally performs no action.
    return []
