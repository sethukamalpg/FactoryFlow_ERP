"""
Pytest fixtures for FactoryFlow backend test suite.
Uses SQLite in-memory for fast isolated unit tests (no Docker required in CI).
Phase 2 integration tests (test_phase2_models.py) use their own engine fixture
that connects directly to the DATABASE_URL set in the environment.
"""
import os
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from fastapi.testclient import TestClient

# Only force SQLite if DATABASE_URL is not already set to a real Postgres URL
_existing_url = os.environ.get("DATABASE_URL", "")
if not _existing_url.startswith("postgresql"):
    os.environ["DATABASE_URL"] = "sqlite:///./test_factoryflow.db"

from app.db.base import Base  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402

SQLALCHEMY_TEST_URL = os.environ.get("DATABASE_URL", "sqlite:///./test_factoryflow.db")
# Phase 1 unit tests always use SQLite
SQLITE_URL = "sqlite:///./test_factoryflow.db"

engine = create_engine(SQLITE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(scope="session", autouse=True)
def create_test_database():
    """Create all tables at start of test session, drop at end."""
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    # Clean up test database file (Windows may hold a lock briefly)
    db_path = "./test_factoryflow.db"
    if os.path.exists(db_path):
        try:
            os.remove(db_path)
        except PermissionError:
            pass  # Windows file lock; file is harmless and gitignored


@pytest.fixture(scope="function")
def db_session() -> Session:
    """Provide a transactional database session that rolls back after each test."""
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(scope="module")
def client() -> TestClient:
    """FastAPI TestClient that uses the SQLite test database."""
    return TestClient(app)
