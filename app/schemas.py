from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


# --- HL Query Schemas ---

class HLQueryBase(BaseModel):
    external_id: str
    account_number: str
    mobile_number: Optional[str] = None
    case_number: str
    email_body: str


class HLQueryResponse(HLQueryBase):
    id: int
    status: str
    agent_response: Optional[str] = None
    error_message: Optional[str] = None
    batch_id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AuditLogResponse(BaseModel):
    id: int
    hl_query_id: int
    action: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None
    details: Optional[str] = None
    timestamp: datetime

    model_config = {"from_attributes": True}


# --- External API Schemas ---

class ExternalHLRecord(BaseModel):
    """Schema for a single record returned by the external HL bulk API."""
    id: str
    account_number: str
    mobile_number: Optional[str] = None
    case_number: str
    email_body: str
    raw_data: Optional[dict] = None


class ExternalBulkResponse(BaseModel):
    """Schema for the external bulk API response envelope."""
    records: list[ExternalHLRecord]
    total: int
    has_more: bool


class AgentProcessingRequest(BaseModel):
    account_number: str
    mobile_number: Optional[str] = None
    email_body: str


class AgentProcessingResponse(BaseModel):
    result: str
    tool_calls: Optional[list[dict]] = None


class ResponsePushPayload(BaseModel):
    external_id: str
    case_number: str
    account_number: str
    agent_response: str


class SchedulerConfigUpdate(BaseModel):
    interval_seconds: int = Field(gt=0, le=86400)


class BulkProcessStatus(BaseModel):
    total_pending: int
    total_processing: int
    total_completed: int
    total_failed: int
    scheduler_running: bool
    interval_seconds: int


# --- Bulk Query Report / Audit Schemas ---

class BulkQueryReportResponse(BaseModel):
    batch_id: str
    number_of_records: int
    processed_records: int
    success_count: int
    failed_count: int
    failed_reason: Optional[str] = None
    request_timestamp: datetime
    response_timestamp: Optional[datetime] = None
    total_processing_time: Optional[str] = None

    model_config = {"from_attributes": True}


class BulkQueryAuditResponse(BaseModel):
    query_id: int
    batch_id: str
    case_number: str
    status: str
    detected_intent: Optional[str] = None
    customer_query: Optional[str] = None
    request_timestamp: datetime
    response_timestamp: Optional[datetime] = None

    model_config = {"from_attributes": True}
