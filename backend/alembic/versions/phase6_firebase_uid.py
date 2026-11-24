"""Phase 6: Add firebase_uid to users table.

Revision ID: phase6_firebase_uid
Revises: phase4_idempotency_hash
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "phase6_firebase_uid"
down_revision = "phase4_idempotency_hash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Safely add nullable firebase_uid column without affecting existing records
    op.add_column(
        "users",
        sa.Column("firebase_uid", sa.String(length=128), nullable=True),
    )
    op.create_index(
        op.f("ix_users_firebase_uid"),
        "users",
        ["firebase_uid"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_users_firebase_uid"), table_name="users")
    op.drop_column("users", "firebase_uid")
