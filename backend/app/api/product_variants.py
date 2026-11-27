"""Product Variants & Packaging BOM API router."""
from __future__ import annotations

import math
import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.master import Item, ItemType, ProductVariant
from app.models.production import Bom, BomLine, BomVersion, PackagingBomLine
from app.models.users import User, UserRole
from app.schemas.master import (
    ProductVariantCreate,
    ProductVariantListResponse,
    ProductVariantResponse,
    ProductVariantUpdate,
)
from app.schemas.production import (
    PackagingBomLineCreate,
    PackagingBomLineResponse,
    ScaledBomResponse,
    ScaledIngredientLine,
    ScaledPackagingLine,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event

router = APIRouter()

_read_users = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.SALESMAN)
_write_users = require_roles(UserRole.ADMIN, UserRole.OWNER)


@router.post("", response_model=ProductVariantResponse, status_code=status.HTTP_201_CREATED)
def create_product_variant(
    var_in: ProductVariantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductVariantResponse:
    # Verify item exists and is FINISHED_GOOD
    item = db.get(Item, var_in.item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked item not found.")
    if item.item_type != ItemType.FINISHED_GOOD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Item must be of type FINISHED_GOOD, got {item.item_type}",
        )

    # Check unique constraint on item_id
    existing = db.scalars(select(ProductVariant).where(ProductVariant.item_id == var_in.item_id)).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Product variant for item_id '{var_in.item_id}' already exists.",
        )

    if var_in.bom_id is not None:
        bom = db.get(Bom, var_in.bom_id)
        if bom is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced BOM not found.")

    variant = ProductVariant(
        item_id=var_in.item_id,
        bom_id=var_in.bom_id,
        pack_weight_g=var_in.pack_weight_g,
        packets_per_carton=var_in.packets_per_carton,
        selling_price=var_in.selling_price,
        shelf_life_days=var_in.shelf_life_days,
        is_active=var_in.is_active,
    )
    db.add(variant)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="product_variants",
        entity_id=str(variant.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(variant),
    )
    db.commit()
    db.refresh(variant)
    return ProductVariantResponse.model_validate(variant)


@router.get("", response_model=ProductVariantListResponse, status_code=status.HTTP_200_OK)
def list_product_variants(
    bom_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> ProductVariantListResponse:
    stmt = select(ProductVariant).options(joinedload(ProductVariant.item))

    if current_user.role == UserRole.SALESMAN:
        stmt = stmt.where(ProductVariant.is_active == True)  # noqa: E712
    elif is_active is not None:
        stmt = stmt.where(ProductVariant.is_active == is_active)

    if bom_id is not None:
        stmt = stmt.where(ProductVariant.bom_id == bom_id)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(ProductVariant.created_at.desc()).offset(offset).limit(page_size)
    variants = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return ProductVariantListResponse(
        items=[ProductVariantResponse.model_validate(v) for v in variants],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{id}", response_model=ProductVariantResponse, status_code=status.HTTP_200_OK)
def get_product_variant(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> ProductVariantResponse:
    stmt = select(ProductVariant).options(joinedload(ProductVariant.item)).where(ProductVariant.id == id)
    variant = db.scalars(stmt).first()
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")
    if current_user.role == UserRole.SALESMAN and not variant.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")
    return ProductVariantResponse.model_validate(variant)


@router.put("/{id}", response_model=ProductVariantResponse, status_code=status.HTTP_200_OK)
def update_product_variant(
    id: uuid.UUID,
    var_in: ProductVariantUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductVariantResponse:
    variant = db.get(ProductVariant, id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")

    before_dict = model_to_audit_dict(variant)

    if var_in.bom_id is not None:
        variant.bom_id = var_in.bom_id
    if var_in.pack_weight_g is not None:
        variant.pack_weight_g = var_in.pack_weight_g
    if var_in.packets_per_carton is not None:
        variant.packets_per_carton = var_in.packets_per_carton
    if var_in.selling_price is not None:
        variant.selling_price = var_in.selling_price
    if var_in.shelf_life_days is not None:
        variant.shelf_life_days = var_in.shelf_life_days
    if var_in.is_active is not None:
        variant.is_active = var_in.is_active

    db.flush()
    record_audit_event(
        db,
        action="UPDATE",
        entity_type="product_variants",
        entity_id=str(variant.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(variant),
    )
    db.commit()
    db.refresh(variant)
    return ProductVariantResponse.model_validate(variant)


@router.patch("/{id}/deactivate", response_model=ProductVariantResponse, status_code=status.HTTP_200_OK)
@router.delete("/{id}", response_model=ProductVariantResponse, status_code=status.HTTP_200_OK)
def deactivate_product_variant(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ProductVariantResponse:
    variant = db.get(ProductVariant, id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")

    before_dict = model_to_audit_dict(variant)
    variant.is_active = False
    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="product_variants",
        entity_id=str(variant.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(variant),
    )
    db.commit()
    db.refresh(variant)
    return ProductVariantResponse.model_validate(variant)


# ---------------------------------------------------------------------------
# Packaging BOM Lines for Variant
# ---------------------------------------------------------------------------
@router.post("/{id}/packaging-bom", response_model=PackagingBomLineResponse, status_code=status.HTTP_201_CREATED)
def add_packaging_bom_line(
    id: uuid.UUID,
    line_in: PackagingBomLineCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION)),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> PackagingBomLineResponse:
    """Add a packaging BOM rule specific to this finished variant (e.g. pouch, carton)."""
    variant = db.get(ProductVariant, id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")

    if not variant.bom_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Variant does not have a linked BOM. Link a BOM before configuring packaging.",
        )

    # Get active BOM version
    stmt = select(BomVersion).where(
        BomVersion.bom_id == variant.bom_id,
        BomVersion.is_active == True,  # noqa: E712
    )
    active_version = db.scalars(stmt).first()
    if active_version is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Linked BOM has no active version.",
        )

    # Validate packaging item
    pkg_item = db.get(Item, line_in.item_id)
    if pkg_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Packaging item not found")
    if pkg_item.item_type != ItemType.PACKAGING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Item must be of type PACKAGING, got {pkg_item.item_type}",
        )

    pkg_line = PackagingBomLine(
        bom_version_id=active_version.id,
        product_variant_id=variant.id,
        item_id=line_in.item_id,
        qty_per_packet=line_in.qty_per_packet,
    )
    db.add(pkg_line)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="packaging_bom_lines",
        entity_id=str(pkg_line.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(pkg_line),
    )
    db.commit()
    db.refresh(pkg_line)
    return PackagingBomLineResponse.model_validate(pkg_line)


@router.get("/{id}/packaging-bom", response_model=list[PackagingBomLineResponse], status_code=status.HTTP_200_OK)
def list_packaging_bom_lines(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> list[PackagingBomLineResponse]:
    variant = db.get(ProductVariant, id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")

    stmt = (
        select(PackagingBomLine)
        .options(joinedload(PackagingBomLine.item))
        .where(
            (PackagingBomLine.product_variant_id == variant.id)
            | (PackagingBomLine.product_variant_id.is_(None))
        )
    )
    lines = db.scalars(stmt).all()
    return [PackagingBomLineResponse.model_validate(line) for line in lines]


# ---------------------------------------------------------------------------
# SCALED BOM CALCULATION
# ---------------------------------------------------------------------------
@router.get("/{id}/scaled-bom", response_model=ScaledBomResponse, status_code=status.HTTP_200_OK)
def get_scaled_bom(
    id: uuid.UUID,
    planned_packets: int = Query(..., gt=0, description="Target packets to produce"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> ScaledBomResponse:
    """Calculate exact weight-based scaled BOM requirements for planned_packets.

    Scaling formula:
        M = (planned_packets * pack_weight_g) / base_yield_weight_g
        ingredient_required_qty = line.qty_per_batch * M
    """
    stmt = (
        select(ProductVariant)
        .options(joinedload(ProductVariant.item))
        .where(ProductVariant.id == id)
    )
    variant = db.scalars(stmt).first()
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")

    if not variant.bom_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Variant has no BOM assigned.",
        )

    bom = db.get(Bom, variant.bom_id)
    if bom is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked BOM not found")

    # Get active BOM version with ingredient lines
    bv_stmt = (
        select(BomVersion)
        .options(joinedload(BomVersion.bom_lines).joinedload(BomLine.item))
        .where(BomVersion.bom_id == variant.bom_id, BomVersion.is_active == True)  # noqa: E712
    )
    active_version = db.scalars(bv_stmt).first()
    if active_version is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"BOM '{bom.name}' has no active version.",
        )

    # Scaling Factor: M = (planned_packets * pack_weight_g) / base_yield_weight_g
    total_dough_needed_g = Decimal(planned_packets) * variant.pack_weight_g
    scaling_factor = total_dough_needed_g / active_version.base_yield_weight_g

    # Scaled ingredient lines
    scaled_ingredients: list[ScaledIngredientLine] = []
    for line in active_version.bom_lines:
        scaled_qty = line.qty_per_batch * scaling_factor
        conv = line.item.conversion_factor if line.item.conversion_factor > 0 else Decimal("1.0000")
        scaled_display = (scaled_qty / conv).quantize(Decimal("0.0001"))
        scaled_ingredients.append(
            ScaledIngredientLine(
                item_id=line.item_id,
                sku=line.item.sku,
                name=line.item.name,
                base_unit=line.item.base_unit,
                display_unit=line.item.display_unit,
                conversion_factor=conv,
                standard_batch_qty=line.qty_per_batch,
                scaled_required_qty=scaled_qty.quantize(Decimal("0.0001")),
                scaled_required_qty_display=scaled_display,
            )
        )

    # Scaled packaging lines
    pkg_stmt = (
        select(PackagingBomLine)
        .options(joinedload(PackagingBomLine.item))
        .where(
            PackagingBomLine.bom_version_id == active_version.id,
            (PackagingBomLine.product_variant_id == variant.id)
            | (PackagingBomLine.product_variant_id.is_(None)),
        )
    )
    pkg_lines = db.scalars(pkg_stmt).all()
    scaled_packaging: list[ScaledPackagingLine] = []
    for pkg in pkg_lines:
        scaled_pkg_qty = pkg.qty_per_packet * Decimal(planned_packets)
        scaled_packaging.append(
            ScaledPackagingLine(
                item_id=pkg.item_id,
                sku=pkg.item.sku,
                name=pkg.item.name,
                base_unit=pkg.item.base_unit,
                qty_per_packet=pkg.qty_per_packet,
                scaled_required_qty=scaled_pkg_qty.quantize(Decimal("0.0001")),
            )
        )

    # Cartons required
    ppc = variant.packets_per_carton if variant.packets_per_carton > 0 else Decimal("20.0000")
    cartons_req = math.ceil(Decimal(planned_packets) / ppc)

    return ScaledBomResponse(
        product_variant_id=variant.id,
        variant_sku=variant.item.sku,
        variant_name=variant.item.name,
        pack_weight_g=variant.pack_weight_g,
        planned_packets=planned_packets,
        packets_per_carton=variant.packets_per_carton,
        cartons_required=cartons_req,
        bom_id=bom.id,
        bom_name=bom.name,
        bom_version_id=active_version.id,
        version_number=active_version.version_number,
        base_yield_weight_g=active_version.base_yield_weight_g,
        scaling_factor=scaling_factor.quantize(Decimal("0.0001")),
        ingredients=scaled_ingredients,
        packaging=scaled_packaging,
    )
