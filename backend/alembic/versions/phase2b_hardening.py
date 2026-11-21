"""Phase 2b: Schema hardening, trigger tightening & missing constraints.

Revision ID: phase2b_hardening
Revises: phase2_initial_schema
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "phase2b_hardening"
down_revision = "phase2_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. IMMUTABILITY TRIGGERS ──────────────────────────────────────────────

    # A. invoices: BEFORE UPDATE trigger blocking financial & identity mutations.
    # Only status transition POSTED -> CANCELLED_BY_CN (plus updated_at, notes) is permitted.
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_invoices_immutable_fields()
        RETURNS TRIGGER AS $$
        BEGIN
            -- Block mutations to identity, financial, and creation fields
            IF NEW.id IS DISTINCT FROM OLD.id OR
               NEW.sales_order_id IS DISTINCT FROM OLD.sales_order_id OR
               NEW.customer_id IS DISTINCT FROM OLD.customer_id OR
               NEW.created_by IS DISTINCT FROM OLD.created_by OR
               NEW.invoice_number IS DISTINCT FROM OLD.invoice_number OR
               NEW.invoice_date IS DISTINCT FROM OLD.invoice_date OR
               NEW.taxable_amount IS DISTINCT FROM OLD.taxable_amount OR
               NEW.cgst_amount IS DISTINCT FROM OLD.cgst_amount OR
               NEW.sgst_amount IS DISTINCT FROM OLD.sgst_amount OR
               NEW.igst_amount IS DISTINCT FROM OLD.igst_amount OR
               NEW.grand_total IS DISTINCT FROM OLD.grand_total OR
               NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION
                    'Invoice % financial, tax, and identity fields are immutable after posting.',
                    OLD.invoice_number;
            END IF;

            -- Status state machine: ONLY allow POSTED -> CANCELLED_BY_CN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'POSTED' AND NEW.status = 'CANCELLED_BY_CN' THEN
                    NULL; -- Valid reversal via Credit Note
                ELSE
                    RAISE EXCEPTION
                        'Invalid invoice status transition from % to % for invoice %. Only POSTED -> CANCELLED_BY_CN is permitted.',
                        OLD.status, NEW.status, OLD.invoice_number;
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_invoices_immutable_fields
        BEFORE UPDATE ON invoices
        FOR EACH ROW EXECUTE FUNCTION fn_invoices_immutable_fields();
    """)

    # B. invoice_lines: BEFORE UPDATE OR DELETE trigger
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_invoice_lines_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'invoice_lines rows are immutable. DELETE of id=% is forbidden.', OLD.id;
            ELSIF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION
                    'invoice_lines rows are immutable. UPDATE of id=% is forbidden.', OLD.id;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_invoice_lines_immutable
        BEFORE UPDATE OR DELETE ON invoice_lines
        FOR EACH ROW EXECUTE FUNCTION fn_invoice_lines_immutable();
    """)

    # C. fifo_layer_consumptions: BEFORE UPDATE OR DELETE trigger
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_fifo_layer_consumptions_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'fifo_layer_consumptions rows are immutable. DELETE of id=% is forbidden.', OLD.id;
            ELSIF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION
                    'fifo_layer_consumptions rows are immutable. UPDATE of id=% is forbidden.', OLD.id;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_fifo_layer_consumptions_immutable
        BEFORE UPDATE OR DELETE ON fifo_layer_consumptions
        FOR EACH ROW EXECUTE FUNCTION fn_fifo_layer_consumptions_immutable();
    """)

    # ── 2. CHECK CONSTRAINTS ──────────────────────────────────────────────────
    op.create_check_constraint(
        "ck_fcl_remaining_lte_initial",
        "fifo_cost_layers",
        "remaining_qty_base <= initial_qty_base",
    )
    op.create_check_constraint(
        "ck_inv_gst_mutually_exclusive",
        "invoices",
        "NOT ((cgst_amount > 0 OR sgst_amount > 0) AND igst_amount > 0)",
    )
    op.create_check_constraint(
        "ck_il_gst_mutually_exclusive",
        "invoice_lines",
        "NOT ((cgst_amount > 0 OR sgst_amount > 0) AND igst_amount > 0)",
    )
    op.create_check_constraint(
        "ck_pr_good_output_nonneg",
        "production_runs",
        "good_output_packets IS NULL OR good_output_packets >= 0",
    )
    op.create_check_constraint(
        "ck_pr_damaged_pouches_nonneg",
        "production_runs",
        "damaged_pouches IS NULL OR damaged_pouches >= 0",
    )
    op.create_check_constraint(
        "ck_pr_cartons_used_nonneg",
        "production_runs",
        "cartons_used IS NULL OR cartons_used >= 0",
    )
    op.create_check_constraint(
        "ck_pr_scaling_factor_pos",
        "production_runs",
        "scaling_factor IS NULL OR scaling_factor > 0",
    )
    op.create_check_constraint(
        "ck_pv_shelf_life_pos",
        "product_variants",
        "shelf_life_days > 0",
    )

    # ── 3. UNIQUE CONSTRAINTS ─────────────────────────────────────────────────
    op.create_unique_constraint(
        "uq_bom_versions_bom_ver",
        "bom_versions",
        ["bom_id", "version_number"],
    )
    op.create_unique_constraint(
        "uq_bom_lines_ver_item",
        "bom_lines",
        ["bom_version_id", "item_id"],
    )
    op.create_unique_constraint(
        "uq_product_variants_item_id",
        "product_variants",
        ["item_id"],
    )


def downgrade() -> None:
    # ── Drop unique constraints ───────────────────────────────────────────────
    op.drop_constraint("uq_product_variants_item_id", "product_variants", type_="unique")
    op.drop_constraint("uq_bom_lines_ver_item", "bom_lines", type_="unique")
    op.drop_constraint("uq_bom_versions_bom_ver", "bom_versions", type_="unique")

    # ── Drop check constraints ────────────────────────────────────────────────
    op.drop_constraint("ck_pv_shelf_life_pos", "product_variants", type_="check")
    op.drop_constraint("ck_pr_scaling_factor_pos", "production_runs", type_="check")
    op.drop_constraint("ck_pr_cartons_used_nonneg", "production_runs", type_="check")
    op.drop_constraint("ck_pr_damaged_pouches_nonneg", "production_runs", type_="check")
    op.drop_constraint("ck_pr_good_output_nonneg", "production_runs", type_="check")
    op.drop_constraint("ck_il_gst_mutually_exclusive", "invoice_lines", type_="check")
    op.drop_constraint("ck_inv_gst_mutually_exclusive", "invoices", type_="check")
    op.drop_constraint("ck_fcl_remaining_lte_initial", "fifo_cost_layers", type_="check")

    # ── Drop triggers & functions ─────────────────────────────────────────────
    op.execute("DROP TRIGGER IF EXISTS trg_fifo_layer_consumptions_immutable ON fifo_layer_consumptions")
    op.execute("DROP FUNCTION IF EXISTS fn_fifo_layer_consumptions_immutable()")

    op.execute("DROP TRIGGER IF EXISTS trg_invoice_lines_immutable ON invoice_lines")
    op.execute("DROP FUNCTION IF EXISTS fn_invoice_lines_immutable()")

    op.execute("DROP TRIGGER IF EXISTS trg_invoices_immutable_fields ON invoices")
    op.execute("DROP FUNCTION IF EXISTS fn_invoices_immutable_fields()")
