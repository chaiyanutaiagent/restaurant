"""ERP inbox; immutable confirmation events link to existing journal entries."""
from uuid import UUID as UUIDType

from sqlalchemy import CheckConstraint, ForeignKey, Integer, JSON, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import UUIDMixin, TimestampMixin


class IntakeSubmission(UUIDMixin, TimestampMixin, Base):
    __tablename__ = 'intake_submissions'
    __table_args__ = (
        UniqueConstraint('company_id', 'request_id', name='uq_intake_company_request'),
        CheckConstraint('version > 0', name='intake_version_positive'),
        CheckConstraint("status IN ('draft','admin_pending','submitter_action','accounting_pending','accounting_confirmed','rejected','cancelled')", name='intake_status_valid'),
    )
    company_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), index=True)
    branch_id: Mapped[UUIDType | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    brand_id: Mapped[UUIDType | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    submitted_by: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    payload_hash: Mapped[str] = mapped_column(String(64))
    duplicate_key: Mapped[str] = mapped_column(String(64), index=True)
    original_text: Mapped[str] = mapped_column(Text)
    classification: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30), default='draft', index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    admin_confirmed_by: Mapped[UUIDType | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    accounting_confirmed_by: Mapped[UUIDType | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class IntakeEvent(UUIDMixin, TimestampMixin, Base):
    __tablename__ = 'intake_events'
    __table_args__ = (UniqueConstraint('submission_id', 'version', name='uq_intake_event_version'),)
    company_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), index=True)
    submission_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), ForeignKey('intake_submissions.id'), index=True)
    actor_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text, default='')
    snapshot: Mapped[dict] = mapped_column(JSON)


class IntakeEvidence(UUIDMixin, TimestampMixin, Base):
    __tablename__ = 'intake_evidence'
    __table_args__ = (
        UniqueConstraint('submission_id', 'request_id', name='uq_intake_evidence_request'),
        CheckConstraint('octet_length(content) BETWEEN 1 AND 5242880', name='intake_evidence_size'),
    )
    company_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), index=True)
    submission_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), ForeignKey('intake_submissions.id'), index=True)
    request_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    uploaded_by: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    media_type: Mapped[str] = mapped_column(String(30))
    content: Mapped[bytes] = mapped_column(LargeBinary)


class IntakeExport(UUIDMixin, TimestampMixin, Base):
    __tablename__ = 'intake_exports'
    __table_args__ = (UniqueConstraint('company_id', 'request_id', name='uq_intake_export_request'),)
    company_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True), index=True)
    request_id: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[UUIDType] = mapped_column(UUID(as_uuid=True))
    payload_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    snapshots: Mapped[list] = mapped_column(JSON)
