"""Items API router: Create, paginated list, get, update, soft-deactivate."""
from __future__ import annotations

import math
import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, get_current_user, require_roles
from app.models.master import Item, ItemType
from app.models.users import User, UserRole
from app.schemas.master import ItemCreate, ItemListResponse, ItemResponse, ItemUpdate, validate_uom_compatibility
from app.services.audit_service import model_to_audit_dict, record_audit_event

router = APIRouter()

# RBAC dependencies
_read_users = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.SALESMAN)
_write_users = require_roles(UserRole.ADMIN, UserRole.OWNER)


@router.post("", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(
    item_in: ItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ItemResponse:
    """Create a new Item. Restricted to ADMIN and OWNER."""
    # Check duplicate SKU
    existing = db.scalars(select(Item).where(Item.sku == item_in.sku)).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Item with SKU '{item_in.sku}' already exists.",
        )

    # Re-validate UOM conversion factor
    factor = validate_uom_compatibility(item_in.display_unit, item_in.base_unit, item_in.conversion_factor)

    item = Item(
        sku=item_in.sku,
        name=item_in.name,
        item_type=item_in.item_type,
        base_unit=item_in.base_unit,
        display_unit=item_in.display_unit,
        conversion_factor=factor,
        gst_rate=item_in.gst_rate,
        reorder_level=item_in.reorder_level,
        hsn_code=item_in.hsn_code,
        is_active=item_in.is_active,
    )
    db.add(item)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="items",
        entity_id=str(item.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(item),
    )
    db.commit()
    db.refresh(item)
    return ItemResponse.model_validate(item)


@router.get("", response_model=ItemListResponse, status_code=status.HTTP_200_OK)
def list_items(
    item_type: ItemType | None = None,
    is_active: bool | None = None,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> ItemListResponse:
    """Paginated list of Items. SALESMAN sees active items only."""
    stmt = select(Item)

    # Salesman constraint: strictly active items
    if current_user.role == UserRole.SALESMAN:
        stmt = stmt.where(Item.is_active == True)  # noqa: E712
    elif is_active is not None:
        stmt = stmt.where(Item.is_active == is_active)

    if item_type is not None:
        stmt = stmt.where(Item.item_type == item_type)

    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Item.sku.ilike(term), Item.name.ilike(term)))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(Item.sku.asc()).offset(offset).limit(page_size)
    items = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return ItemListResponse(
        items=[ItemResponse.model_validate(it) for it in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{id}", response_model=ItemResponse, status_code=status.HTTP_200_OK)
def get_item(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_read_users),
) -> ItemResponse:
    item = db.get(Item, id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    if current_user.role == UserRole.SALESMAN and not item.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    return ItemResponse.model_validate(item)


@router.put("/{id}", response_model=ItemResponse, status_code=status.HTTP_200_OK)
def update_item(
    id: uuid.UUID,
    item_in: ItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ItemResponse:
    item = db.get(Item, id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    before_dict = model_to_audit_dict(item)

    if item_in.name is not None:
        item.name = item_in.name
    if item_in.item_type is not None:
        item.item_type = item_in.item_type
    if item_in.gst_rate is not None:
        item.gst_rate = item_in.gst_rate
    if item_in.reorder_level is not None:
        item.reorder_level = item_in.reorder_level
    if item_in.hsn_code is not None:
        item.hsn_code = item_in.hsn_code
    if item_in.is_active is not None:
        item.is_active = item_in.is_active

    # Check UOM changes
    d_unit = item_in.display_unit or item.display_unit
    b_unit = item_in.base_unit or item.base_unit
    c_factor = item_in.conversion_factor if item_in.conversion_factor is not None else item.conversion_factor

    if item_in.display_unit is not None or item_in.base_unit is not None or item_in.conversion_factor is not None:
        factor = validate_uom_compatibility(d_unit, b_unit, c_factor)
        item.display_unit = d_unit
        item.base_unit = b_unit
        item.conversion_factor = factor

    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="items",
        entity_id=str(item.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(item),
    )
    db.commit()
    db.refresh(item)
    return ItemResponse.model_validate(item)


@router.patch("/{id}/deactivate", response_model=ItemResponse, status_code=status.HTTP_200_OK)
@router.delete("/{id}", response_model=ItemResponse, status_code=status.HTTP_200_OK)
def deactivate_item(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_write_users),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> ItemResponse:
    """Soft-deactivate item (never hard delete)."""
    item = db.get(Item, id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    before_dict = model_to_audit_dict(item)
    item.is_active = False
    db.flush()

    record_audit_event(
        db,
        action="UPDATE",
        entity_type="items",
        entity_id=str(item.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(item),
    )
    db.commit()
    db.refresh(item)
    return ItemResponse.model_validate(item)
