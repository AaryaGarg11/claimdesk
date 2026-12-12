from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from .db import Base


class Policy(Base):
    __tablename__ = "policies"

    id = Column(Integer, primary_key=True)
    policy_no = Column(String, unique=True, nullable=False, index=True)
    holder_first_name = Column(String)
    city = Column(String)
    make_model = Column(String)
    reg_no = Column(String, unique=True, nullable=False, index=True)
    first_registration_date = Column(String)
    idv_inr = Column(Integer, default=0)
    start_date = Column(String)
    end_date = Column(String)
    zero_dep_addon = Column(Integer, default=0)
    ncb_percent = Column(Integer, default=0)
    base_od_premium_inr = Column(Integer, default=0)


class Garage(Base):
    __tablename__ = "garages"

    id = Column(Integer, primary_key=True)
    garage_id = Column(String, unique=True, nullable=False, index=True)
    name = Column(String)
    city = Column(String)
    network = Column(Integer, default=0)


class Claim(Base):
    __tablename__ = "claims"

    id = Column(Integer, primary_key=True)
    claim_id = Column(String, unique=True, nullable=False, index=True)
    policy_id = Column(Integer, ForeignKey("policies.id"), nullable=False)
    garage_id = Column(String, ForeignKey("garages.garage_id"))
    claim_type = Column(String)
    incident_date = Column(String)
    reported_at = Column(String)
    description = Column(Text, default="")

    # declarations, stored as facts
    driver_had_valid_licence = Column(Integer, default=1)
    alcohol_involved = Column(Integer, default=0)
    commercial_use = Column(Integer, default=0)
    cause = Column(String, default="collision")

    status = Column(String, default="SUBMITTED", index=True)
    status_updated_at = Column(String)
    created_at = Column(String)
    updated_at = Column(String)

    estimated_payable_inr = Column(Integer, nullable=True)
    customer_pays_inr = Column(Integer, nullable=True)
    gross_estimate_inr = Column(Integer, nullable=True)
    reminders_sent = Column(Integer, default=0)
    last_reminder_at = Column(String, nullable=True)
    approved_amount_inr = Column(Integer, nullable=True)
    car_was_parked = Column(Integer, nullable=True)
    garage_name = Column(String, nullable=True)

    engine_rule = Column(String, nullable=True)
    engine_decision = Column(Text, nullable=True)
    engine_ran_at = Column(String, nullable=True)


class EstimateLine(Base):
    __tablename__ = "estimate_lines"

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False)
    position = Column(Integer, default=0)
    item = Column(String)
    part_type = Column(String)
    amount_inr = Column(Integer, default=0)
    depreciation_rate_percent = Column(Integer, nullable=True)
    net_allowed_inr = Column(Integer, nullable=True)


class ClaimDocument(Base):
    __tablename__ = "claim_documents"
    __table_args__ = (UniqueConstraint("claim_id", "doc_code"),)

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False)
    doc_code = Column(String, nullable=False)
    file_name = Column(String, nullable=True)
    submitted_at = Column(String)
    added_by = Column(String, default="customer")


class ClaimFlag(Base):
    __tablename__ = "claim_flags"
    __table_args__ = (UniqueConstraint("claim_id", "flag"),)

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False)
    flag = Column(String, nullable=False)
    set_by = Column(String, default="engine")
    set_at = Column(String)
    reason = Column(String, nullable=True)


class ClaimNote(Base):
    __tablename__ = "claim_notes"

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False)
    body = Column(Text)
    author = Column(String)
    is_internal = Column(Integer, default=0)
    created_at = Column(String)


class StatusHistory(Base):
    __tablename__ = "status_history"

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False, index=True)
    from_status = Column(String, nullable=True)
    to_status = Column(String)
    actor = Column(String)
    reason = Column(String, nullable=True)
    changed_at = Column(String)


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=False, index=True)
    template = Column(String)
    policy_no = Column(String, nullable=True)
    payload_json = Column(Text, default="{}")
    status = Column(String, default="sent")
    created_at = Column(String)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True)
    claim_id = Column(Integer, ForeignKey("claims.id"), nullable=True, index=True)
    actor = Column(String)
    action = Column(String)
    detail_json = Column(Text, default="{}")
    created_at = Column(String)
