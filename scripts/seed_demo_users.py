#!/usr/bin/env python
"""
Idempotent demo user seeder for FactoryFlow ERP.

Inserts 5 role-specific users using Argon2id hashes.
Safe to run multiple times (upsert on username conflict).
Requires ENVIRONMENT != 'production' (guard against accidental prod seeding).

Usage:
    cd e:\\FactoryFlow
    python scripts/seed_demo_users.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — allow running from project root or scripts/ dir
# ---------------------------------------------------------------------------
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "backend"))

from dotenv import load_dotenv

load_dotenv(root / "backend" / ".env")
load_dotenv(root / ".env", override=False)

from app.core.config import settings  # noqa: E402

if settings.ENVIRONMENT.lower() == "production":
    print("ERROR: Seeder must not run in production. Set ENVIRONMENT=development.")
    sys.exit(1)

import uuid  # noqa: E402

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.security import hash_password  # noqa: E402

DEMO_PASSWORD = "Demo@1234"

DEMO_USERS = [
    {
        "username": "salesman",
        "email": "salesman@factoryflow.in",
        "full_name": "Demo Salesman",
        "role": "SALESMAN",
    },
    {
        "username": "admin",
        "email": "admin@factoryflow.in",
        "full_name": "Demo Admin",
        "role": "ADMIN",
    },
    {
        "username": "production",
        "email": "production@factoryflow.in",
        "full_name": "Demo Production Manager",
        "role": "PRODUCTION",
    },
    {
        "username": "auditor",
        "email": "auditor@factoryflow.in",
        "full_name": "Demo Auditor",
        "role": "AUDITOR",
    },
    {
        "username": "owner",
        "email": "owner@factoryflow.in",
        "full_name": "Demo Owner",
        "role": "OWNER",
    },
]


def seed() -> None:
    engine = create_engine(settings.DATABASE_URL, echo=False)
    Session = sessionmaker(bind=engine)

    hashed_pw = hash_password(DEMO_PASSWORD)

    with Session() as db:
        for u in DEMO_USERS:
            uid = uuid.uuid4()
            # Use CAST() to avoid :: cast conflicting with psycopg2 %(param)s syntax
            db.execute(
                text("""
                    INSERT INTO users (id, username, email, hashed_password, full_name, role, is_active)
                    VALUES (
                        :id, :username, :email, :hashed_password, :full_name,
                        CAST(:role AS user_role_enum), TRUE
                    )
                    ON CONFLICT (username) DO UPDATE
                        SET email           = EXCLUDED.email,
                            hashed_password = EXCLUDED.hashed_password,
                            full_name       = EXCLUDED.full_name,
                            role            = EXCLUDED.role,
                            is_active       = TRUE,
                            updated_at      = now()
                """),
                {
                    "id": str(uid),
                    "username": u["username"],
                    "email": u["email"],
                    "hashed_password": hashed_pw,
                    "full_name": u["full_name"],
                    "role": u["role"],
                },
            )
            print(f"  ✓ Upserted  {u['role']:<12}  {u['email']}")

        db.commit()
        print(f"\nSeeded {len(DEMO_USERS)} demo users with password: {DEMO_PASSWORD}")


if __name__ == "__main__":
    print(f"[seed_demo_users] environment={settings.ENVIRONMENT}  db={settings.DATABASE_URL[:60]}...")
    seed()
