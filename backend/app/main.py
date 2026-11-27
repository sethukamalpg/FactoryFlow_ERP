from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.router import api_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("factoryflow.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION} ({settings.ENVIRONMENT})")
    logger.info(f"Target Factory: {settings.COMPANY_NAME} | State: {settings.COMPANY_STATE_CODE}")
    if settings.ENVIRONMENT.lower() != "production":
        from app.db.base import Base
        from app.core.database import engine
        import app.models  # noqa: F401
        Base.metadata.create_all(bind=engine)
    yield
    logger.info(f"Shutting down {settings.APP_NAME}")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Order-to-audit ERP for packaged snack manufacturing.",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS Middleware configuration (explicit origins + Vercel preview regex; avoid '*' + credentials clash)
_allow_origins = [o for o in settings.CORS_ORIGINS if o != "*" and "*" not in o]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins or ["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_origin_regex=r"https://.*\.vercel\.app|http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all API endpoints under /api
app.include_router(api_router, prefix="/api")



@app.get("/", tags=["Root"])
def root_redirect():
    return {
        "system": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs",
        "health": "/api/health"
    }


from app.api.health import health_check
from app.core.database import get_db
from fastapi import Depends
from sqlalchemy.orm import Session

@app.get("/health", tags=["Health"], include_in_schema=False)
def root_health(db: Session = Depends(get_db)):
    return health_check(db)

