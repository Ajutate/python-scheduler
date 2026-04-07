import enum
import uuid
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

from sqlalchemy import DateTime, Enum, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProcessingStatus(str, enum.Enum):
    FETCHED = "FETCHED"
    INITIATED = "INITIATED"
    SUCCESS = "SUCCESS"
    RESPONSE_SENT = "RESPONSE_SENT"
    FAILED = "FAILED"


class BulkQueryReport(Base):
    """Batch-level report: one row per bulk request."""

    __tablename__ = "bulk_query_report"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    number_of_records: Mapped[int] = mapped_column(nullable=False, default=0)
    processed_records: Mapped[int] = mapped_column(nullable=False, default=0)
    success_count: Mapped[int] = mapped_column(nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(nullable=False, default=0)
    failed_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duplicate_count: Mapped[int] = mapped_column(nullable=False, default=0)  # records skipped as (case_number+iteration) duplicates
    request_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(IST))
    response_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    total_processing_time: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # e.g. "12.34s"


class BulkQueryAudit(Base):
    """Single source of truth for every fetched HL query — fetch, agent processing, and push state."""

    __tablename__ = "bulk_query_audit"
    __table_args__ = (
        UniqueConstraint("case_number", "no_of_interactions", name="uq_case_interactions"),
    )

    query_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    case_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    account_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mobile_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    customer_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)   # email body
    agent_id: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, index=True)  # 'a1' | 'a2' — assigned by alloter
    status: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True
    )  # NULL = pending agent pickup; INITIATED | SUCCESS | FAILED after that
    detected_intent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON e.g. {"valid_intent": [...], "invalid_intent": [...]}
    intent_is_valid: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # 'VALID' | 'INVALID'
    response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tool_used: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON array of tool call details
    tool_response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON array of tool results returned by MCP tools
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    create_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(IST))  # alloter insertion time
    request_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)  # set when agent marks INITIATED (actual agent start time)
    response_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    processing_time: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # e.g. "12.34s" — agent start to finish duration
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(IST),
        onupdate=lambda: datetime.now(IST),
    )
    sf_status: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # 'PULL' = fetched/pending push; 'PUSH' = pushed to Salesforce
    no_of_interactions: Mapped[Optional[int]] = mapped_column(nullable=True)  # interaction counter from Pull API (used for dedup with case_number)


def generate_batch_id() -> str:
    return uuid.uuid4().hex
