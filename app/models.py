import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base


class ProcessingStatus(str, enum.Enum):
    PENDING = "PENDING"
    FETCHED = "FETCHED"
    PROCESSING = "PROCESSING"
    AGENT_COMPLETED = "AGENT_COMPLETED"
    RESPONSE_SENT = "RESPONSE_SENT"
    FAILED = "FAILED"


class HLQuery(Base):
    """Stores each HL query fetched from the external bulk API."""

    __tablename__ = "hl_queries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    external_id = Column(String(255), unique=True, nullable=False, index=True)
    account_number = Column(String(100), nullable=False, index=True)
    mobile_number = Column(String(50), nullable=True)
    case_number = Column(String(100), nullable=False, index=True)
    email_body = Column(Text, nullable=False)
    status = Column(
        Enum(ProcessingStatus),
        nullable=False,
        default=ProcessingStatus.PENDING,
        index=True,
    )
    agent_response = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    batch_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    audit_logs = relationship("AuditLog", back_populates="hl_query", cascade="all, delete-orphan")


class BulkQueryReport(Base):
    """Batch-level report: one row per bulk request."""

    __tablename__ = "bulk_query_report"

    batch_id = Column(String(64), primary_key=True)
    number_of_records = Column(Integer, nullable=False, default=0)
    processed_records = Column(Integer, nullable=False, default=0)
    success_count = Column(Integer, nullable=False, default=0)
    failed_count = Column(Integer, nullable=False, default=0)
    failed_reason = Column(Text, nullable=True)
    request_timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    response_timestamp = Column(DateTime(timezone=True), nullable=True)
    total_processing_time = Column(String(50), nullable=True)  # e.g. "12.34s"

    # relationship to per-record audit
    record_audits = relationship("BulkQueryAudit", back_populates="report", cascade="all, delete-orphan")


class BulkQueryAudit(Base):
    """Per-record audit within a batch."""

    __tablename__ = "bulk_query_audit"

    query_id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(String(64), ForeignKey("bulk_query_report.batch_id"), nullable=False, index=True)
    case_number = Column(String(100), nullable=False)
    status = Column(String(50), nullable=False, default="PENDING")
    detected_intent = Column(Text, nullable=True)
    customer_query = Column(Text, nullable=True)
    request_timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    response_timestamp = Column(DateTime(timezone=True), nullable=True)

    report = relationship("BulkQueryReport", back_populates="record_audits")


class AuditLog(Base):
    """Audit trail for every state change and action on an HL query."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    hl_query_id = Column(Integer, ForeignKey("hl_queries.id"), nullable=False, index=True)
    action = Column(String(100), nullable=False)
    old_status = Column(String(50), nullable=True)
    new_status = Column(String(50), nullable=True)
    details = Column(Text, nullable=True)
    timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    hl_query = relationship("HLQuery", back_populates="audit_logs")


def generate_batch_id() -> str:
    return uuid.uuid4().hex
