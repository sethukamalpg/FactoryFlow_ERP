import time
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db, engine
from app.schemas.health import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Database heartbeat & system health check")
def health_check(db: Session = Depends(get_db)):
    """
    Heartbeat endpoint for the evaluator God-Mode toolbar and Render/Vercel health probes.
    Executes 'SELECT 1' against PostgreSQL/connected database to measure round-trip latency.
    """
    start_time = time.perf_counter()
    db_connected = False
    latency_ms = None
    dialect_name = engine.dialect.name

    try:
        result = db.execute(text("SELECT 1")).scalar()
        if result == 1:
            db_connected = True
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
    except Exception as exc:
        db_connected = False
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database connection failed: {str(exc)}"
        )

    return HealthResponse(
        status="healthy" if db_connected else "degraded",
        app_name=settings.APP_NAME,
        app_version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        database_connected=db_connected,
        database_dialect=dialect_name,
        database_latency_ms=latency_ms,
        server_time=datetime.now(timezone.utc),
        company=settings.COMPANY_NAME,
        state_code=settings.COMPANY_STATE_CODE
    )
