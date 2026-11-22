"""Phase 11: Food-Safety Traceability API — GET /api/traceability/batch/{batch_code}."""
from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import require_roles
from app.models.users import User, UserRole
from app.schemas.sales import BatchRecallTraceabilityResponse
from app.services.sales_service import trace_batch_recall

router = APIRouter()

_trace_readers = require_roles(UserRole.ADMIN, UserRole.PRODUCTION, UserRole.AUDITOR, UserRole.OWNER)


@router.get("/batch/{batch_code}", response_model=BatchRecallTraceabilityResponse, status_code=status.HTTP_200_OK)
def get_batch_traceability_endpoint(
    batch_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_trace_readers),
) -> BatchRecallTraceabilityResponse:
    """Full end-to-end recall traceability for a given finished good batch:
    Returns upstream BOM ingredient consumption lot details AND downstream customers and invoices dispatched.
    """
    return trace_batch_recall(db, batch_code=batch_code)
