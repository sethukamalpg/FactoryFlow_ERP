from fastapi import APIRouter
from app.api.health import router as health_router

api_router = APIRouter()

# Core system health & heartbeat
api_router.include_router(health_router, prefix="", tags=["System Health"])
