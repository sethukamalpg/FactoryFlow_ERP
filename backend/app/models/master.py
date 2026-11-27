"""Master data models: suppliers, customers, items, product_variants."""
import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Integer,
    Numeric, String, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ItemType(str, enum.Enum):
    RAW_MATERIAL = "RAW_MATERIAL"
    FINISHED_GOOD = "FINISHED_GOOD"
    PACKAGING = "PACKAGING"
    CONSUMABLE = "CONSUMABLE"


class CustomerType(str, enum.Enum):
    RETAILER = "RETAILER"
    DISTRIBUTOR = "DISTRIBUTOR"
    WHOLESALER = "WHOLESALER"
    DIRECT = "DIRECT"


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False, default="TN")
    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()"),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    purchases: Mapped[list["Purchase"]] = relationship("Purchase", back_populates="supplier")  # noqa: F821


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_type: Mapped[CustomerType] = mapped_column(
        Enum(CustomerType, name="customer_type_enum", create_type=True), nullable=False,
        default=CustomerType.RETAILER
    )
    state_code: Mapped[str] = mapped_column(String(2), nullable=False, default="TN",
                                            comment="TN=intra-state CGST+SGST; KA etc.=inter-state IGST")
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    credit_limit: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00")
    )
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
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
        CheckConstraint("credit_limit >= 0", name="ck_customers_credit_limit_nonneg"),
    )

    sales_orders: Mapped[list["SalesOrder"]] = relationship("SalesOrder", back_populates="customer")  # noqa: F821
    invoices: Mapped[list["Invoice"]] = relationship("Invoice", back_populates="customer")  # noqa: F821


class Item(Base):
    __tablename__ = "items"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    sku: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    item_type: Mapped[ItemType] = mapped_column(
        Enum(ItemType, name="item_type_enum", create_type=True), nullable=False
    )
    # Base unit stored in stock_ledger (g, ml, pcs, pkt)
    base_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    # Display unit for UI (kg, L, carton, pkt)
    display_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    # How many base_units per display_unit (e.g. 1000 for kg->g; 1.0000 for cartons)
    conversion_factor: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("1.0000"),
        server_default=text("1.0000")
    )
    gst_rate: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), nullable=False, default=Decimal("5.0000"),
        comment="Total GST % (e.g. 5.0000 = 2.5 CGST + 2.5 SGST for intra-state)"
    )
    reorder_level: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000"),
        server_default=text("0.0000"),
        comment="Low-stock alert threshold in base_unit (0 = disabled)"
    )
    hsn_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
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
        CheckConstraint("conversion_factor > 0", name="ck_items_conversion_factor_pos"),
        CheckConstraint("gst_rate >= 0", name="ck_items_gst_rate_nonneg"),
        CheckConstraint("reorder_level >= 0", name="ck_items_reorder_level_nonneg"),
    )

    # NO current_stock column — ledger-only stock balance
    stock_ledger_entries: Mapped[list["StockLedger"]] = relationship("StockLedger", back_populates="item")  # noqa: F821
    fifo_cost_layers: Mapped[list["FifoCostLayer"]] = relationship("FifoCostLayer", back_populates="item")  # noqa: F821
    product_variants: Mapped[list["ProductVariant"]] = relationship("ProductVariant", back_populates="item")  # noqa: F821


class ProductVariant(Base):
    """Links a finished-good SKU to its BOM version and packaging config."""
    __tablename__ = "product_variants"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    bom_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("boms.id", ondelete="RESTRICT"), nullable=True
    )
    # Weight-based BOM scaling key (200.0000 or 500.0000 for Murukku variants)
    pack_weight_g: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Net weight per retail packet in grams (e.g. 200.0000, 500.0000)"
    )
    packets_per_carton: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("20.0000"),
        server_default=text("20.0000"),
        comment="Carton capacity used for carton variance check; floor(good_output / packets_per_carton)"
    )
    selling_price: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    shelf_life_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90,
                                                  server_default=text("90"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("pack_weight_g > 0", name="ck_pv_pack_weight_pos"),
        CheckConstraint("packets_per_carton > 0", name="ck_pv_ppc_pos"),
        CheckConstraint("selling_price >= 0", name="ck_pv_selling_price_nonneg"),
        UniqueConstraint("item_id", name="uq_product_variants_item_id"),
        CheckConstraint("shelf_life_days > 0", name="ck_pv_shelf_life_pos"),
    )

    item: Mapped["Item"] = relationship("Item", back_populates="product_variants")
    bom: Mapped["Bom | None"] = relationship("Bom", back_populates="product_variants")  # noqa: F821
