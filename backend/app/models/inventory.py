"""Inventory models: append-only stock ledger, FIFO/FEFO cost layers, adjustments."""
import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint, Date, DateTime, Enum, ForeignKey, Index,
    Numeric, String, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class LedgerTxnType(str, enum.Enum):
    PURCHASE_RECEIPT = "PURCHASE_RECEIPT"
    PRODUCTION_CONSUMPTION = "PRODUCTION_CONSUMPTION"
    PRODUCTION_OUTPUT = "PRODUCTION_OUTPUT"
    SALE_DISPATCH = "SALE_DISPATCH"
    CREDIT_NOTE_RETURN = "CREDIT_NOTE_RETURN"
    ADJUSTMENT_IN = "ADJUSTMENT_IN"
    ADJUSTMENT_OUT = "ADJUSTMENT_OUT"
    OPENING_BALANCE = "OPENING_BALANCE"


class StockLedger(Base):
    """
    Append-only ledger. NEVER updated or deleted after insert.
    PostgreSQL BEFORE UPDATE OR DELETE trigger enforces immutability.
    All balances derived by SUM(qty_delta_base) per item.
    """
    __tablename__ = "stock_ledger"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Signed quantity in base_unit (+ve = in, -ve = out)
    qty_delta_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Signed change in base_unit stock (+in / -out). Never zero."
    )
    unit_cost_base: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0.000000"),
        comment="FIFO unit cost at time of transaction (NUMERIC(18,6))"
    )
    txn_type: Mapped[LedgerTxnType] = mapped_column(
        Enum(LedgerTxnType, name="ledger_txn_type_enum", create_type=True), nullable=False
    )
    # For FEFO dispatch: batch_code printed on GST Invoice PDF
    batch_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Reference to source document (purchase_id, production_run_id, invoice_id, etc.)
    ref_type: Mapped[str | None] = mapped_column(String(64), nullable=True,
                                                   comment="Source entity type, e.g. PURCHASE, PRODUCTION_RUN, INVOICE")
    ref_id: Mapped[uuid.UUID | None] = mapped_column(
        # Generic FK stored as UUID text — not constrained to a single table
        nullable=True, comment="UUID of the source document"
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        # Deterministic FIFO ordering index
        Index("ix_stock_ledger_fifo", "item_id", "created_at", "id"),
        CheckConstraint("qty_delta_base != 0", name="ck_sl_qty_delta_nonzero"),
    )

    item: Mapped["Item"] = relationship("Item", back_populates="stock_ledger_entries")  # noqa: F821


class FifoCostLayer(Base):
    """
    One row per FIFO/FEFO cost layer (purchase receipt or production output).
    remaining_qty_base decrements as inventory is consumed.
    """
    __tablename__ = "fifo_cost_layers"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    initial_qty_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Quantity at time of receipt/production (immutable after creation)"
    )
    remaining_qty_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Remaining available quantity; never goes below 0"
    )
    unit_cost_base: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False,
        comment="FIFO cost per base_unit (NUMERIC(18,6))"
    )
    batch_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Source reference
    ref_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ref_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        # FEFO ordering: earliest expiry first, then oldest layer first
        Index("ix_fifo_layers_fefo", "item_id", "expiry_date", "created_at", "id"),
        # FIFO ordering (no expiry)
        Index("ix_fifo_layers_fifo", "item_id", "created_at", "id"),
        CheckConstraint("initial_qty_base > 0", name="ck_fcl_initial_qty_pos"),
        CheckConstraint("remaining_qty_base >= 0", name="ck_fcl_remaining_qty_nonneg"),
        CheckConstraint("remaining_qty_base <= initial_qty_base", name="ck_fcl_remaining_lte_initial"),
        CheckConstraint("unit_cost_base > 0", name="ck_fcl_unit_cost_pos"),
    )

    item: Mapped["Item"] = relationship("Item", back_populates="fifo_cost_layers")  # noqa: F821
    consumptions: Mapped[list["FifoLayerConsumption"]] = relationship(
        "FifoLayerConsumption", back_populates="fifo_cost_layer"
    )


class FifoLayerConsumption(Base):
    """
    Multi-batch FEFO allocation per dispatch/invoice line.
    E.g. 50 pkts Opening batch + 100 pkts Run 1 for a 150-pkt dispatch.
    """
    __tablename__ = "fifo_layer_consumptions"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    fifo_cost_layer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("fifo_cost_layers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Reference to the consuming document line
    ref_type: Mapped[str] = mapped_column(String(64), nullable=False,
                                           comment="e.g. DISPATCH_LINE, PRODUCTION_CONSUMPTION")
    ref_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    qty_consumed_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Quantity taken from this FIFO layer"
    )
    unit_cost_base: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("qty_consumed_base > 0", name="ck_flc_qty_pos"),
    )

    fifo_cost_layer: Mapped["FifoCostLayer"] = relationship("FifoCostLayer", back_populates="consumptions")


class StockAdjustment(Base):
    """Manual stock adjustment (e.g. cycle count, spoilage write-off)."""
    __tablename__ = "stock_adjustments"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Signed delta in base_unit
    qty_delta_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Positive=in, negative=out in base_unit"
    )
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("qty_delta_base != 0", name="ck_sa_qty_delta_nonzero"),
    )
