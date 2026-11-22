from fastapi import APIRouter
from app.api.health import router as health_router
from app.api.auth import router as auth_router

api_router = APIRouter()

# Core system health & heartbeat
api_router.include_router(health_router, prefix="", tags=["System Health"])

# Authentication & RBAC
api_router.include_router(auth_router, prefix="/auth", tags=["Authentication"])

# Audit Logs
from app.api.audit import router as audit_router
api_router.include_router(audit_router, prefix="/audit-logs", tags=["Audit Logs"])
