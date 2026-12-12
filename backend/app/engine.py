"""Deterministic rules engine (Level 2).

Pure functions. No clock, no database, no network. Every input arrives in
`facts`, including the injected policy history; every output is a Decision
object that can be rendered verbatim by either app.

Facts shape
-----------
{
  "claim_id": "PC-1" | None,
  "policy": {"idv_inr", "start_date", "end_date", "zero_dep_addon",
             "ncb_percent", "base_od_premium_inr", "first_registration_date"},
  "claim_type": "accident" | "theft" | "flood" | "glass",
  "incident_date": "YYYY-MM-DD",
  "reported_at": "YYYY-MM-DDTHH:MM:SS",
  "network_garage": bool,
  "documents_submitted": ["RC", ...],
  "lines": [{"item", "part_type", "amount_inr"}],
  "other_claims": [{"claim_id", "incident_date", "status"}],
  "approved_this_year": int,
}
"""

import re
from datetime import date, datetime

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

REQUIRED_DOCS = {
    "accident": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
    "theft": ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
    "flood": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "glass": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
}

ALL_DOCS = ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS", "FIR", "BOTH_KEYS"]

# Part types the depreciation table understands. Anything else would silently
# depreciate at 0%, so unknown part types are refused at the door.
PART_TYPES = ("metal", "plastic", "rubber", "fibreglass", "glass", "paint", "labour", "total")

DEDUCTIBLE_INR = 1000
FAST_TRACK_MAX_INR = 25000
HIGH_VALUE_INR = 100000
TOTAL_LOSS_RATIO = 0.75
APPROVED_STATUSES = ("FAST_TRACK_APPROVED", "APPROVED", "SETTLED")
CLOSED_NO_DUPLICATE = ("REJECTED", "AUTO_CLOSED")

# M-4 depreciation, percent.
PLASTIC_RUBBER = ("plastic", "rubber")
FIXED_DEPRECIATION = {
    "plastic": 50,
    "rubber": 50,
    "fibreglass": 30,
    "glass": 0,
    "paint": 25,
    "labour": 0,
}
METAL_TABLE = [
    (6, 0),
    (12, 5),
    (24, 10),
    (36, 15),
    (48, 25),
    (60, 35),
]
METAL_OVER_60 = 40


def required_documents(claim_type, declarations=None):
    docs = list(REQUIRED_DOCS.get(claim_type, ["RC"]))
    # A parked car had no driver, so there is no licence to ask for.
    if declarations and declarations.get("car_was_parked"):
        docs = [d for d in docs if d != "DRIVING_LICENCE"]
    return docs


def missing_documents(claim_type, submitted, declarations=None):
    held = set(submitted or [])
    return [d for d in required_documents(claim_type, declarations) if d not in held]


def _to_date(value):
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)[:10]).date()


def full_months(start, end):
    """Full months between two dates; a month completes on its day-of-month."""
    a, b = _to_date(start), _to_date(end)
    months = (b.year - a.year) * 12 + (b.month - a.month)
    if b.day < a.day:
        months -= 1
    return max(months, 0)


def metal_depreciation(months):
    for limit, rate in METAL_TABLE:
        if months <= limit:
            return rate
    return METAL_OVER_60


def depreciation_rate(part_type, months):
    key = (part_type or "").strip().lower()
    if key == "metal":
        return metal_depreciation(months)
    return FIXED_DEPRECIATION.get(key, 0)


def round_rupee(value):
    # Nearest rupee, halves away from zero. No banker's rounding surprises.
    if value >= 0:
        return int(value + 0.5)
    return -int(-value + 0.5)


def ncb_at_stake(policy):
    return round_rupee((policy.get("ncb_percent") or 0) / 100.0
                       * (policy.get("base_od_premium_inr") or 0))


def _days(a, b):
    return (_to_date(a) - _to_date(b)).days


CONFLICT_TERMS = {
    "alcohol_involved": ("alcohol", "drunk", "drink", "liquor", "intoxicated"),
    "commercial_use": ("taxi", "uber", "ola", "commercial use", "delivery", "courier"),
    "licence": ("no licence", "no license", "without a licence", "without a license",
                "unlicensed", "unlicenced"),
    "mechanical": ("mechanical breakdown", "mechanical failure", "electrical breakdown",
                   "engine seized", "wear and tear"),
}

_WORD_RE = {key: [re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE) for term in terms]
            for key, terms in CONFLICT_TERMS.items()}


def declaration_conflict(declarations, description):
    """Declarations are the source of truth. If the customer's own words point
    the other way, ops should look. Returns the conflicting topic or None.

    Terms are matched as whole words only, so "isolated" does not trip "ola".
    """
    text = (description or "").lower()
    if not text:
        return None
    for pattern in _WORD_RE["alcohol_involved"]:
        if pattern.search(text) and not declarations.get("alcohol_involved"):
            return "alcohol_involved"
    for pattern in _WORD_RE["commercial_use"]:
        if pattern.search(text) and not declarations.get("commercial_use"):
            return "commercial_use"
    for pattern in _WORD_RE["licence"]:
        if pattern.search(text) and declarations.get("driver_had_valid_licence", True):
            return "licence"
    cause = str(declarations.get("cause") or "").lower()
    for pattern in _WORD_RE["mechanical"]:
        if pattern.search(text) and cause not in ("mechanical_breakdown", "electrical_breakdown", "wear_and_tear"):
            return "cause"
    return None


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

    def add_flag(self, flag):
        if flag not in self.flags:
            self.flags.append(flag)

    def note(self, rule, condition, value):
        self.conditions.append({"rule": rule, "condition": condition, "value": value})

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
            "engine_level": 2,
        }


def _payout(facts, months, zero_dep_active):
    """The payout rule rounds once, at the end: sum the discounted lines,
    subtract the deductible, clamp, then round to the nearest rupee."""
    policy = facts.get("policy") or {}
    idv = policy.get("idv_inr") or 0
    remaining = facts.get("remaining_idv_inr")
    if remaining is None:
        remaining = idv
    claim_type = facts.get("claim_type")

    if claim_type == "theft":
        payable = round_rupee(max(0, min(remaining, idv - DEDUCTIBLE_INR)))
        return payable, [
            {
                "item": "Vehicle (IDV)",
                "part_type": "total",
                "amount_inr": idv,
                "depreciation_rate_percent": 0,
                "net_allowed_inr": idv,
            }
        ]

    lines = []
    total_net_exact = 0.0
    for line in facts.get("lines") or []:
        amount = int(line.get("amount_inr") or 0)
        rate = 0 if zero_dep_active else depreciation_rate(line.get("part_type"), months)
        net_exact = amount * (100 - rate) / 100.0
        total_net_exact += net_exact
        lines.append(
            {
                "item": line.get("item") or "",
                "part_type": line.get("part_type") or "",
                "amount_inr": amount,
                "depreciation_rate_percent": rate,
                # display value; the total is computed from the exact sum
                "net_allowed_inr": round_rupee(net_exact),
            }
        )

    payable = total_net_exact - DEDUCTIBLE_INR
    payable = round_rupee(max(0, min(remaining, payable)))
    return payable, lines


def decide(facts, now=None):
    """First-match triage per B3. `now` is accepted for the contract but unused:
    every date decision comes from the claim's own dates, not the wall clock."""
    d = Decision()
    policy = facts.get("policy") or {}
    claim_type = facts.get("claim_type")
    incident = facts.get("incident_date")
    reported = facts.get("reported_at")
    idv = policy.get("idv_inr") or 0
    gross = sum(int(l.get("amount_inr") or 0) for l in (facts.get("lines") or []))
    months = full_months(policy.get("first_registration_date"), incident) if incident else 0

    approved_this_year = int(facts.get("approved_this_year") or 0)
    zero_dep_active = bool(policy.get("zero_dep_addon")) and approved_this_year < 2
    zero_dep_exhausted = bool(policy.get("zero_dep_addon")) and approved_this_year >= 2

    payable, lines = _payout(facts, months, zero_dep_active)

    d.facts = {
        "claim_type": claim_type,
        "incident_date": incident,
        "reported_at": reported,
        "network_garage": bool(facts.get("network_garage")),
        "idv_inr": idv,
        "remaining_idv_inr": facts.get("remaining_idv_inr", idv),
        "paid_this_year_inr": facts.get("paid_this_year_inr", 0),
        "gross_estimate_inr": gross,
        "vehicle_age_months": months,
        "zero_dep_addon": bool(policy.get("zero_dep_addon")),
        "zero_dep_active": zero_dep_active,
        "approved_claims_this_policy_year": approved_this_year,
        "ncb_percent": policy.get("ncb_percent") or 0,
        "ncb_at_stake_inr": ncb_at_stake(policy),
        "deductible_inr": DEDUCTIBLE_INR,
        "engine_level": 2,
    }
    d.lines = lines

    d.note("M-4", "vehicle age in full months", months)
    d.note("M-4", "metal depreciation percent",
           metal_depreciation(months))
    d.note("M-5", "zero-dep active (fewer than 2 approved this year)", zero_dep_active)
    d.note("payout", "gross estimate before depreciation", gross)
    d.note("payout", "policy-year IDV cap remaining", facts.get("remaining_idv_inr", idv))
    d.note("payout", "after depreciation and deductible", payable)

    # ---- R1: policy must be active on the incident date (M-7).
    active = True
    if not policy.get("start_date") or not policy.get("end_date") or not incident:
        active = False
    else:
        active = _to_date(policy["start_date"]) <= _to_date(incident) <= _to_date(policy["end_date"])
    d.note("R1", "incident within policy start/end inclusive", active)
    if not active:
        d.rule = "R1"
        d.status = "REJECT_RECOMMENDED"
        d.estimated_payable_inr = 0
        d.add_flag("POLICY_INACTIVE")
        d.notifications = []
        return _finish(d, facts, gross, 0)

    # ---- R2: exclusions (M-6).
    decl = facts.get("declarations") or {}
    cause = str(decl.get("cause") or "").strip().lower()
    # A parked car had no driver: the licence declaration does not apply.
    licence_check = not bool(decl.get("car_was_parked"))
    excluded = (
        (licence_check and not decl.get("driver_had_valid_licence", True))
        or bool(decl.get("alcohol_involved"))
        or bool(decl.get("commercial_use"))
        or cause in ("mechanical_breakdown", "electrical_breakdown", "wear_and_tear")
    )
    d.note("R2", "any exclusion applies", excluded)
    if excluded:
        d.rule = "R2"
        d.status = "REJECT_RECOMMENDED"
        d.estimated_payable_inr = 0
        d.add_flag("EXCLUSION")
        d.notifications = []
        return _finish(d, facts, gross, 0)

    # ---- B2 flags, computed from the estimated payout.
    if policy.get("start_date") and incident:
        days_after_start = _days(incident, policy["start_date"])
        early = days_after_start < 15
        d.note("B2", "days from policy start to incident", days_after_start)
        if early:
            d.add_flag("EARLY_CLAIM")

    if incident and reported:
        late_days = _days(reported, incident)
        d.note("B2", "days from incident to report", late_days)
        if late_days > 7:
            d.add_flag("LATE_INTIMATION")

    duplicate = False
    for other in facts.get("other_claims") or []:
        if other.get("claim_id") == facts.get("claim_id"):
            continue
        if other.get("status") in CLOSED_NO_DUPLICATE:
            continue
        if not other.get("incident_date"):
            continue
        try:
            delta = abs(_days(incident, other["incident_date"]))
        except (ValueError, TypeError):
            continue
        if delta <= 3:
            duplicate = True
            d.note("B2", "closest same-policy incident (days)", delta)
            break
    if duplicate:
        d.add_flag("DUPLICATE_SUSPECTED")

    total_loss = claim_type != "theft" and gross > TOTAL_LOSS_RATIO * idv
    d.note("B2", "gross > 75% of IDV", total_loss)
    if total_loss:
        d.add_flag("TOTAL_LOSS_CANDIDATE")

    high_value = payable > HIGH_VALUE_INR
    d.note("B2", "estimated payout > 100000", high_value)
    if high_value:
        d.add_flag("HIGH_VALUE")

    if zero_dep_exhausted:
        d.add_flag("ZERO_DEP_EXHAUSTED")

    conflict = declaration_conflict(decl, facts.get("description"))
    d.note("B2", "declaration conflicts with description", conflict)
    if conflict:
        d.add_flag("DECLARATION_CONFLICT")

    missing = missing_documents(claim_type, facts.get("documents_submitted"), facts.get("declarations"))
    d.missing_documents = missing

    # ---- R3: documents.
    d.note("R3", "missing documents", missing)
    if missing:
        d.rule = "R3"
        d.status = "DOCS_PENDING"
        d.notifications = ["DOCS_MISSING"]
        return _finish(d, facts, gross, payable)

    # ---- R4: theft / total loss / high value.
    r4 = claim_type == "theft" or total_loss or high_value
    d.note("R4", "theft or total loss or high value", r4)
    if r4:
        d.rule = "R4"
        d.status = "SENIOR_REVIEW"
        return _finish(d, facts, gross, payable)

    # ---- R5: early / late / duplicate / declaration conflict.
    r5 = {"EARLY_CLAIM", "LATE_INTIMATION", "DUPLICATE_SUSPECTED", "DECLARATION_CONFLICT"} & set(d.flags)
    d.note("R5", "early, late or duplicate flags", sorted(r5))
    if r5:
        d.rule = "R5"
        d.status = "MANUAL_REVIEW"
        return _finish(d, facts, gross, payable)

    # ---- R6: NCB advisory.
    stake = ncb_at_stake(policy)
    r6 = stake > 0 and payable < stake
    d.note("R6", "NCB at stake > payout", r6)
    if r6:
        d.rule = "R6"
        d.status = "CUSTOMER_CONFIRMATION_PENDING"
        d.add_flag("NCB_ADVISORY")
        d.notifications = ["NCB_ADVISORY"]
        return _finish(d, facts, gross, payable)

    # ---- R7: fast track.
    r7 = payable <= FAST_TRACK_MAX_INR and bool(facts.get("network_garage"))
    d.note("R7", "payout <= 25000 and network garage", r7)
    if r7:
        d.rule = "R7"
        d.status = "FAST_TRACK_APPROVED"
        d.notifications = ["APPROVED"]
        return _finish(d, facts, gross, payable)

    # ---- R8: everything else.
    d.rule = "R8"
    d.status = "MANUAL_REVIEW"
    return _finish(d, facts, gross, payable)


def _finish(d, facts, gross, payable):
    d.estimated_payable_inr = payable
    if payable is None or gross is None:
        d.customer_pays_inr = None
    else:
        d.customer_pays_inr = gross - payable
    d.facts["estimated_payable_inr"] = payable
    return d
