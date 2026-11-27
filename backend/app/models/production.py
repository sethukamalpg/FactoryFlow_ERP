"""Production models: BOMs (versioned, weight-scaled), production runs, variances."""
import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey,
    Integer, Numeric, String, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ProductionRunStatus(str, enum.Enum):
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class VarianceType(str, enum.Enum):
    INPUT_INGREDIENT = "INPUT_INGREDIENT"
    OUTPUT_YIELD = "OUTPUT_YIELD"
    PACKAGING_POUCH = "PACKAGING_POUCH"
    PACKAGING_CARTON = "PACKAGING_CARTON"


class Bom(Base):
    __tablename__ = "boms"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    versions: Mapped[list["BomVersion"]] = relationship("BomVersion", back_populates="bom")
    product_variants: Mapped[list["ProductVariant"]] = relationship("ProductVariant", back_populates="bom")  # noqa: F821


class BomVersion(Base):
    __tablename__ = "bom_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    bom_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("boms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Dough yield weight for this recipe iteration (e.g. 40000.0000 g = 40 kg batch)
    base_yield_weight_g: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Total dough output weight in grams for this recipe (e.g. 40000.0000)"
    )
    variance_threshold_pct: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), nullable=False, default=Decimal("3.0000"),
        server_default=text("3.0000"),
        comment="Auto-flag if ingredient or yield variance exceeds this % (default 3.00%)"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("base_yield_weight_g > 0", name="ck_bv_yield_weight_pos"),
        CheckConstraint("variance_threshold_pct >= 0", name="ck_bv_var_pct_nonneg"),
        UniqueConstraint("bom_id", "version_number", name="uq_bom_versions_bom_ver"),
    )

    bom: Mapped["Bom"] = relationship("Bom", back_populates="versions")
    bom_lines: Mapped[list["BomLine"]] = relationship("BomLine", back_populates="bom_version")
    packaging_bom_lines: Mapped[list["PackagingBomLine"]] = relationship(
        "PackagingBomLine", back_populates="bom_version"
    )
    production_runs: Mapped[list["ProductionRun"]] = relationship(
        "ProductionRun", back_populates="bom_version"
    )


class BomLine(Base):
    """Raw dough ingredients per base_yield_weight_g."""
    __tablename__ = "bom_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    bom_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    # Quantity of this ingredient per base_yield_weight_g (in item's base_unit)
    qty_per_batch: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Qty of this raw material in base_unit per one full base_yield_weight_g batch"
    )
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        CheckConstraint("qty_per_batch > 0", name="ck_bom_lines_qty_pos"),
        UniqueConstraint("bom_version_id", "item_id", name="uq_bom_lines_ver_item"),
    )

    bom_version: Mapped["BomVersion"] = relationship("BomVersion", back_populates="bom_lines")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821


class PackagingBomLine(Base):
    """Variant-specific pouch and master carton packaging rules."""
    __tablename__ = "packaging_bom_lines"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    bom_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Optional: link to specific variant (NULL = applies to all variants)
    product_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False,
        comment="Packaging item (pouch, label, master carton)"
    )
    qty_per_packet: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False,
        comment="Number of this packaging item consumed per finished retail packet (usually 1)"
    )

    __table_args__ = (
        CheckConstraint("qty_per_packet > 0", name="ck_pkg_bom_lines_qty_pos"),
    )

    bom_version: Mapped["BomVersion"] = relationship("BomVersion", back_populates="packaging_bom_lines")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821
    product_variant: Mapped["ProductVariant | None"] = relationship("ProductVariant")  # noqa: F821


class ProductionRun(Base):
    __tablename__ = "production_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    bom_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bom_versions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[ProductionRunStatus] = mapped_column(
        Enum(ProductionRunStatus, name="production_run_status_enum", create_type=True),
        nullable=False, default=ProductionRunStatus.PLANNED
    )

    # Planning
    planned_packets: Mapped[int] = mapped_column(Integer, nullable=False)
    # M = (planned_packets * pack_weight_g) / base_yield_weight_g
    scaling_factor: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True,
        comment="Weight-based scaling multiplier M for BOM ingredient scaling"
    )

    # Actuals (filled at COMPLETED)
    good_output_packets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    damaged_pouches: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0,
                                                         server_default=text("0"))
    cartons_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scrap_qty_base: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000"), server_default=text("0.0000"),
        comment="Wastage / process scrap recorded in grams or units"
    )

    # Costing (Step 8: can be updated after completion)
    labour_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )
    overhead_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )
    total_batch_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )
    # 6-decimal FIFO unit cost: total_batch_cost / good_output_packets (base unit = pkt)
    unit_cost_base: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0.000000"), server_default=text("0.000000")
    )
    # Rounded to 2dp for display
    cost_per_packet: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )

    # FEFO tracking
    batch_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    run_date: Mapped[date] = mapped_column(Date, nullable=False)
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
        CheckConstraint("planned_packets > 0", name="ck_pr_planned_packets_pos"),
        CheckConstraint("labour_cost >= 0", name="ck_pr_labour_cost_nonneg"),
        CheckConstraint("overhead_cost >= 0", name="ck_pr_overhead_cost_nonneg"),
        CheckConstraint("total_batch_cost >= 0", name="ck_pr_total_batch_cost_nonneg"),
        CheckConstraint("good_output_packets IS NULL OR good_output_packets >= 0", name="ck_pr_good_output_nonneg"),
        CheckConstraint("damaged_pouches IS NULL OR damaged_pouches >= 0", name="ck_pr_damaged_pouches_nonneg"),
        CheckConstraint("cartons_used IS NULL OR cartons_used >= 0", name="ck_pr_cartons_used_nonneg"),
        CheckConstraint("scrap_qty_base >= 0", name="ck_pr_scrap_qty_nonneg"),
        CheckConstraint("scaling_factor IS NULL OR scaling_factor > 0", name="ck_pr_scaling_factor_pos"),
    )

    bom_version: Mapped["BomVersion"] = relationship("BomVersion", back_populates="production_runs")
    product_variant: Mapped["ProductVariant"] = relationship("ProductVariant")  # noqa: F821
    consumptions: Mapped[list["ProductionConsumption"]] = relationship(
        "ProductionConsumption", back_populates="production_run"
    )
    variances: Mapped[list["ProductionVariance"]] = relationship(
        "ProductionVariance", back_populates="production_run"
    )


class ProductionConsumption(Base):
    """Actual raw material consumed per production run."""
    __tablename__ = "production_consumptions"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    production_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("production_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    planned_qty_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    actual_qty_base: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit_cost_base: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False,
                                                     default=Decimal("0.000000"))

    __table_args__ = (
        CheckConstraint("planned_qty_base > 0", name="ck_pc_planned_qty_pos"),
        CheckConstraint("actual_qty_base >= 0", name="ck_pc_actual_qty_nonneg"),
    )

    production_run: Mapped["ProductionRun"] = relationship("ProductionRun", back_populates="consumptions")
    item: Mapped["Item"] = relationship("Item")  # noqa: F821


class ProductionVariance(Base):
    """Auto-flagged variance records per production run line."""
    __tablename__ = "production_variances"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    production_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("production_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=True,
        comment="NULL for yield/carton variances not tied to a specific item"
    )
    variance_type: Mapped[VarianceType] = mapped_column(
        Enum(VarianceType, name="variance_type_enum", create_type=True), nullable=False
    )
    planned_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    actual_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    # variance_pct = ((actual - planned) / planned) * 100  — stored NUMERIC(9,4)
    variance_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    # True when abs(variance_pct) > bom_version.variance_threshold_pct
    is_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                              server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc), server_default=text("now()")
    )

    production_run: Mapped["ProductionRun"] = relationship("ProductionRun", back_populates="variances")
    item: Mapped["Item | None"] = relationship("Item")  # noqa: F821
