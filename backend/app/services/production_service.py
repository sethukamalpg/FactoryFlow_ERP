"""
Phase 8: Production Costing, Weight-Based BOM Scaling & Variance Engine.

Supports:
1. Weight-Based Scaling: M = (planned_packets * pack_weight_g) / base_yield_weight_g.
   Allows 200g and 500g variants to share the same dough recipe cleanly.
2. Both 1-step atomic completion (`create_production_run`) AND 2-step floor execution
   (`start_production_run` -> `complete_production_run`), plus post-run overhead patching
   (`update_production_run_costs`).
3. Atomic Deadlock-Free Locking (`lock_items_for_mutation` ascending IDs).
4. Strict FIFO/FEFO depletion (`PROD_ISSUE` + `PROD_WASTAGE`) and FG receipt (`PROD_OUTPUT`).
5. Variance Tracking & Configurable Tolerance Flagging (default 3%):
   - INPUT_INGREDIENT, OUTPUT_YIELD, PACKAGING_POUCH, PACKAGING_CARTON.
"""
from __future__ import annotations

import math
import uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.inventory import FifoCostLayer, FifoLayerConsumption
from app.models.master import Item, ItemType, ProductVariant
from app.models.production import (
    Bom,
    BomLine,
    BomVersion,
    PackagingBomLine,
    ProductionConsumption,
    ProductionRun,
    ProductionRunStatus,
    ProductionVariance,
    VarianceType,
)
from app.models.users import User
from app.schemas.production import (
    ActualRawMaterialInput,
    FifoCostBreakdown,
    ProductionConsumptionDetail,
    ProductionRunComplete,
    ProductionRunCostUpdate,
    ProductionRunCreate,
    ProductionRunListResponse,
    ProductionRunResponse,
    ProductionRunStart,
    ProductionVarianceDetail,
    DemandPlanVariantItem,
    ProductionDemandPlanResponse,
)
from app.models.sales import SalesOrder, SalesOrderLine, SalesOrderStatus
from app.services.audit_service import model_to_audit_dict, record_audit_event
from app.services.inventory_service import (
    consume_stock_fifo,
    get_live_stock,
    lock_items_for_mutation,
    record_inward_movement,
)


# ---------------------------------------------------------------------------
# Internal Helpers (Shared across 1-step and 2-step workflows)
# ---------------------------------------------------------------------------
def _load_variant_and_active_bom(db: Session, product_variant_id: uuid.UUID) -> tuple[ProductVariant, BomVersion]:
    variant = db.scalars(
        select(ProductVariant)
        .options(joinedload(ProductVariant.item))
        .where(ProductVariant.id == product_variant_id)
    ).first()
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product variant '{product_variant_id}' not found.",
        )
    if not variant.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot record production for an inactive product variant.",
        )
    if not variant.bom_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product variant does not have a linked BOM.",
        )

    bom_version = db.scalars(
        select(BomVersion)
        .options(joinedload(BomVersion.bom_lines).joinedload(BomLine.item))
        .where(BomVersion.bom_id == variant.bom_id, BomVersion.is_active == True)  # noqa: E712
    ).first()
    if bom_version is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Linked BOM has no active version.",
        )
    if not bom_version.bom_lines:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active BOM version has no ingredient lines configured.",
        )
    return variant, bom_version


def _resolve_packaging_items(
    db: Session,
    *,
    bom_version_id: uuid.UUID,
    variant: ProductVariant,
    pouch_item_id: uuid.UUID | None,
    carton_item_id: uuid.UUID | None,
    cartons_used: int,
) -> tuple[Item, Item | None]:
    """Resolve pouch and carton packaging items, preferring variant-specific BOM rules."""
    variant_pkg_lines = db.scalars(
        select(PackagingBomLine)
        .options(joinedload(PackagingBomLine.item))
        .where(
            PackagingBomLine.bom_version_id == bom_version_id,
            PackagingBomLine.product_variant_id == variant.id,
        )
    ).all()

    shared_pkg_lines = db.scalars(
        select(PackagingBomLine)
        .options(joinedload(PackagingBomLine.item))
        .where(
            PackagingBomLine.bom_version_id == bom_version_id,
            PackagingBomLine.product_variant_id.is_(None),
        )
    ).all()

    ordered_pkg_lines = list(variant_pkg_lines) + list(shared_pkg_lines)

    # Resolve Pouch Item
    pouch_item: Item | None = None
    if pouch_item_id:
        pouch_item = db.get(Item, pouch_item_id)
        if pouch_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Specified pouch item '{pouch_item_id}' not found.",
            )
    else:
        weight_tag = str(int(variant.pack_weight_g))
        # Prefer variant-specific pouch line matching name/SKU or pack weight
        for pl in ordered_pkg_lines:
            lname = (pl.item.name + " " + pl.item.sku).lower()
            if "pouch" in lname and weight_tag in lname:
                pouch_item = pl.item
                break
        if pouch_item is None:
            for pl in ordered_pkg_lines:
                if "pouch" in pl.item.name.lower() or "pouch" in pl.item.sku.lower():
                    pouch_item = pl.item
                    break
        if pouch_item is None:
            for pl in ordered_pkg_lines:
                if pl.qty_per_packet == Decimal("1.0000"):
                    pouch_item = pl.item
                    break
        if pouch_item is None:
            # Try weight-matching packaging item before generic fallback
            pouch_item = db.scalars(
                select(Item).where(
                    Item.item_type == ItemType.PACKAGING,
                    Item.name.ilike(f"%{weight_tag}%"),
                    Item.name.ilike("%pouch%"),
                )
            ).first()
        if pouch_item is None:
            pouch_item = db.scalars(
                select(Item).where(
                    Item.item_type == ItemType.PACKAGING,
                    Item.name.ilike("%pouch%"),
                )
            ).first()

    if pouch_item is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No packaging pouch item found. Configure packaging BOM or pass pouch_item_id.",
        )

    # Resolve Carton Item
    carton_item: Item | None = None
    if carton_item_id:
        carton_item = db.get(Item, carton_item_id)
        if carton_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Specified carton item '{carton_item_id}' not found.",
            )
    else:
        for pl in ordered_pkg_lines:
            lname = (pl.item.name + " " + pl.item.sku).lower()
            if "carton" in lname or "box" in lname:
                carton_item = pl.item
                break
        if carton_item is None:
            carton_item = db.scalars(
                select(Item).where(
                    Item.item_type == ItemType.PACKAGING,
                    (Item.name.ilike("%carton%") | Item.sku.ilike("%carton%")),
                )
            ).first()

    if carton_item is None and cartons_used > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No packaging carton item found. Pass carton_item_id or create a carton item.",
        )

    return pouch_item, carton_item


def _issue_raw_materials_fifo(
    db: Session,
    *,
    production_run: ProductionRun,
    bom_version: BomVersion,
    scaling_factor: Decimal,
    actual_raw_materials: list[ActualRawMaterialInput],
    current_user: User,
) -> Decimal:
    """Validate, deplete FIFO stock, and log consumptions + input variances for a run."""
    actual_rm_map: dict[uuid.UUID, ActualRawMaterialInput] = {
        arm.item_id: arm for arm in actual_raw_materials
    }

    for bl in bom_version.bom_lines:
        if bl.item_id not in actual_rm_map:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing actual consumption for BOM ingredient '{bl.item.name}' ({bl.item_id}).",
            )

    raw_materials_fifo_cost = Decimal("0.00")

    for bl in bom_version.bom_lines:
        rm_item = bl.item
        arm = actual_rm_map[bl.item_id]

        planned_base = (bl.qty_per_batch * scaling_factor).quantize(Decimal("0.0001"))

        if arm.actual_qty_base is not None:
            actual_base = arm.actual_qty_base.quantize(Decimal("0.0001"))
        elif arm.actual_qty_display is not None:
            conv = rm_item.conversion_factor if rm_item.conversion_factor > Decimal("0.0000") else Decimal("1.0000")
            actual_base = (arm.actual_qty_display * conv).quantize(Decimal("0.0001"))
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No actual quantity supplied for ingredient '{rm_item.name}'.",
            )

        rm_cons = consume_stock_fifo(
            db,
            item_id=bl.item_id,
            txn_type="PROD_ISSUE",
            qty_base=actual_base,
            ref_type="PRODUCTION_RUN",
            ref_id=production_run.id,
            created_by=current_user.id,
        )
        raw_materials_fifo_cost += rm_cons.total_cost

        db.add(
            ProductionConsumption(
                production_run_id=production_run.id,
                item_id=bl.item_id,
                planned_qty_base=planned_base,
                actual_qty_base=actual_base,
                unit_cost_base=rm_cons.weighted_unit_cost,
            )
        )

        if planned_base > Decimal("0.0000"):
            diff = actual_base - planned_base
            var_pct = ((diff / planned_base) * Decimal("100")).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
        else:
            var_pct = Decimal("0.0000")

        db.add(
            ProductionVariance(
                production_run_id=production_run.id,
                item_id=bl.item_id,
                variance_type=VarianceType.INPUT_INGREDIENT,
                planned_qty=planned_base,
                actual_qty=actual_base,
                variance_pct=var_pct,
                is_flagged=abs(var_pct) > bom_version.variance_threshold_pct,
            )
        )

    return raw_materials_fifo_cost


def _finalize_output_and_packaging(
    db: Session,
    *,
    production_run: ProductionRun,
    variant: ProductVariant,
    bom_version: BomVersion,
    pouch_item: Item,
    carton_item: Item | None,
    good_output_packets: int,
    damaged_pouches: int,
    cartons_used: int,
    scrap_qty_base: Decimal,
    raw_materials_fifo_cost: Decimal,
    labour_cost: Decimal,
    overhead_cost: Decimal,
    current_user: User,
) -> None:
    """Deplete packaging, record output/packaging variances, compute cost, and credit FG ledger."""
    pouches_fifo_cost = Decimal("0.00")
    total_pouches_used = good_output_packets + damaged_pouches

    if good_output_packets > 0:
        good_pouch_res = consume_stock_fifo(
            db,
            item_id=pouch_item.id,
            txn_type="PROD_ISSUE",
            qty_base=Decimal(good_output_packets),
            ref_type="PRODUCTION_RUN",
            ref_id=production_run.id,
            created_by=current_user.id,
        )
        pouches_fifo_cost += good_pouch_res.total_cost

    if damaged_pouches > 0:
        dmg_pouch_res = consume_stock_fifo(
            db,
            item_id=pouch_item.id,
            txn_type="PROD_WASTAGE",
            qty_base=Decimal(damaged_pouches),
            ref_type="PRODUCTION_RUN",
            ref_id=production_run.id,
            created_by=current_user.id,
        )
        pouches_fifo_cost += dmg_pouch_res.total_cost

    if good_output_packets > 0:
        p_planned = Decimal(good_output_packets)
        p_actual = Decimal(total_pouches_used)
        pouch_var_pct = (((p_actual - p_planned) / p_planned) * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        db.add(
            ProductionVariance(
                production_run_id=production_run.id,
                item_id=pouch_item.id,
                variance_type=VarianceType.PACKAGING_POUCH,
                planned_qty=p_planned,
                actual_qty=p_actual,
                variance_pct=pouch_var_pct,
                is_flagged=abs(pouch_var_pct) > bom_version.variance_threshold_pct,
            )
        )

    cartons_fifo_cost = Decimal("0.00")
    if cartons_used > 0 and carton_item:
        carton_res = consume_stock_fifo(
            db,
            item_id=carton_item.id,
            txn_type="PROD_ISSUE",
            qty_base=Decimal(cartons_used),
            ref_type="PRODUCTION_RUN",
            ref_id=production_run.id,
            created_by=current_user.id,
        )
        cartons_fifo_cost += carton_res.total_cost

    ppc = variant.packets_per_carton if variant.packets_per_carton > Decimal("0.0000") else Decimal("20.0000")
    planned_cartons = math.floor(Decimal(good_output_packets) / ppc)
    planned_cartons_dec = Decimal(planned_cartons)
    actual_cartons_dec = Decimal(cartons_used)

    if planned_cartons > 0:
        c_diff = actual_cartons_dec - planned_cartons_dec
        carton_var_pct = ((c_diff / planned_cartons_dec) * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        carton_flagged = abs(carton_var_pct) > bom_version.variance_threshold_pct
    else:
        carton_var_pct = Decimal("0.0000") if cartons_used == 0 else Decimal("100.0000")
        carton_flagged = cartons_used > 0

    db.add(
        ProductionVariance(
            production_run_id=production_run.id,
            item_id=carton_item.id if carton_item else None,
            variance_type=VarianceType.PACKAGING_CARTON,
            planned_qty=planned_cartons_dec,
            actual_qty=actual_cartons_dec,
            variance_pct=carton_var_pct,
            is_flagged=carton_flagged,
        )
    )

    planned_pkts_dec = Decimal(production_run.planned_packets)
    good_pkts_dec = Decimal(good_output_packets)
    yield_diff = good_pkts_dec - planned_pkts_dec
    yield_var_pct = ((yield_diff / planned_pkts_dec) * Decimal("100")).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    db.add(
        ProductionVariance(
            production_run_id=production_run.id,
            item_id=variant.item_id,
            variance_type=VarianceType.OUTPUT_YIELD,
            planned_qty=planned_pkts_dec,
            actual_qty=good_pkts_dec,
            variance_pct=yield_var_pct,
            is_flagged=abs(yield_var_pct) > bom_version.variance_threshold_pct,
        )
    )

    labour_c = labour_cost.quantize(Decimal("0.01"))
    overhead_c = overhead_cost.quantize(Decimal("0.01"))
    total_batch_cost = (
        raw_materials_fifo_cost + pouches_fifo_cost + cartons_fifo_cost + labour_c + overhead_c
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if good_output_packets > 0:
        unit_cost_base = (total_batch_cost / Decimal(good_output_packets)).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
        cost_per_packet = (total_batch_cost / Decimal(good_output_packets)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        unit_cost_base = Decimal("0.000000")
        cost_per_packet = Decimal("0.00")

    production_run.status = ProductionRunStatus.COMPLETED
    production_run.good_output_packets = good_output_packets
    production_run.damaged_pouches = damaged_pouches
    production_run.cartons_used = cartons_used
    production_run.scrap_qty_base = scrap_qty_base.quantize(Decimal("0.0001"))
    production_run.labour_cost = labour_c
    production_run.overhead_cost = overhead_c
    production_run.total_batch_cost = total_batch_cost
    production_run.unit_cost_base = unit_cost_base
    production_run.cost_per_packet = cost_per_packet

    if good_output_packets > 0:
        record_inward_movement(
            db,
            item_id=variant.item_id,
            txn_type="PROD_OUTPUT",
            qty_base=Decimal(good_output_packets),
            unit_cost_base=unit_cost_base,
            batch_code=production_run.batch_code,
            expiry_date=production_run.expiry_date,
            ref_type="PRODUCTION_RUN",
            ref_id=production_run.id,
            created_by=current_user.id,
        )

    db.flush()


# ---------------------------------------------------------------------------
# Helper: Hydrate ProductionRun ORM to ProductionRunResponse
# ---------------------------------------------------------------------------
def hydrate_production_run(db: Session, run: ProductionRun) -> ProductionRunResponse:
    """Hydrate a complete batch sheet for a production run."""
    variant: ProductVariant = db.get(ProductVariant, run.product_variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variant not found for run.")
    variant_item: Item = db.get(Item, variant.item_id)
    bom_version: BomVersion = db.get(BomVersion, run.bom_version_id)
    bom: Bom | None = db.get(Bom, bom_version.bom_id) if bom_version else None

    selling_price = variant.selling_price if variant else Decimal("0.00")
    if selling_price > Decimal("0.00") and run.cost_per_packet > Decimal("0.00"):
        margin_diff = selling_price - run.cost_per_packet
        gross_margin_pct = ((margin_diff / selling_price) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        gross_margin_pct = Decimal("0.00")

    consumptions_detail: list[ProductionConsumptionDetail] = []
    raw_materials_cost = Decimal("0.00")
    for c in run.consumptions:
        item: Item = db.get(Item, c.item_id)
        conv = item.conversion_factor if item.conversion_factor > Decimal("0.0000") else Decimal("1.0000")
        p_display = (c.planned_qty_base / conv).quantize(Decimal("0.0001"))
        a_display = (c.actual_qty_base / conv).quantize(Decimal("0.0001"))
        line_cost = (c.actual_qty_base * c.unit_cost_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        raw_materials_cost += line_cost

        consumptions_detail.append(
            ProductionConsumptionDetail(
                item_id=c.item_id,
                sku=item.sku if item else "",
                name=item.name if item else "",
                base_unit=item.base_unit if item else "",
                display_unit=item.display_unit if item else "",
                planned_qty_base=c.planned_qty_base,
                actual_qty_base=c.actual_qty_base,
                planned_qty_display=p_display,
                actual_qty_display=a_display,
                unit_cost_base=c.unit_cost_base,
                line_cost=line_cost,
            )
        )

    variances_detail: list[ProductionVarianceDetail] = []
    is_any_flagged = False
    for v in run.variances:
        v_item = db.get(Item, v.item_id) if v.item_id else None
        if v.is_flagged:
            is_any_flagged = True
        variances_detail.append(
            ProductionVarianceDetail(
                id=v.id,
                variance_type=v.variance_type.value if hasattr(v.variance_type, "value") else str(v.variance_type),
                item_id=v.item_id,
                item_name=v_item.name if v_item else None,
                planned_qty=v.planned_qty,
                actual_qty=v.actual_qty,
                variance_pct=v.variance_pct,
                is_flagged=v.is_flagged,
            )
        )

    packaging_records = (
        db.query(FifoLayerConsumption)
        .join(FifoCostLayer, FifoLayerConsumption.fifo_cost_layer_id == FifoCostLayer.id)
        .join(Item, FifoCostLayer.item_id == Item.id)
        .filter(FifoLayerConsumption.ref_id == run.id, Item.item_type == ItemType.PACKAGING)
        .all()
    )

    pouches_cost = Decimal("0.00")
    cartons_cost = Decimal("0.00")
    for pr in packaging_records:
        layer: FifoCostLayer | None = db.get(FifoCostLayer, pr.fifo_cost_layer_id)
        p_item: Item | None = db.get(Item, layer.item_id) if layer else None
        line_c = (pr.qty_consumed_base * pr.unit_cost_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if p_item and ("carton" in p_item.name.lower() or "carton" in p_item.sku.lower() or "box" in p_item.sku.lower()):
            cartons_cost += line_c
        else:
            pouches_cost += line_c

    calculated_pkg = pouches_cost + cartons_cost
    pkg_residual = run.total_batch_cost - raw_materials_cost - run.labour_cost - run.overhead_cost
    if calculated_pkg == Decimal("0.00") and pkg_residual > Decimal("0.00"):
        pouches_cost = pkg_residual

    cost_breakdown = FifoCostBreakdown(
        raw_materials_cost=raw_materials_cost.quantize(Decimal("0.01")),
        pouches_cost=pouches_cost.quantize(Decimal("0.01")),
        cartons_cost=cartons_cost.quantize(Decimal("0.01")),
        labour_cost=run.labour_cost,
        overhead_cost=run.overhead_cost,
        total_cost=run.total_batch_cost,
    )

    return ProductionRunResponse(
        id=run.id,
        product_variant_id=run.product_variant_id,
        variant_sku=variant_item.sku if variant_item else "",
        variant_name=variant_item.name if variant_item else "",
        bom_id=bom.id if bom else bom_version.bom_id,
        bom_name=bom.name if bom else "Dough BOM",
        bom_version_id=bom_version.id if bom_version else run.bom_version_id,
        bom_version_number=bom_version.version_number if bom_version else 1,
        status=run.status.value if hasattr(run.status, "value") else str(run.status),
        planned_packets=run.planned_packets,
        good_output_packets=run.good_output_packets,
        damaged_pouches=run.damaged_pouches or 0,
        cartons_used=run.cartons_used or 0,
        scrap_qty_base=run.scrap_qty_base or Decimal("0.0000"),
        scaling_factor=run.scaling_factor,
        batch_code=run.batch_code,
        manufacturing_date=run.run_date,
        run_date=run.run_date,
        expiry_date=run.expiry_date,
        labour_cost=run.labour_cost,
        overhead_cost=run.overhead_cost,
        total_batch_cost=run.total_batch_cost,
        unit_cost_base=run.unit_cost_base,
        cost_per_packet=run.cost_per_packet,
        selling_price=selling_price,
        gross_margin_pct=gross_margin_pct,
        is_flagged=is_any_flagged,
        notes=run.notes,
        created_by=run.created_by,
        created_at=run.created_at,
        consumptions=consumptions_detail,
        variances=variances_detail,
        cost_breakdown=cost_breakdown,
    )


# ---------------------------------------------------------------------------
# 1. CREATE PRODUCTION RUN (SINGLE-STEP ATOMIC RUN)
# ---------------------------------------------------------------------------
def create_production_run(
    db: Session,
    *,
    payload: ProductionRunCreate,
    current_user: User,
) -> ProductionRunResponse:
    """Record a complete production run atomically."""
    variant, bom_version = _load_variant_and_active_bom(db, payload.product_variant_id)
    pouch_item, carton_item = _resolve_packaging_items(
        db,
        bom_version_id=bom_version.id,
        variant=variant,
        pouch_item_id=payload.pouch_item_id,
        carton_item_id=payload.carton_item_id,
        cartons_used=payload.cartons_used,
    )

    total_dough_needed_g = Decimal(payload.planned_packets) * variant.pack_weight_g
    scaling_factor = (total_dough_needed_g / bom_version.base_yield_weight_g).quantize(Decimal("0.0001"))

    items_to_lock: set[uuid.UUID] = {variant.item_id, pouch_item.id}
    if carton_item:
        items_to_lock.add(carton_item.id)
    for arm in payload.actual_raw_materials:
        items_to_lock.add(arm.item_id)
    for bl in bom_version.bom_lines:
        items_to_lock.add(bl.item_id)
    lock_items_for_mutation(db, items_to_lock)

    run_date = payload.manufacturing_date or payload.run_date or date.today()
    shelf_life = payload.shelf_life_days if payload.shelf_life_days is not None else variant.shelf_life_days
    expiry_date = run_date + timedelta(days=shelf_life)
    sku_prefix = variant.item.sku.replace(" ", "-")[:10]
    batch_code = f"BAT-{sku_prefix}-{run_date.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    production_run = ProductionRun(
        bom_version_id=bom_version.id,
        product_variant_id=variant.id,
        created_by=current_user.id,
        status=ProductionRunStatus.IN_PROGRESS,
        planned_packets=payload.planned_packets,
        scaling_factor=scaling_factor,
        batch_code=batch_code,
        expiry_date=expiry_date,
        run_date=run_date,
        notes=payload.notes,
    )
    db.add(production_run)
    db.flush()

    raw_materials_fifo_cost = _issue_raw_materials_fifo(
        db,
        production_run=production_run,
        bom_version=bom_version,
        scaling_factor=scaling_factor,
        actual_raw_materials=payload.actual_raw_materials,
        current_user=current_user,
    )

    _finalize_output_and_packaging(
        db,
        production_run=production_run,
        variant=variant,
        bom_version=bom_version,
        pouch_item=pouch_item,
        carton_item=carton_item,
        good_output_packets=payload.good_output_packets,
        damaged_pouches=payload.damaged_pouches,
        cartons_used=payload.cartons_used,
        scrap_qty_base=payload.scrap_qty_base,
        raw_materials_fifo_cost=raw_materials_fifo_cost,
        labour_cost=payload.labour_cost,
        overhead_cost=payload.overhead_cost,
        current_user=current_user,
    )

    record_audit_event(
        db,
        action="CREATE",
        entity_type="production_runs",
        entity_id=str(production_run.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(production_run),
    )

    return hydrate_production_run(db, production_run)


# ---------------------------------------------------------------------------
# 1b. TWO-STEP PRODUCTION RUN: START (ISSUE RM) -> COMPLETE (OUTPUT & PKG)
# ---------------------------------------------------------------------------
def start_production_run(
    db: Session,
    *,
    payload: ProductionRunStart,
    current_user: User,
) -> ProductionRunResponse:
    """Start an IN_PROGRESS run: locks & issues raw materials via FIFO immediately."""
    variant, bom_version = _load_variant_and_active_bom(db, payload.product_variant_id)

    total_dough_needed_g = Decimal(payload.planned_packets) * variant.pack_weight_g
    scaling_factor = (total_dough_needed_g / bom_version.base_yield_weight_g).quantize(Decimal("0.0001"))

    items_to_lock: set[uuid.UUID] = {arm.item_id for arm in payload.actual_raw_materials}
    for bl in bom_version.bom_lines:
        items_to_lock.add(bl.item_id)
    lock_items_for_mutation(db, items_to_lock)

    run_date = payload.manufacturing_date or payload.run_date or date.today()
    shelf_life = payload.shelf_life_days if payload.shelf_life_days is not None else variant.shelf_life_days
    expiry_date = run_date + timedelta(days=shelf_life)
    sku_prefix = variant.item.sku.replace(" ", "-")[:10]
    batch_code = f"BAT-{sku_prefix}-{run_date.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    production_run = ProductionRun(
        bom_version_id=bom_version.id,
        product_variant_id=variant.id,
        created_by=current_user.id,
        status=ProductionRunStatus.IN_PROGRESS,
        planned_packets=payload.planned_packets,
        scaling_factor=scaling_factor,
        batch_code=batch_code,
        expiry_date=expiry_date,
        run_date=run_date,
        notes=payload.notes,
    )
    db.add(production_run)
    db.flush()

    raw_cost = _issue_raw_materials_fifo(
        db,
        production_run=production_run,
        bom_version=bom_version,
        scaling_factor=scaling_factor,
        actual_raw_materials=payload.actual_raw_materials,
        current_user=current_user,
    )
    production_run.total_batch_cost = raw_cost.quantize(Decimal("0.01"))
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="production_runs",
        entity_id=str(production_run.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(production_run),
    )

    return hydrate_production_run(db, production_run)


def complete_production_run(
    db: Session,
    *,
    run_id: uuid.UUID,
    payload: ProductionRunComplete,
    current_user: User,
) -> ProductionRunResponse:
    """Complete an IN_PROGRESS production run: record good output, packaging, wastage & FG receipt."""
    production_run = db.get(ProductionRun, run_id)
    if production_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Production run '{run_id}' not found.")
    if production_run.status != ProductionRunStatus.IN_PROGRESS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Production run is already '{production_run.status.value}' and cannot be completed again.",
        )

    before_dict = model_to_audit_dict(production_run)
    variant = db.scalars(
        select(ProductVariant).options(joinedload(ProductVariant.item)).where(ProductVariant.id == production_run.product_variant_id)
    ).first()
    bom_version = db.get(BomVersion, production_run.bom_version_id)

    pouch_item, carton_item = _resolve_packaging_items(
        db,
        bom_version_id=bom_version.id,
        variant=variant,
        pouch_item_id=payload.pouch_item_id,
        carton_item_id=payload.carton_item_id,
        cartons_used=payload.cartons_used,
    )

    items_to_lock: set[uuid.UUID] = {variant.item_id, pouch_item.id}
    if carton_item:
        items_to_lock.add(carton_item.id)
    lock_items_for_mutation(db, items_to_lock)

    rm_cost = sum(
        ((c.actual_qty_base * c.unit_cost_base).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for c in production_run.consumptions),
        Decimal("0.00"),
    )

    if payload.notes is not None:
        production_run.notes = payload.notes

    _finalize_output_and_packaging(
        db,
        production_run=production_run,
        variant=variant,
        bom_version=bom_version,
        pouch_item=pouch_item,
        carton_item=carton_item,
        good_output_packets=payload.good_output_packets,
        damaged_pouches=payload.damaged_pouches,
        cartons_used=payload.cartons_used,
        scrap_qty_base=payload.scrap_qty_base,
        raw_materials_fifo_cost=rm_cost,
        labour_cost=payload.labour_cost,
        overhead_cost=payload.overhead_cost,
        current_user=current_user,
    )

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="production_runs",
        entity_id=str(production_run.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(production_run),
    )

    return hydrate_production_run(db, production_run)


# ---------------------------------------------------------------------------
# 2. PATCH COSTS (LABOUR & OVERHEAD ATTACHMENT - STEP 8)
# ---------------------------------------------------------------------------
def update_production_run_costs(
    db: Session,
    *,
    run_id: uuid.UUID,
    payload: ProductionRunCostUpdate,
    current_user: User,
) -> ProductionRunResponse:
    """Attaches or updates labour_cost and overhead_cost and recomputes FIFO layer unit cost."""
    production_run = db.get(ProductionRun, run_id)
    if production_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Production run '{run_id}' not found.",
        )

    before_dict = model_to_audit_dict(production_run)

    old_labour = production_run.labour_cost
    old_overhead = production_run.overhead_cost
    material_packaging_cost = production_run.total_batch_cost - old_labour - old_overhead

    if payload.labour_cost is not None:
        production_run.labour_cost = payload.labour_cost.quantize(Decimal("0.01"))
    if payload.overhead_cost is not None:
        production_run.overhead_cost = payload.overhead_cost.quantize(Decimal("0.01"))

    new_total_cost = (
        material_packaging_cost + production_run.labour_cost + production_run.overhead_cost
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    production_run.total_batch_cost = new_total_cost

    if production_run.good_output_packets and production_run.good_output_packets > 0:
        new_unit_cost_base = (new_total_cost / Decimal(production_run.good_output_packets)).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
        new_cost_per_pkt = (new_total_cost / Decimal(production_run.good_output_packets)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        new_unit_cost_base = Decimal("0.000000")
        new_cost_per_pkt = Decimal("0.00")

    production_run.unit_cost_base = new_unit_cost_base
    production_run.cost_per_packet = new_cost_per_pkt

    layers = db.scalars(
        select(FifoCostLayer).where(
            (FifoCostLayer.ref_id == production_run.id)
            | (FifoCostLayer.batch_code == production_run.batch_code)
        )
    ).all()
    for layer in layers:
        layer.unit_cost_base = new_unit_cost_base

    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="production_runs",
        entity_id=str(production_run.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(production_run),
    )

    return hydrate_production_run(db, production_run)


# ---------------------------------------------------------------------------
# 3. GET PRODUCTION RUN BY ID
# ---------------------------------------------------------------------------
def get_production_run_by_id(db: Session, run_id: uuid.UUID) -> ProductionRunResponse:
    run = db.get(ProductionRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Production run '{run_id}' not found.",
        )
    return hydrate_production_run(db, run)


# ---------------------------------------------------------------------------
# 4. LIST PRODUCTION RUNS (FILTERABLE & PAGINATED)
# ---------------------------------------------------------------------------
def list_production_runs(
    db: Session,
    *,
    product_variant_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    batch_code: str | None = None,
    is_flagged: bool | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = 50,
) -> ProductionRunListResponse:
    query = select(ProductionRun)

    if product_variant_id is not None:
        query = query.where(ProductionRun.product_variant_id == product_variant_id)
    if status_filter:
        query = query.where(ProductionRun.status == status_filter)
    if batch_code:
        query = query.where(ProductionRun.batch_code.ilike(f"%{batch_code}%"))
    if start_date:
        query = query.where(ProductionRun.run_date >= start_date)
    if end_date:
        query = query.where(ProductionRun.run_date <= end_date)

    if is_flagged is not None:
        flagged_subquery = (
            select(ProductionVariance.production_run_id)
            .where(ProductionVariance.is_flagged == True)  # noqa: E712
            .distinct()
        )
        if is_flagged:
            query = query.where(ProductionRun.id.in_(flagged_subquery))
        else:
            query = query.where(ProductionRun.id.not_in(flagged_subquery))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    runs = db.scalars(
        query.order_by(ProductionRun.run_date.desc(), ProductionRun.created_at.desc())
        .offset(offset)
        .limit(page_size)
    ).all()

    items = [hydrate_production_run(db, r) for r in runs]

    return ProductionRunListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


# ---------------------------------------------------------------------------
# 5. ORDER-BASED PRODUCTION DEMAND PLAN (Section 6)
# ---------------------------------------------------------------------------
def get_production_demand_plan(db: Session) -> ProductionDemandPlanResponse:
    """Compute net packet deficits across open sales orders and suggest batch counts."""
    open_statuses = [
        SalesOrderStatus.DRAFT,
        SalesOrderStatus.CONFIRMED,
        SalesOrderStatus.SHORTAGE_WARNING,
    ]

    variants = db.scalars(
        select(ProductVariant)
        .options(joinedload(ProductVariant.item))
        .where(ProductVariant.is_active == True)  # noqa: E712
    ).all()

    open_order_rows = db.execute(
        select(
            SalesOrderLine.item_id,
            func.coalesce(func.sum(SalesOrderLine.qty_ordered), Decimal("0.0000")).label("qty"),
            func.count(func.distinct(SalesOrder.id)).label("order_cnt"),
        )
        .join(SalesOrder, SalesOrder.id == SalesOrderLine.sales_order_id)
        .where(SalesOrder.status.in_(open_statuses))
        .group_by(SalesOrderLine.item_id)
    ).all()
    open_by_item: dict[uuid.UUID, tuple[Decimal, int]] = {
        row.item_id: (Decimal(row.qty), int(row.order_cnt)) for row in open_order_rows
    }

    total_open_orders = (
        db.scalar(
            select(func.count(SalesOrder.id)).where(SalesOrder.status.in_(open_statuses))
        )
        or 0
    )

    in_prog_rows = db.execute(
        select(
            ProductionRun.product_variant_id,
            func.coalesce(func.sum(ProductionRun.planned_packets), 0).label("qty"),
        )
        .where(
            ProductionRun.status.in_(
                [ProductionRunStatus.PLANNED, ProductionRunStatus.IN_PROGRESS]
            )
        )
        .group_by(ProductionRun.product_variant_id)
    ).all()
    in_prog_by_variant: dict[uuid.UUID, Decimal] = {
        row.product_variant_id: Decimal(row.qty) for row in in_prog_rows
    }

    bom_versions = db.scalars(
        select(BomVersion).where(BomVersion.is_active == True)  # noqa: E712
    ).all()
    yield_by_bom: dict[uuid.UUID, Decimal] = {
        bv.bom_id: bv.base_yield_weight_g for bv in bom_versions
    }

    plan_items: list[DemandPlanVariantItem] = []
    for v in variants:
        if not v.item:
            continue
        base_yield_g = yield_by_bom.get(v.bom_id) if v.bom_id else None
        if base_yield_g is None or base_yield_g <= 0:
            base_yield_g = Decimal("40000.0000")
        packets_per_batch = max(1, int(base_yield_g / v.pack_weight_g))

        open_qty, order_cnt = open_by_item.get(v.item_id, (Decimal("0.0000"), 0))
        live_fg = get_live_stock(db, v.item_id).qty_base
        in_prog = in_prog_by_variant.get(v.id, Decimal("0.0000"))

        deficit = max(Decimal("0.0000"), open_qty - (live_fg + in_prog))
        net_deficit_packets = int(math.ceil(float(deficit)))
        recommended_batches = (
            int(math.ceil(net_deficit_packets / packets_per_batch))
            if net_deficit_packets > 0
            else 0
        )
        recommended_packets = recommended_batches * packets_per_batch

        plan_items.append(
            DemandPlanVariantItem(
                product_variant_id=v.id,
                item_id=v.item_id,
                sku=v.item.sku,
                name=v.item.name,
                pack_weight_g=v.pack_weight_g,
                base_yield_weight_g=base_yield_g,
                packets_per_batch=packets_per_batch,
                open_order_qty=open_qty,
                live_fg_stock=live_fg,
                in_progress_qty=in_prog,
                net_deficit_packets=net_deficit_packets,
                recommended_batches=recommended_batches,
                recommended_packets=recommended_packets,
                open_order_count=order_cnt,
            )
        )

    plan_items.sort(key=lambda x: (-x.recommended_batches, -x.net_deficit_packets, x.sku))
    variants_needing = sum(1 for p in plan_items if p.recommended_batches > 0)

    return ProductionDemandPlanResponse(
        items=plan_items,
        total_open_orders=int(total_open_orders),
        variants_needing_production=variants_needing,
    )
