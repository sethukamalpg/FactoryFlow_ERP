#!/usr/bin/env python
"""Idempotent operator account seeder for FactoryFlow ERP."""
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
from app.db.base import Base  # noqa: E402
from app.models.users import User, UserRole  # noqa: E402

import uuid  # noqa: E402

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.models.master import Item  # noqa: E402

SEED_PASSWORD = "FactoryFlow@123"

DEMO_USERS = [
    {
        "username": "salesman",
        "email": "salesman@factoryflow.in",
        "full_name": "Field Salesman",
        "role": "SALESMAN",
    },
    {
        "username": "admin",
        "email": "admin@factoryflow.in",
        "full_name": "Factory Administrator",
        "role": "ADMIN",
    },
    {
        "username": "production",
        "email": "production@factoryflow.in",
        "full_name": "Production Supervisor",
        "role": "PRODUCTION",
    },
    {
        "username": "auditor",
        "email": "auditor@factoryflow.in",
        "full_name": "Accountant / Auditor",
        "role": "AUDITOR",
    },
    {
        "username": "owner",
        "email": "owner@factoryflow.in",
        "full_name": "Factory Owner",
        "role": "OWNER",
    },
]


def seed() -> None:
    engine = create_engine(settings.DATABASE_URL, echo=False)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    hashed_pw = hash_password(SEED_PASSWORD)

    with Session() as db:
        for u in DEMO_USERS:
            from sqlalchemy import or_
            user = db.query(User).filter(or_(User.username == u["username"], User.email == u["email"])).first()
            if user:
                user.username = u["username"]
                user.email = u["email"]
                user.hashed_password = hashed_pw
                user.full_name = u["full_name"]
                user.role = UserRole(u["role"])
                user.is_active = True
            else:
                db.add(User(
                    id=uuid.uuid4(),
                    username=u["username"],
                    email=u["email"],
                    hashed_password=hashed_pw,
                    full_name=u["full_name"],
                    role=UserRole(u["role"]),
                    is_active=True,
                ))
            print(f"  Upserted  {u['role']:<12}  {u['email']}")

        db.commit()
        if db.query(Item).count() == 0:
            from app.api.benchmark import reset_section5
            reset_section5(db)
            print("Seeded benchmark master data and opening stock.")
        print(f"\nSeeded {len(DEMO_USERS)} operator accounts.")
        print("Initial password for the deployment: FactoryFlow@123")


if __name__ == "__main__":
    print(f"[seed_demo_users] environment={settings.ENVIRONMENT}  db={settings.DATABASE_URL[:60]}...")
    seed()
