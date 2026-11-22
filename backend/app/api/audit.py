"""Audit log query API router."""
from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import require_roles
from app.models.audit import AuditLog
from app.models.users import User, UserRole
from app.schemas.audit import AuditLogListResponse, AuditLogResponse

router = APIRouter()

# Accessible ONLY by AUDITOR, ADMIN, and OWNER
_authorized_user = require_roles(UserRole.AUDITOR, UserRole.ADMIN, UserRole.OWNER)


@router.get("", response_model=AuditLogListResponse, status_code=status.HTTP_200_OK)
def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    page: int = Query(default=1, ge=1, description="Page number starting at 1"),
    page_size: int = Query(default=50, ge=1, le=200, description="Items per page"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_authorized_user),
) -> AuditLogListResponse:
    """Query immutable audit logs with multi-column filtering and pagination.

    Accessible strictly by AUDITOR, ADMIN, and OWNER.
    SALESMAN and PRODUCTION receive HTTP 403 Forbidden.
    """
    stmt = select(AuditLog)

    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action.upper())
    if start_date:
        stmt = stmt.where(AuditLog.created_at >= start_date)
    if end_date:
        stmt = stmt.where(AuditLog.created_at <= end_date)

    # Compute total count
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    # Paginate ordered newest first
    offset = (page - 1) * page_size
    items_stmt = stmt.order_by(AuditLog.created_at.desc()).offset(offset).limit(page_size)
    items = db.scalars(items_stmt).all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return AuditLogListResponse(
        items=[AuditLogResponse.model_validate(it) for it in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
