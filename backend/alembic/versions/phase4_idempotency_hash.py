"""Phase 4: Add request_hash column to idempotency_keys table.

Revision ID: phase4_idempotency_hash
Revises: phase2b_hardening
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "phase4_idempotency_hash"
down_revision = "phase2b_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "idempotency_keys",
        sa.Column("request_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_idempotency_keys_request_hash"),
        "idempotency_keys",
        ["request_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_idempotency_keys_request_hash"), table_name="idempotency_keys")
    op.drop_column("idempotency_keys", "request_hash")
