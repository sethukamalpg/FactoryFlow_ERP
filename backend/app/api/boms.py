"""BOMs & Versioned Dough Recipes API router."""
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
from app.models.master import Item, ItemType
from app.models.production import Bom, BomLine, BomVersion, PackagingBomLine
from app.models.users import User, UserRole
from app.schemas.production import (
    BomCreate,
    BomListResponse,
    BomResponse,
    BomUpdate,
    BomVersionCreate,
    BomVersionResponse,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event

router = APIRouter()

# SALESMAN has NO access to BOMs -> 403
# PRODUCTION can create and manage BOMs
_bom_readers = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION, UserRole.AUDITOR)
_bom_writers = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.PRODUCTION)


@router.post("", response_model=BomResponse, status_code=status.HTTP_201_CREATED)
def create_bom(
    bom_in: BomCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_bom_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> BomResponse:
    bom = Bom(
        name=bom_in.name,
        description=bom_in.description,
        is_active=bom_in.is_active,
    )
    db.add(bom)
    db.flush()

    # Optional initial version
    if bom_in.initial_version:
        ver_in = bom_in.initial_version
        version = BomVersion(
            bom_id=bom.id,
            version_number=1,
            base_yield_weight_g=ver_in.base_yield_weight_g,
            variance_threshold_pct=ver_in.variance_threshold_pct,
            is_active=ver_in.is_active,
        )
        db.add(version)
        db.flush()

        # Add lines
        for line_in in ver_in.lines:
            # Check item is RAW_MATERIAL
            item = db.get(Item, line_in.item_id)
            if item is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {line_in.item_id} not found")
            b_line = BomLine(
                bom_version_id=version.id,
                item_id=line_in.item_id,
                qty_per_batch=line_in.qty_per_batch,
                notes=line_in.notes,
            )
            db.add(b_line)
        db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="boms",
        entity_id=str(bom.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(bom),
    )
    db.commit()
    db.refresh(bom)
    return get_bom(bom.id, db=db, current_user=current_user)


@router.get("", response_model=BomListResponse, status_code=status.HTTP_200_OK)
def list_boms(
    is_active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_bom_readers),
) -> BomListResponse:
    stmt = select(Bom)
    if is_active is not None:
        stmt = stmt.where(Bom.is_active == is_active)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(Bom.name.asc()).offset(offset).limit(page_size)
    boms = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    resp_items = [get_bom(b.id, db=db, current_user=current_user) for b in boms]
    return BomListResponse(
        items=resp_items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{id}", response_model=BomResponse, status_code=status.HTTP_200_OK)
def get_bom(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_bom_readers),
) -> BomResponse:
    bom = db.get(Bom, id)
    if bom is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOM not found")

    # Load all versions with lines
    v_stmt = (
        select(BomVersion)
        .options(
            joinedload(BomVersion.bom_lines).joinedload(BomLine.item),
            joinedload(BomVersion.packaging_bom_lines).joinedload(PackagingBomLine.item),
        )
        .where(BomVersion.bom_id == id)
        .order_by(BomVersion.version_number.desc())
    )
    versions = db.scalars(v_stmt).unique().all()

    active_ver = next((v for v in versions if v.is_active), None)

    return BomResponse(
        id=bom.id,
        name=bom.name,
        description=bom.description,
        is_active=bom.is_active,
        created_at=bom.created_at,
        active_version=BomVersionResponse.model_validate(active_ver) if active_ver else None,
        versions=[BomVersionResponse.model_validate(v) for v in versions],
    )


@router.post("/{id}/versions", response_model=BomVersionResponse, status_code=status.HTTP_201_CREATED)
def create_bom_version(
    id: uuid.UUID,
    ver_in: BomVersionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_bom_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> BomVersionResponse:
    """Create a new BOM version (recipe). If is_active=True, deactivates prior versions."""
    bom = db.get(Bom, id)
    if bom is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOM not found")

    # Determine next version number
    max_ver = db.scalar(
        select(func.max(BomVersion.version_number)).where(BomVersion.bom_id == id)
    )
    next_ver = (max_ver or 0) + 1

    # If activating new version, deactivate all prior versions while preserving history
    if ver_in.is_active:
        prior_versions = db.scalars(
            select(BomVersion).where(BomVersion.bom_id == id, BomVersion.is_active == True)  # noqa: E712
        ).all()
        for pv in prior_versions:
            pv.is_active = False
        db.flush()

    new_version = BomVersion(
        bom_id=id,
        version_number=next_ver,
        base_yield_weight_g=ver_in.base_yield_weight_g,
        variance_threshold_pct=ver_in.variance_threshold_pct,
        is_active=ver_in.is_active,
    )
    db.add(new_version)
    db.flush()

    # Add lines
    for line_in in ver_in.lines:
        item = db.get(Item, line_in.item_id)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item {line_in.item_id} not found")
        b_line = BomLine(
            bom_version_id=new_version.id,
            item_id=line_in.item_id,
            qty_per_batch=line_in.qty_per_batch,
            notes=line_in.notes,
        )
        db.add(b_line)
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="bom_versions",
        entity_id=str(new_version.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(new_version),
    )
    db.commit()
    db.refresh(new_version)

    # Return populated with lines
    v_stmt = (
        select(BomVersion)
        .options(
            joinedload(BomVersion.bom_lines).joinedload(BomLine.item),
            joinedload(BomVersion.packaging_bom_lines).joinedload(PackagingBomLine.item),
        )
        .where(BomVersion.id == new_version.id)
    )
    populated = db.scalars(v_stmt).unique().first()
    return BomVersionResponse.model_validate(populated)
