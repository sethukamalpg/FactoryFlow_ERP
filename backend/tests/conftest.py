"""
Pytest fixtures for FactoryFlow backend test suite.
Supports PostgreSQL (Supabase / local Docker) with per-test transaction rollback
via SQLAlchemy 2.0 join_transaction_mode="create_savepoint", and SQLite fallback.
"""
import os
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from fastapi.testclient import TestClient


def _get_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    for p in [".env", "../.env", "backend/.env"]:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("DATABASE_URL=") and not line.startswith("#"):
                        return line.split("=", 1)[1].strip()
    return "sqlite:///./test_factoryflow.db"


DATABASE_URL = _get_database_url()
os.environ["DATABASE_URL"] = DATABASE_URL
IS_POSTGRES = DATABASE_URL.startswith("postgresql")

# Set up engine
if IS_POSTGRES:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )
else:
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
    )

TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

from app.db.base import Base  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402

_active_test_connection = None
_active_test_session = None


def override_get_db():
    if _active_test_session is not None:
        yield _active_test_session
    else:
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Only create/drop tables if using SQLite fallback; never against live PostgreSQL."""
    if not IS_POSTGRES:
        Base.metadata.create_all(bind=engine)
        yield
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        db_path = "./test_factoryflow.db"
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except PermissionError:
                pass
    else:
        yield
        engine.dispose()


@pytest.fixture(scope="function")
def db_session():
    """
    Provide a transactional database session.
    On PostgreSQL: uses an outer transaction + SAVEPOINT so db.commit() won't persist junk data.
    On SQLite: uses standard rollback on close.
    """
    global _active_test_connection, _active_test_session
    if IS_POSTGRES:
        conn = engine.connect()
        outer_tx = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        _active_test_connection = conn
        _active_test_session = session
        try:
            yield session
        finally:
            session.close()
            outer_tx.rollback()
            conn.close()
            _active_test_session = None
            _active_test_connection = None
    else:
        session = TestingSessionLocal()
        _active_test_session = session
        try:
            yield session
        finally:
            session.rollback()
            session.close()
            _active_test_session = None


@pytest.fixture(scope="function")
def client(db_session) -> TestClient:
    """FastAPI TestClient bound to the isolated db_session transaction."""
    return TestClient(app)
