"""Rules engine seam.

Level 1 ships an honest stub: it decides nothing about money and returns no
flags. The contract below is what Level 2 fills in, unchanged.

    decide(claim_facts, now) -> Decision
        Decision.rule              winning rule id or None
        Decision.status            one of STATUSES
        Decision.flags             list of flag codes (never includes flags
                                   already set by ops)
        Decision.estimated_payable_inr  int or None
        Decision.customer_pays_inr      int or None
        Decision.missing_documents      list of doc codes
        Decision.notifications          ordered list of template codes
        Decision.conditions             every condition evaluated, with values
        Decision.facts                  the input facts used
        Decision.lines                  per-line arithmetic

`now` is always passed in. Nothing here reads the clock.
"""

STATUSES = [
    "SUBMITTED",
    "DOCS_PENDING",
    "CUSTOMER_CONFIRMATION_PENDING",
    "FAST_TRACK_APPROVED",
    "APPROVED",
    "SETTLED",
    "MANUAL_REVIEW",
    "SENIOR_REVIEW",
    "REJECT_RECOMMENDED",
    "REJECTED",
    "AUTO_CLOSED",
    "WITHDRAWN",
]

# B1: documents required per claim type. Data, not logic. Level 2 triage and the
# customer Review screen both read this table.
REQUIRED_DOCS = {
    "accident": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
    "theft": ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
    "flood": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "glass": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
}

ALL_DOCS = ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS", "FIR", "BOTH_KEYS"]

DEDUCTIBLE_INR = 1000


def required_documents(claim_type):
    return list(REQUIRED_DOCS.get(claim_type, ["RC"]))


def missing_documents(claim_type, submitted):
    held = set(submitted or [])
    return [d for d in required_documents(claim_type) if d not in held]


class Decision:
    def __init__(self):
        self.rule = None
        self.status = "SUBMITTED"
        self.flags = []
        self.estimated_payable_inr = None
        self.customer_pays_inr = None
        self.missing_documents = []
        self.notifications = []
        self.conditions = []
        self.facts = {}
        self.lines = []

    def as_dict(self):
        return {
            "rule": self.rule,
            "status": self.status,
            "flags": self.flags,
            "estimated_payable_inr": self.estimated_payable_inr,
            "customer_pays_inr": self.customer_pays_inr,
            "missing_documents": self.missing_documents,
            "notifications": self.notifications,
            "conditions": self.conditions,
            "facts": self.facts,
            "lines": self.lines,
            "engine_level": 1,
        }


def decide(facts, now):
    """Level 1 stub. Honest: no payout, no flags, no triage.

    Facts available for Level 2: policy (incl. idv_inr, ncb_percent,
    zero_dep_addon, start_date, end_date), claim_type, incident_date,
    reported_at, garage network, declarations, documents, estimate lines,
    policy claim history. Level 2 replaces the body, not the signature.
    """
    d = Decision()
    d.facts = {
        "claim_type": facts.get("claim_type"),
        "incident_date": facts.get("incident_date"),
        "reported_at": facts.get("reported_at"),
        "network_garage": facts.get("network_garage"),
        "idv_inr": facts.get("idv_inr"),
        "gross_estimate_inr": facts.get("gross_estimate_inr"),
        "engine_level": 1,
    }
    d.conditions = [
        {"rule": "L1_STUB", "condition": "engine not implemented", "value": True}
    ]
    return d
