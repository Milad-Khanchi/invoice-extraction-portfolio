"""Database schema. The migration history is frozen separately."""
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Numeric,
    String, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB}


class Timestamp:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Tenant(Timestamp, Base):
    __tablename__ = "tenants"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]


class User(Timestamp, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str] = mapped_column(deferred=True)


class LoginSession(Timestamp, Base):
    __tablename__ = "sessions"
    token_digest: Mapped[bytes] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class InvoiceRecord(Timestamp, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "created_by_user_id"], ["users.tenant_id", "users.id"]),
        UniqueConstraint("tenant_id", "invoice_id"),
        UniqueConstraint("tenant_id", "created_by_user_id", "invoice_id"),
        CheckConstraint("overall_score BETWEEN 0 AND 100", name="invoice_score_range"),
        CheckConstraint("status IN ('ready','needs_review')", name="invoice_status"),
        Index("ix_invoice_history", "tenant_id", "created_at", "invoice_id"),
    )
    invoice_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID]
    created_by_user_id: Mapped[UUID]
    extraction_json: Mapped[dict]
    overall_score: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    score_version: Mapped[str]
    status: Mapped[str]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Attempt(Timestamp, Base):
    __tablename__ = "extraction_attempts"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "invoice_id"], ["invoices.tenant_id", "invoices.invoice_id"]),
        CheckConstraint("attempt_no > 0 AND duration_ms >= 0", name="attempt_bounds"),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0 AND cost >= 0", name="usage_bounds"),
        CheckConstraint("route IN ('text','vision')", name="attempt_route"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    invoice_id: Mapped[UUID] = mapped_column(primary_key=True)
    attempt_no: Mapped[int] = mapped_column(primary_key=True)
    route: Mapped[str]
    outcome: Mapped[str]
    model: Mapped[str]
    engine_version: Mapped[str]
    score_version: Mapped[str | None]
    scores_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    reason_codes: Mapped[list[str]] = mapped_column(JSONB)
    duration_ms: Mapped[int]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 10))
    currency: Mapped[str] = mapped_column(String(3))


class UploadRequest(Base):
    __tablename__ = "upload_requests"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(["tenant_id", "user_id", "invoice_id"],
                             ["invoices.tenant_id", "invoices.created_by_user_id", "invoices.invoice_id"]),
        CheckConstraint("state IN ('active','failed','complete')", name="upload_state"),
        CheckConstraint("(state = 'complete') = (invoice_id IS NOT NULL)", name="upload_result"),
        CheckConstraint("(state = 'active') = (lease_until IS NOT NULL)", name="upload_lease"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    content_digest: Mapped[bytes]
    state: Mapped[str]
    lease_until: Mapped[datetime | None]
    attempt_id: Mapped[UUID]
    invoice_id: Mapped[UUID | None]


class Original(Timestamp, Base):
    __tablename__ = "invoice_originals"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "invoice_id"], ["invoices.tenant_id", "invoices.invoice_id"]),
        CheckConstraint("size_bytes BETWEEN 1 AND 20971520", name="original_size"),
        CheckConstraint("media_type IN ('application/pdf','image/jpeg','image/png')", name="original_type"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    invoice_id: Mapped[UUID] = mapped_column(primary_key=True)
    object_id: Mapped[UUID] = mapped_column(unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[bytes]
