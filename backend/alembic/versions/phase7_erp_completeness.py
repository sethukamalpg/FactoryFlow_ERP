"""Phase 7: Add item reorder_level, production scrap_qty_base, and credit_note return_condition.

Revision ID: phase7_erp_completeness
Revises: phase6_firebase_uid
Create Date: 2026-11-25
"""
from alembic import op
import sqlalchemy as sa
from decimal import Decimal

revision = "phase7_erp_completeness"
down_revision = "phase6_firebase_uid"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "items",
        sa.Column(
            "reorder_level",
            sa.Numeric(14, 4),
            nullable=False,
            server_default=sa.text("0.0000"),
        ),
    )
    op.create_check_constraint(
        "ck_items_reorder_level_nonneg",
        "items",
        "reorder_level >= 0",
    )

    op.add_column(
        "production_runs",
        sa.Column(
            "scrap_qty_base",
            sa.Numeric(14, 4),
            nullable=False,
            server_default=sa.text("0.0000"),
        ),
    )
    op.create_check_constraint(
        "ck_pr_scrap_qty_nonneg",
        "production_runs",
        "scrap_qty_base >= 0",
    )

    op.add_column(
        "credit_notes",
        sa.Column("return_condition", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("credit_notes", "return_condition")
    op.drop_constraint("ck_pr_scrap_qty_nonneg", "production_runs", type_="check")
    op.drop_column("production_runs", "scrap_qty_base")
    op.drop_constraint("ck_items_reorder_level_nonneg", "items", type_="check")
    op.drop_column("items", "reorder_level")
