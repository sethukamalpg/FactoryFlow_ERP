"""Sales, GST Invoicing, Credit Notes, Payments, Dispatch, and Batch Allocations."""
import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey,
    Integer, Numeric, String, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SalesOrderStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    SHORTAGE_WARNING = "SHORTAGE_WARNING"  # Exceeds live FG stock; exact deficit stored in shortage_qty
    INVOICED = "INVOICED"
    DISPATCHED = "DISPATCHED"
    CANCELLED = "CANCELLED"


class InvoiceStatus(str, enum.Enum):
    POSTED = "POSTED"          # Immutable after posting — no DELETE allowed
    CANCELLED_BY_CN = "CANCELLED_BY_CN"  # Only via Credit Note reversal


class PaymentMode(str, enum.Enum):
    CASH = "CASH"
    BANK_TRANSFER = "BANK_TRANSFER"
    CHEQUE = "CHEQUE"
    UPI = "UPI"
    CREDIT = "CREDIT"


class SalesOrder(Base):
    __tablename__ = "sales_orders"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[SalesOrderStatus] = mapped_column(
        Enum(SalesOrderStatus, name="sales_order_status_enum", create_type=True),
        nullable=False, default=SalesOrderStatus.DRAFT
    )
    # Exact packet deficit when SHORTAGE_WARNING is set
    shortage_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000"),
        server_default=text("0.0000"),
        comment="Packet deficit vs live stock when status=SHORTAGE_WARNING"
    )
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()"),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        CheckConstraint("shortage_qty >= 0", name="ck_so_shortage_qty_nonneg"),
    )

    customer: Mapped["Customer"] = relationship("Customer", back_populates="sales_orders")  # noqa: F821
    lines: Mapped[list["SalesOrderLine"]] = relationship("SalesOrderLine", back_populates="sales_order")
    invoices: Mapped[list["Invoice"]] = relationship("Invoice", back_populates="sales_order")


class SalesOrderLine(Base):
    __tablename__ = "sales_order_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    sales_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False,
                                                   comment="Quantity in item's base_unit (pkt)")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    __table_args__ = (
        CheckConstraint("qty_ordered > 0", name="ck_sol_qty_pos"),
        CheckConstraint("unit_price >= 0", name="ck_sol_price_nonneg"),
    )

    sales_order: Mapped["SalesOrder"] = relationship("SalesOrder", back_populates="lines")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821


class Invoice(Base):
    """
    GST Tax Invoice. POSTED invoices are immutable (no DELETE via trigger).
    Cancelled only via Credit Note → status becomes CANCELLED_BY_CN.
    GST logic: TN→TN splits into CGST+SGST; TN→other applies IGST.
    """
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sales_orders.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        Enum(InvoiceStatus, name="invoice_status_enum", create_type=True),
        nullable=False, default=InvoiceStatus.POSTED
    )
    # GST amounts (all NUMERIC(14,2))
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"),
                                                   comment="Intra-state only (TN→TN)")
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"),
                                                   comment="Intra-state only (TN→TN)")
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"),
                                                   comment="Inter-state only (TN→KA etc.)")
    grand_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()"),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        CheckConstraint("taxable_amount >= 0", name="ck_inv_taxable_nonneg"),
        CheckConstraint("cgst_amount >= 0", name="ck_inv_cgst_nonneg"),
        CheckConstraint("sgst_amount >= 0", name="ck_inv_sgst_nonneg"),
        CheckConstraint("igst_amount >= 0", name="ck_inv_igst_nonneg"),
        CheckConstraint("grand_total >= 0", name="ck_inv_grand_total_nonneg"),
        CheckConstraint("NOT ((cgst_amount > 0 OR sgst_amount > 0) AND igst_amount > 0)", name="ck_inv_gst_mutually_exclusive"),
    )

    customer: Mapped["Customer"] = relationship("Customer", back_populates="invoices")  # noqa: F821
    sales_order: Mapped["SalesOrder | None"] = relationship("SalesOrder", back_populates="invoices")
    lines: Mapped[list["InvoiceLine"]] = relationship("InvoiceLine", back_populates="invoice")
    credit_notes: Mapped[list["CreditNote"]] = relationship("CreditNote", back_populates="invoice")
    payments: Mapped[list["Payment"]] = relationship("Payment", back_populates="invoice")
    dispatches: Mapped[list["Dispatch"]] = relationship("Dispatch", back_populates="invoice")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # For FEFO food-safety traceability on printed PDF
    batch_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_il_qty_pos"),
        CheckConstraint("unit_price >= 0", name="ck_il_price_nonneg"),
        CheckConstraint("gst_rate >= 0", name="ck_il_gst_rate_nonneg"),
        CheckConstraint("NOT ((cgst_amount > 0 OR sgst_amount > 0) AND igst_amount > 0)", name="ck_il_gst_mutually_exclusive"),
    )

    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="lines")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821


class CreditNote(Base):
    """Reverses a posted invoice. Optional restock returns stock to ledger + FIFO layer."""
    __tablename__ = "credit_notes"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    credit_note_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    credit_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    return_condition: Mapped[str | None] = mapped_column(
        String(255), nullable=True,
        comment="Verified return inspection condition required before restocking saleable returns"
    )
    # True → inserts CREDIT_NOTE_RETURN in stock_ledger + new fifo_cost_layers row
    restock_items: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                 server_default=text("false"))
    total_credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("total_credit_amount >= 0", name="ck_cn_total_nonneg"),
    )

    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="credit_notes")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    mode: Mapped[PaymentMode] = mapped_column(
        Enum(PaymentMode, name="payment_mode_enum", create_type=True),
        nullable=False, default=PaymentMode.CASH
    )
    reference_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_pay_amount_pos"),
    )

    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="payments")


class Dispatch(Base):
    __tablename__ = "dispatches"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    dispatch_date: Mapped[date] = mapped_column(Date, nullable=False)
    vehicle_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    driver_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="dispatches")
    lines: Mapped[list["DispatchLine"]] = relationship("DispatchLine", back_populates="dispatch")


class DispatchLine(Base):
    __tablename__ = "dispatch_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    dispatch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dispatches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoice_lines.id", ondelete="RESTRICT"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    qty_dispatched_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)

    __table_args__ = (
        CheckConstraint("qty_dispatched_base > 0", name="ck_dl_qty_pos"),
    )

    dispatch: Mapped["Dispatch"] = relationship("Dispatch", back_populates="lines")
    invoice_line: Mapped["InvoiceLine"] = relationship("InvoiceLine")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821
    batch_allocations: Mapped[list["BatchDispatchAllocation"]] = relationship(
        "BatchDispatchAllocation", back_populates="dispatch_line"
    )


class BatchDispatchAllocation(Base):
    """
    Multi-batch FEFO split per dispatch line.
    E.g. 50 pkts Opening batch + 100 pkts Run 1 for Retailer A's 150-pkt dispatch.
    batch_code is printed on GST Invoice PDF for food-safety recall traceability.
    """
    __tablename__ = "batch_dispatch_allocations"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    dispatch_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dispatch_lines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    fifo_cost_layer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("fifo_cost_layers.id", ondelete="RESTRICT"), nullable=False
    )
    batch_code: Mapped[str | None] = mapped_column(String(64), nullable=True,
                                                     comment="Printed on GST Invoice PDF")
    qty_allocated_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Packets allocated from this specific batch"
    )
    unit_cost_base: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("qty_allocated_base > 0", name="ck_bda_qty_pos"),
    )

    dispatch_line: Mapped["DispatchLine"] = relationship("DispatchLine", back_populates="batch_allocations")
    fifo_cost_layer: Mapped["FifoCostLayer"] = relationship("FifoCostLayer")  # noqa: F821
