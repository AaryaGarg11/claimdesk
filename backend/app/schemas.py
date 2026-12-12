from typing import List, Optional

from pydantic import BaseModel, Field


class Declaration(BaseModel):
    driver_had_valid_licence: bool = True
    alcohol_involved: bool = False
    commercial_use: bool = False
    cause: str = "collision"
    # None = not stated (API callers from before this field existed).
    # True = the car was parked, so there was no driver to check a licence for.
    car_was_parked: Optional[bool] = None


class EstimateLineIn(BaseModel):
    item: str = ""
    part_type: str = "metal"
    amount_inr: int = Field(default=0, ge=0)


class ClaimCreate(BaseModel):
    claim_id: Optional[str] = None
    policy_no: str
    claim_type: str
    incident_date: str
    reported_at: Optional[str] = None
    garage_id: Optional[str] = None
    garage_name: Optional[str] = None
    description: str = ""
    declarations: Declaration = Field(default_factory=Declaration)
    documents_submitted: List[str] = Field(default_factory=list)
    estimate: List[EstimateLineIn] = Field(default_factory=list)


class EstimateReplace(BaseModel):
    lines: List[EstimateLineIn] = Field(default_factory=list)
    actor: str = "ops"


class NoteCreate(BaseModel):
    body: str
    actor: str = "ops"
    is_internal: bool = False


class StatusChange(BaseModel):
    status: str
    reason: Optional[str] = None
    actor: str = "ops"
    approved_amount_inr: Optional[int] = Field(default=None, ge=0)


class ActorOnly(BaseModel):
    actor: str = "ops"
    reason: Optional[str] = None


class DocumentAdd(BaseModel):
    doc_code: str
    actor: str = "customer"


class CopilotAsk(BaseModel):
    message: str
    actor: str = "ops:Ritu"


class SlaRequest(BaseModel):
    now: str
