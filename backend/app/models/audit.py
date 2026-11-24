"""Audit logs (append-only JSONB) and idempotency keys."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from sqlalchemy.ext.compiler import compiles

@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


class AuditLog(Base):
    """
    Append-only audit trail. NEVER updated or deleted.
    PostgreSQL BEFORE UPDATE OR DELETE trigger enforces immutability.
    Stores JSONB before/after snapshots for every mutation.
    """
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
        comment="NULL for system-generated events"
    )
    role: Mapped[str | None] = mapped_column(String(32), nullable=True,
                                              comment="Snapshot of user role at time of action")
    action: Mapped[str] = mapped_column(String(64), nullable=False,
                                         comment="e.g. CREATE, UPDATE, DELETE, POST_INVOICE, DISPATCH")
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False,
                                              comment="Table name, e.g. invoices, stock_ledger")
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True,
                                                   comment="UUID of the affected row")
    before_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True,
                                                      comment="Row state before mutation")
    after_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True,
                                                     comment="Row state after mutation")
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )


class IdempotencyKey(Base):
    """
    Deduplicates offline salesman order syncs and other critical POST endpoints.
    client_uuid is generated on-device (IndexedDB/localStorage) before network submission.
    """
    __tablename__ = "idempotency_keys"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    # Client-generated UUID (device-side idempotency key)
    client_uuid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # Which endpoint this key is for (e.g. POST /api/v1/orders)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    # SHA-256 hash of the request payload to detect payload mutation
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # HTTP status code of the first successful response (for replaying)
    response_status: Mapped[int | None] = mapped_column(nullable=True)
    # JSON response body stored as text (replayed on duplicate requests)
    response_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )
    # Keys expire after 7 days (not enforced by DB, handled in service layer)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
