from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(description="'healthy' or 'degraded'")
    app_name: str
    app_version: str
    environment: str
    database_connected: bool
    database_dialect: str
    database_latency_ms: Optional[float] = None
    server_time: datetime
    company: str
    state_code: str
