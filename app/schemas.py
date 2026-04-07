from pydantic import BaseModel
from typing import Optional


# --- External API Schemas ---

class ExternalHLRecord(BaseModel):
    """Schema for a single record returned by the external HL bulk API."""
    id: str                          # maps from "Id"
    account_number: str              # maps from "HDFC_DASH_File_Number__r.Name"
    mobile_number: Optional[str] = None  # maps from "Account.PersonMobilePhone"
    case_number: str                 # maps from "CaseNumber"
    email_body: str                  # maps from "Description"
    no_of_interactions: Optional[int] = None  # maps from "No_of_Interaction__c"
    raw_data: Optional[dict] = None


class ExternalBulkResponse(BaseModel):
    """Schema for the external bulk API response envelope."""
    records: list[ExternalHLRecord]
    total: int
    has_more: bool


class ResponsePushPayload(BaseModel):
    """Payload shape expected by the external push API (PATCH)."""
    AgentAssistStatus_c: str                     # "valid" | "invalid"
    AgentAssistResponse__c: Optional[str] = None # agent response text
    AgentAssistFlag__c: str                      # "C" (completed) | "F" (failed)


class BulkPushRequest(BaseModel):
    """Envelope for the external bulk push API."""
    allOrNone: bool = False
    records: list[ResponsePushPayload]
