"""
Transactional Audit Service for FactoryFlow ERP.

Enforces:
1. Decimal-Safe JSON serialization (Decimals converted to exact strings, NEVER floats).
2. ISO-8601 timestamps and Enum value unwrapping.
3. Sensitive field redaction (password_hash, hashed_password, tokens).
4. Atomicity guarantee: records via db.add() + db.flush() within caller's transaction,
   NEVER calling db.commit().
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models.audit import AuditLog

# Sensitive keys to strip from audit snapshots
SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "hashed_password",
    "secret",
    "token",
    "access_token",
    "jwt_secret_key",
    "secret_key",
}


def serialize_audit_data(obj: Any) -> Any:
    """Recursively serialize data ensuring Decimals become exact strings, dates become ISO-8601,
    and sensitive keys are scrubbed. Never produces floats for Decimals.
    """
    if obj is None:
        return None
    if isinstance(obj, Decimal):
        # Exact string representation preserving precision, NEVER float
        return str(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, dict):
        return {
            str(k): serialize_audit_data(v)
            for k, v in obj.items()
            if str(k).lower() not in SENSITIVE_KEYS
        }
    if isinstance(obj, (list, tuple, set)):
        return [serialize_audit_data(item) for item in obj]
    if hasattr(obj, "__table__"):  # SQLAlchemy model instance
        return model_to_audit_dict(obj)
    return obj


def model_to_audit_dict(instance: Any) -> dict[str, Any]:
    """Extract column values from an SQLAlchemy model instance (or dict) into a JSON-safe dict.

    - Excludes sensitive fields like password_hash / hashed_password.
    - Converts Decimals to exact fixed-point strings.
    - Converts datetimes to ISO-8601 strings.
    - Converts Enums to their scalar value.
    """
    if instance is None:
        return {}

    if isinstance(instance, dict):
        return serialize_audit_data(instance)

    result: dict[str, Any] = {}
    try:
        insp = inspect(instance)
        for attr in insp.mapper.column_attrs:
            key = attr.key
            if key.lower() in SENSITIVE_KEYS:
                continue
            val = getattr(instance, key, None)
            result[key] = serialize_audit_data(val)
    except Exception:
        # Fallback if object is not an inspectable SQLAlchemy instance
        if hasattr(instance, "__dict__"):
            for k, v in instance.__dict__.items():
                if k.startswith("_") or k.lower() in SENSITIVE_KEYS:
                    continue
                result[k] = serialize_audit_data(v)
    return result


def record_audit_event(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    user_id: uuid.UUID | str | None = None,
    role: str | None = None,
    before_data: Any | None = None,
    after_data: Any | None = None,
    before_json: Any | None = None,
    after_json: Any | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Record an immutable audit log entry inside the caller's active database transaction.

    ATOMICITY CONTRACT:
    - Calls `db.add()` and `db.flush()`.
    - NEVER calls `db.commit()`!
    - If the caller's business transaction fails or rolls back, this audit entry
      rolls back atomically with zero orphaned records.
    """
    # Normalize before / after arguments (accept either *_data or *_json)
    raw_before = before_json if before_json is not None else before_data
    raw_after = after_json if after_json is not None else after_data

    serialized_before = serialize_audit_data(raw_before)
    serialized_after = serialize_audit_data(raw_after)

    # Coerce user_id to UUID if string
    uid: uuid.UUID | None = None
    if user_id is not None:
        if isinstance(user_id, uuid.UUID):
            uid = user_id
        else:
            try:
                uid = uuid.UUID(str(user_id))
            except (ValueError, TypeError):
                uid = None

    audit_entry = AuditLog(
        user_id=uid,
        role=role,
        action=action.upper(),
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before_data=serialized_before,
        after_data=serialized_after,
        ip_address=ip_address,
    )

    db.add(audit_entry)
    db.flush()
    return audit_entry
