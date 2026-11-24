"""
Pytest fixtures for FactoryFlow backend test suite.
Supports PostgreSQL (Supabase / local Docker) with per-test transaction rollback
via SQLAlchemy 2.0 join_transaction_mode="create_savepoint", and SQLite fallback.
"""
import os
import tempfile
from pathlib import Path
os.environ["TESTING"] = "1"
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from fastapi.testclient import TestClient


def _get_database_url() -> str:
    """Use an explicitly configured test database, never the app database."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    test_db = Path(tempfile.gettempdir()) / f"factoryflow_test_{os.getpid()}.db"
    return f"sqlite:///{test_db.as_posix()}"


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
        from app.core.security import hash_password
        from app.models.users import User, UserRole
        import uuid
        with TestingSessionLocal() as seed_db:
            users = [
                ("3a389377-331c-4cfc-be33-c4b71fa58970", "salesman", "SALESMAN"),
                ("b6d19962-0eb6-42c1-b509-3b0c3546c582", "admin", "ADMIN"),
                ("8d167fa4-b33a-44eb-be43-5bb7ebc4a72a", "production", "PRODUCTION"),
                ("f53cb3cf-0b5f-415f-8e3e-8299d7e144b1", "auditor", "AUDITOR"),
                ("a8a3a1f5-bcb7-477f-b804-e8c5867a3178", "owner", "OWNER"),
            ]
            for uid, username, role in users:
                if not seed_db.get(User, uuid.UUID(uid)):
                    seed_db.add(User(
                        id=uuid.UUID(uid),
                        username=username,
                        email=f"{username}@factoryflow.in",
                        hashed_password=hash_password("FactoryFlow@123"),
                        full_name=f"{role.title()} Operator",
                        role=UserRole(role),
                        is_active=True,
                    ))
            seed_db.commit()
        yield
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        db_path = DATABASE_URL.removeprefix("sqlite:///")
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


@pytest.fixture(scope="session")
def demo_tokens():
    """Pre-computed JWT access tokens for the 5 demo roles for instant test auth."""
    from app.core.security import create_access_token
    users = {
        "SALESMAN": {"id": "3a389377-331c-4cfc-be33-c4b71fa58970", "email": "salesman@factoryflow.in"},
        "ADMIN": {"id": "b6d19962-0eb6-42c1-b509-3b0c3546c582", "email": "admin@factoryflow.in"},
        "PRODUCTION": {"id": "8d167fa4-b33a-44eb-be43-5bb7ebc4a72a", "email": "production@factoryflow.in"},
        "AUDITOR": {"id": "f53cb3cf-0b5f-415f-8e3e-8299d7e144b1", "email": "auditor@factoryflow.in"},
        "OWNER": {"id": "a8a3a1f5-bcb7-477f-b804-e8c5867a3178", "email": "owner@factoryflow.in"},
    }
    tokens = {}
    for role, info in users.items():
        token = create_access_token(info["id"], email=info["email"], role=role)
        tokens[role] = {"Authorization": f"Bearer {token}"}
    return tokens
