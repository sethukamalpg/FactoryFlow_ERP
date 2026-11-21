"""FactoryFlow Phase 2: All 29 domain & supporting tables + PostgreSQL immutability triggers.

Revision: phase2_initial_schema
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers
revision = "phase2_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── ENUMS ──────────────────────────────────────────────────────────────────
    op.execute("CREATE TYPE user_role_enum AS ENUM ('SALESMAN','ADMIN','PRODUCTION','AUDITOR','OWNER')")
    op.execute("CREATE TYPE item_type_enum AS ENUM ('RAW_MATERIAL','FINISHED_GOOD','PACKAGING','CONSUMABLE')")
    op.execute("CREATE TYPE customer_type_enum AS ENUM ('RETAILER','DISTRIBUTOR','WHOLESALER','DIRECT')")
    op.execute("CREATE TYPE production_run_status_enum AS ENUM ('PLANNED','IN_PROGRESS','COMPLETED','CANCELLED')")
    op.execute("CREATE TYPE variance_type_enum AS ENUM ('INPUT_INGREDIENT','OUTPUT_YIELD','PACKAGING_POUCH','PACKAGING_CARTON')")
    op.execute("CREATE TYPE purchase_status_enum AS ENUM ('DRAFT','RECEIVED','CANCELLED')")
    op.execute("CREATE TYPE ledger_txn_type_enum AS ENUM ('PURCHASE_RECEIPT','PRODUCTION_CONSUMPTION','PRODUCTION_OUTPUT','SALE_DISPATCH','CREDIT_NOTE_RETURN','ADJUSTMENT_IN','ADJUSTMENT_OUT','OPENING_BALANCE')")
    op.execute("CREATE TYPE sales_order_status_enum AS ENUM ('DRAFT','CONFIRMED','SHORTAGE_WARNING','INVOICED','DISPATCHED','CANCELLED')")
    op.execute("CREATE TYPE invoice_status_enum AS ENUM ('POSTED','CANCELLED_BY_CN')")
    op.execute("CREATE TYPE payment_mode_enum AS ENUM ('CASH','BANK_TRANSFER','CHEQUE','UPI','CREDIT')")

    # ── USERS ──────────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("role", postgresql.ENUM("SALESMAN","ADMIN","PRODUCTION","AUDITOR","OWNER", name="user_role_enum", create_type=False), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_username", "users", ["username"])
    op.create_index("ix_users_email", "users", ["email"])

    # ── SUPPLIERS ─────────────────────────────────────────────────────────────
    op.create_table(
        "suppliers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("gstin", sa.String(15), nullable=True),
        sa.Column("state_code", sa.String(2), nullable=False, server_default=sa.text("'TN'")),
        sa.Column("contact_name", sa.String(255), nullable=True),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ── CUSTOMERS ─────────────────────────────────────────────────────────────
    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("customer_type", postgresql.ENUM("RETAILER","DISTRIBUTOR","WHOLESALER","DIRECT", name="customer_type_enum", create_type=False), nullable=False, server_default=sa.text("'RETAILER'")),
        sa.Column("state_code", sa.String(2), nullable=False, server_default=sa.text("'TN'")),
        sa.Column("gstin", sa.String(15), nullable=True),
        sa.Column("credit_limit", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("credit_limit >= 0", name="ck_customers_credit_limit_nonneg"),
    )

    # ── ITEMS (NO current_stock) ───────────────────────────────────────────────
    op.create_table(
        "items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("item_type", postgresql.ENUM("RAW_MATERIAL","FINISHED_GOOD","PACKAGING","CONSUMABLE", name="item_type_enum", create_type=False), nullable=False),
        sa.Column("base_unit", sa.String(16), nullable=False),
        sa.Column("display_unit", sa.String(16), nullable=False),
        sa.Column("conversion_factor", sa.Numeric(14, 4), nullable=False, server_default=sa.text("1.0000")),
        sa.Column("gst_rate", sa.Numeric(9, 4), nullable=False, server_default=sa.text("5.0000")),
        sa.Column("hsn_code", sa.String(8), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("sku", name="uq_items_sku"),
        sa.CheckConstraint("conversion_factor > 0", name="ck_items_conversion_factor_pos"),
        sa.CheckConstraint("gst_rate >= 0", name="ck_items_gst_rate_nonneg"),
    )
    op.create_index("ix_items_sku", "items", ["sku"])

    # ── BOMS ──────────────────────────────────────────────────────────────────
    op.create_table(
        "boms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ── PRODUCT VARIANTS ──────────────────────────────────────────────────────
    op.create_table(
        "product_variants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("bom_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("boms.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("pack_weight_g", sa.Numeric(14, 4), nullable=False),
        sa.Column("packets_per_carton", sa.Numeric(14, 4), nullable=False, server_default=sa.text("20.0000")),
        sa.Column("selling_price", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("shelf_life_days", sa.Integer, nullable=False, server_default=sa.text("90")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("pack_weight_g > 0", name="ck_pv_pack_weight_pos"),
        sa.CheckConstraint("packets_per_carton > 0", name="ck_pv_ppc_pos"),
        sa.CheckConstraint("selling_price >= 0", name="ck_pv_selling_price_nonneg"),
    )
    op.create_index("ix_product_variants_item_id", "product_variants", ["item_id"])

    # ── BOM VERSIONS ──────────────────────────────────────────────────────────
    op.create_table(
        "bom_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("bom_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("boms.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_number", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("base_yield_weight_g", sa.Numeric(14, 4), nullable=False),
        sa.Column("variance_threshold_pct", sa.Numeric(9, 4), nullable=False, server_default=sa.text("3.0000")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("base_yield_weight_g > 0", name="ck_bv_yield_weight_pos"),
        sa.CheckConstraint("variance_threshold_pct >= 0", name="ck_bv_var_pct_nonneg"),
    )
    op.create_index("ix_bom_versions_bom_id", "bom_versions", ["bom_id"])

    # ── BOM LINES (raw dough ingredients) ─────────────────────────────────────
    op.create_table(
        "bom_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("bom_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_per_batch", sa.Numeric(14, 4), nullable=False),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.CheckConstraint("qty_per_batch > 0", name="ck_bom_lines_qty_pos"),
    )
    op.create_index("ix_bom_lines_bom_version_id", "bom_lines", ["bom_version_id"])

    # ── PACKAGING BOM LINES (variant-specific pouch & carton rules) ───────────
    op.create_table(
        "packaging_bom_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("bom_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_variant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_per_packet", sa.Numeric(14, 4), nullable=False),
        sa.CheckConstraint("qty_per_packet > 0", name="ck_pkg_bom_lines_qty_pos"),
    )
    op.create_index("ix_packaging_bom_lines_bom_version_id", "packaging_bom_lines", ["bom_version_id"])

    # ── PRODUCTION RUNS ───────────────────────────────────────────────────────
    op.create_table(
        "production_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("bom_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_variant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", postgresql.ENUM("PLANNED","IN_PROGRESS","COMPLETED","CANCELLED", name="production_run_status_enum", create_type=False), nullable=False, server_default=sa.text("'PLANNED'")),
        sa.Column("planned_packets", sa.Integer, nullable=False),
        sa.Column("scaling_factor", sa.Numeric(14, 4), nullable=True),
        sa.Column("good_output_packets", sa.Integer, nullable=True),
        sa.Column("damaged_pouches", sa.Integer, nullable=True, server_default=sa.text("0")),
        sa.Column("cartons_used", sa.Integer, nullable=True),
        sa.Column("labour_cost", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("overhead_cost", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("total_batch_cost", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False, server_default=sa.text("0.000000")),
        sa.Column("cost_per_packet", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.Column("expiry_date", sa.Date, nullable=True),
        sa.Column("run_date", sa.Date, nullable=False),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("planned_packets > 0", name="ck_pr_planned_packets_pos"),
        sa.CheckConstraint("labour_cost >= 0", name="ck_pr_labour_cost_nonneg"),
        sa.CheckConstraint("overhead_cost >= 0", name="ck_pr_overhead_cost_nonneg"),
        sa.CheckConstraint("total_batch_cost >= 0", name="ck_pr_total_batch_cost_nonneg"),
    )
    op.create_index("ix_production_runs_bom_version_id", "production_runs", ["bom_version_id"])
    op.create_index("ix_production_runs_batch_code", "production_runs", ["batch_code"])

    # ── PRODUCTION CONSUMPTIONS ───────────────────────────────────────────────
    op.create_table(
        "production_consumptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("production_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("production_runs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("planned_qty_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("actual_qty_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False, server_default=sa.text("0.000000")),
        sa.CheckConstraint("planned_qty_base > 0", name="ck_pc_planned_qty_pos"),
        sa.CheckConstraint("actual_qty_base >= 0", name="ck_pc_actual_qty_nonneg"),
    )
    op.create_index("ix_production_consumptions_run_id", "production_consumptions", ["production_run_id"])

    # ── PRODUCTION VARIANCES ──────────────────────────────────────────────────
    op.create_table(
        "production_variances",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("production_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("production_runs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("variance_type", postgresql.ENUM("INPUT_INGREDIENT","OUTPUT_YIELD","PACKAGING_POUCH","PACKAGING_CARTON", name="variance_type_enum", create_type=False), nullable=False),
        sa.Column("planned_qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("actual_qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("variance_pct", sa.Numeric(9, 4), nullable=False),
        sa.Column("is_flagged", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_production_variances_run_id", "production_variances", ["production_run_id"])

    # ── PURCHASES ─────────────────────────────────────────────────────────────
    op.create_table(
        "purchases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("purchase_date", sa.Date, nullable=False),
        sa.Column("status", postgresql.ENUM("DRAFT","RECEIVED","CANCELLED", name="purchase_status_enum", create_type=False), nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column("reference_no", sa.String(64), nullable=True),
        sa.Column("total_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("total_amount >= 0", name="ck_purchases_total_nonneg"),
    )
    op.create_index("ix_purchases_supplier_id", "purchases", ["supplier_id"])

    # ── PURCHASE LINES ────────────────────────────────────────────────────────
    op.create_table(
        "purchase_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("purchase_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("purchases.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False),
        sa.Column("line_total", sa.Numeric(14, 2), nullable=False),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.Column("expiry_date", sa.Date, nullable=True),
        sa.CheckConstraint("qty_base > 0", name="ck_pl_qty_pos"),
        sa.CheckConstraint("unit_cost_base > 0", name="ck_pl_unit_cost_pos"),
        sa.CheckConstraint("line_total >= 0", name="ck_pl_line_total_nonneg"),
    )
    op.create_index("ix_purchase_lines_purchase_id", "purchase_lines", ["purchase_id"])

    # ── STOCK LEDGER (append-only) ────────────────────────────────────────────
    op.create_table(
        "stock_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_delta_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False, server_default=sa.text("0.000000")),
        sa.Column("txn_type", postgresql.ENUM("PURCHASE_RECEIPT","PRODUCTION_CONSUMPTION","PRODUCTION_OUTPUT","SALE_DISPATCH","CREDIT_NOTE_RETURN","ADJUSTMENT_IN","ADJUSTMENT_OUT","OPENING_BALANCE", name="ledger_txn_type_enum", create_type=False), nullable=False),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.Column("ref_type", sa.String(64), nullable=True),
        sa.Column("ref_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("qty_delta_base != 0", name="ck_sl_qty_delta_nonzero"),
    )
    op.create_index("ix_stock_ledger_item_id", "stock_ledger", ["item_id"])
    op.create_index("ix_stock_ledger_fifo", "stock_ledger", ["item_id", "created_at", "id"])

    # ── FIFO COST LAYERS ──────────────────────────────────────────────────────
    op.create_table(
        "fifo_cost_layers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("initial_qty_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("remaining_qty_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.Column("expiry_date", sa.Date, nullable=True),
        sa.Column("ref_type", sa.String(64), nullable=True),
        sa.Column("ref_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("initial_qty_base > 0", name="ck_fcl_initial_qty_pos"),
        sa.CheckConstraint("remaining_qty_base >= 0", name="ck_fcl_remaining_qty_nonneg"),
        sa.CheckConstraint("unit_cost_base > 0", name="ck_fcl_unit_cost_pos"),
    )
    op.create_index("ix_fifo_cost_layers_item_id", "fifo_cost_layers", ["item_id"])
    op.create_index("ix_fifo_layers_fefo", "fifo_cost_layers", ["item_id", "expiry_date", "created_at", "id"])
    op.create_index("ix_fifo_layers_fifo", "fifo_cost_layers", ["item_id", "created_at", "id"])
    op.create_index("ix_fifo_cost_layers_batch_code", "fifo_cost_layers", ["batch_code"])

    # ── FIFO LAYER CONSUMPTIONS ───────────────────────────────────────────────
    op.create_table(
        "fifo_layer_consumptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("fifo_cost_layer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("fifo_cost_layers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ref_type", sa.String(64), nullable=False),
        sa.Column("ref_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("qty_consumed_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("qty_consumed_base > 0", name="ck_flc_qty_pos"),
    )
    op.create_index("ix_fifo_layer_consumptions_layer_id", "fifo_layer_consumptions", ["fifo_cost_layer_id"])

    # ── STOCK ADJUSTMENTS ─────────────────────────────────────────────────────
    op.create_table(
        "stock_adjustments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_delta_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("qty_delta_base != 0", name="ck_sa_qty_delta_nonzero"),
    )
    op.create_index("ix_stock_adjustments_item_id", "stock_adjustments", ["item_id"])

    # ── SALES ORDERS ──────────────────────────────────────────────────────────
    op.create_table(
        "sales_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("order_date", sa.Date, nullable=False),
        sa.Column("status", postgresql.ENUM("DRAFT","CONFIRMED","SHORTAGE_WARNING","INVOICED","DISPATCHED","CANCELLED", name="sales_order_status_enum", create_type=False), nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column("shortage_qty", sa.Numeric(14, 4), nullable=False, server_default=sa.text("0.0000")),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("shortage_qty >= 0", name="ck_so_shortage_qty_nonneg"),
    )
    op.create_index("ix_sales_orders_customer_id", "sales_orders", ["customer_id"])

    # ── SALES ORDER LINES ─────────────────────────────────────────────────────
    op.create_table(
        "sales_order_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("sales_order_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_ordered", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        sa.CheckConstraint("qty_ordered > 0", name="ck_sol_qty_pos"),
        sa.CheckConstraint("unit_price >= 0", name="ck_sol_price_nonneg"),
    )
    op.create_index("ix_sales_order_lines_order_id", "sales_order_lines", ["sales_order_id"])

    # ── INVOICES ──────────────────────────────────────────────────────────────
    op.create_table(
        "invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("sales_order_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_number", sa.String(64), nullable=False),
        sa.Column("invoice_date", sa.Date, nullable=False),
        sa.Column("status", postgresql.ENUM("POSTED","CANCELLED_BY_CN", name="invoice_status_enum", create_type=False), nullable=False, server_default=sa.text("'POSTED'")),
        sa.Column("taxable_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("cgst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("grand_total", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("invoice_number", name="uq_invoices_number"),
        sa.CheckConstraint("taxable_amount >= 0", name="ck_inv_taxable_nonneg"),
        sa.CheckConstraint("cgst_amount >= 0", name="ck_inv_cgst_nonneg"),
        sa.CheckConstraint("sgst_amount >= 0", name="ck_inv_sgst_nonneg"),
        sa.CheckConstraint("igst_amount >= 0", name="ck_inv_igst_nonneg"),
        sa.CheckConstraint("grand_total >= 0", name="ck_inv_grand_total_nonneg"),
    )
    op.create_index("ix_invoices_customer_id", "invoices", ["customer_id"])
    op.create_index("ix_invoices_number", "invoices", ["invoice_number"])
    op.create_index("ix_invoices_sales_order_id", "invoices", ["sales_order_id"])

    # ── INVOICE LINES ─────────────────────────────────────────────────────────
    op.create_table(
        "invoice_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        sa.Column("taxable_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(9, 4), nullable=False),
        sa.Column("cgst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("sgst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("igst_amount", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0.00")),
        sa.Column("line_total", sa.Numeric(14, 2), nullable=False),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.CheckConstraint("qty > 0", name="ck_il_qty_pos"),
        sa.CheckConstraint("unit_price >= 0", name="ck_il_price_nonneg"),
        sa.CheckConstraint("gst_rate >= 0", name="ck_il_gst_rate_nonneg"),
    )
    op.create_index("ix_invoice_lines_invoice_id", "invoice_lines", ["invoice_id"])

    # ── CREDIT NOTES ──────────────────────────────────────────────────────────
    op.create_table(
        "credit_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("credit_note_number", sa.String(64), nullable=False),
        sa.Column("credit_date", sa.Date, nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("restock_items", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("total_credit_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("credit_note_number", name="uq_credit_notes_number"),
        sa.CheckConstraint("total_credit_amount >= 0", name="ck_cn_total_nonneg"),
    )
    op.create_index("ix_credit_notes_invoice_id", "credit_notes", ["invoice_id"])

    # ── PAYMENTS ──────────────────────────────────────────────────────────────
    op.create_table(
        "payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("payment_date", sa.Date, nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("mode", postgresql.ENUM("CASH","BANK_TRANSFER","CHEQUE","UPI","CREDIT", name="payment_mode_enum", create_type=False), nullable=False, server_default=sa.text("'CASH'")),
        sa.Column("reference_no", sa.String(64), nullable=True),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("amount > 0", name="ck_pay_amount_pos"),
    )
    op.create_index("ix_payments_invoice_id", "payments", ["invoice_id"])

    # ── DISPATCHES ────────────────────────────────────────────────────────────
    op.create_table(
        "dispatches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dispatch_date", sa.Date, nullable=False),
        sa.Column("vehicle_number", sa.String(32), nullable=True),
        sa.Column("driver_name", sa.String(255), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_dispatches_invoice_id", "dispatches", ["invoice_id"])

    # ── DISPATCH LINES ────────────────────────────────────────────────────────
    op.create_table(
        "dispatch_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("dispatch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("dispatches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_line_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoice_lines.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty_dispatched_base", sa.Numeric(14, 4), nullable=False),
        sa.CheckConstraint("qty_dispatched_base > 0", name="ck_dl_qty_pos"),
    )
    op.create_index("ix_dispatch_lines_dispatch_id", "dispatch_lines", ["dispatch_id"])

    # ── BATCH DISPATCH ALLOCATIONS (multi-batch FEFO splits) ──────────────────
    op.create_table(
        "batch_dispatch_allocations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("dispatch_line_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("dispatch_lines.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("fifo_cost_layer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("fifo_cost_layers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_code", sa.String(64), nullable=True),
        sa.Column("qty_allocated_base", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost_base", sa.Numeric(18, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("qty_allocated_base > 0", name="ck_bda_qty_pos"),
    )
    op.create_index("ix_batch_dispatch_alloc_line_id", "batch_dispatch_allocations", ["dispatch_line_id"])

    # ── AUDIT LOGS (append-only JSONB) ────────────────────────────────────────
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("role", sa.String(32), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("before_data", postgresql.JSONB, nullable=True),
        sa.Column("after_data", postgresql.JSONB, nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"])
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])

    # ── IDEMPOTENCY KEYS ──────────────────────────────────────────────────────
    op.create_table(
        "idempotency_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("client_uuid", sa.String(64), nullable=False),
        sa.Column("endpoint", sa.String(255), nullable=False),
        sa.Column("response_status", sa.Integer, nullable=True),
        sa.Column("response_body", sa.Text, nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("client_uuid", name="uq_idempotency_client_uuid"),
    )
    op.create_index("ix_idempotency_keys_client_uuid", "idempotency_keys", ["client_uuid"])

    # ── PL/pgSQL IMMUTABILITY TRIGGERS ────────────────────────────────────────
    # 1. stock_ledger: prevent any UPDATE or DELETE
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_stock_ledger_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'stock_ledger rows are immutable. DELETE of id=% is forbidden. '
                    'Use a correcting ADJUSTMENT_IN/OUT entry instead.', OLD.id;
            ELSIF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION
                    'stock_ledger rows are immutable. UPDATE of id=% is forbidden. '
                    'Use a correcting ADJUSTMENT_IN/OUT entry instead.', OLD.id;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_stock_ledger_immutable
        BEFORE UPDATE OR DELETE ON stock_ledger
        FOR EACH ROW EXECUTE FUNCTION fn_stock_ledger_immutable();
    """)

    # 2. audit_logs: prevent any UPDATE or DELETE
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_audit_logs_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'audit_logs rows are immutable. DELETE of id=% is forbidden.', OLD.id;
            ELSIF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION
                    'audit_logs rows are immutable. UPDATE of id=% is forbidden.', OLD.id;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_audit_logs_immutable
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION fn_audit_logs_immutable();
    """)

    # 3. invoices: prevent DELETE (UPDATE allowed for status change via Credit Note)
    op.execute("""
        CREATE OR REPLACE FUNCTION fn_invoices_no_delete()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION
                'Invoices cannot be deleted. Invoice id=% status=%. '
                'Issue a Credit Note to reverse a posted invoice.', OLD.id, OLD.status;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_invoices_no_delete
        BEFORE DELETE ON invoices
        FOR EACH ROW EXECUTE FUNCTION fn_invoices_no_delete();
    """)


def downgrade() -> None:
    # Drop triggers and functions
    op.execute("DROP TRIGGER IF EXISTS trg_invoices_no_delete ON invoices")
    op.execute("DROP FUNCTION IF EXISTS fn_invoices_no_delete()")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS fn_audit_logs_immutable()")
    op.execute("DROP TRIGGER IF EXISTS trg_stock_ledger_immutable ON stock_ledger")
    op.execute("DROP FUNCTION IF EXISTS fn_stock_ledger_immutable()")

    # Drop tables in reverse FK dependency order
    for tbl in [
        "idempotency_keys", "audit_logs",
        "batch_dispatch_allocations", "dispatch_lines", "dispatches",
        "payments", "credit_notes", "invoice_lines", "invoices",
        "sales_order_lines", "sales_orders",
        "stock_adjustments", "fifo_layer_consumptions", "fifo_cost_layers", "stock_ledger",
        "purchase_lines", "purchases",
        "production_variances", "production_consumptions", "production_runs",
        "packaging_bom_lines", "bom_lines", "bom_versions",
        "product_variants", "boms",
        "items", "customers", "suppliers", "users",
    ]:
        op.drop_table(tbl)

    # Drop enums
    for enum_name in [
        "payment_mode_enum", "invoice_status_enum", "sales_order_status_enum",
        "ledger_txn_type_enum", "purchase_status_enum", "variance_type_enum",
        "production_run_status_enum", "customer_type_enum", "item_type_enum",
        "user_role_enum",
    ]:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
