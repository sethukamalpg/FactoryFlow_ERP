"""
Idempotency Service for FactoryFlow ERP.

Guarantees:
1. Replays cached responses on matching client_uuid + identical payload hash.
2. Rejects mutated payloads with HTTP 409 Conflict.
3. Safe offline salesman order sync deduplication.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import IdempotencyKey
from app.services.audit_service import serialize_audit_data


def compute_request_hash(payload: Any) -> str:
    """Compute deterministic SHA-256 hash of a request payload."""
    if payload is None:
        raw_bytes = b""
    elif isinstance(payload, bytes):
        raw_bytes = payload
    elif isinstance(payload, str):
        raw_bytes = payload.encode("utf-8")
    else:
        # Normalize with Decimal-safe serialization and sorted keys
        normalized = serialize_audit_data(payload)
        raw_bytes = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")

    return hashlib.sha256(raw_bytes).hexdigest()


class IdempotencyCheckResult:
    """Container for idempotency evaluation."""
    def __init__(
        self,
        *,
        is_replayed: bool,
        key_record: IdempotencyKey,
        cached_status: int | None = None,
        cached_body: Any | None = None,
    ):
        self.is_replayed = is_replayed
        self.key_record = key_record
        self.cached_status = cached_status
        self.cached_body = cached_body


def check_idempotency(
    db: Session,
    *,
    client_uuid: str,
    endpoint: str,
    payload: Any = None,
    user_id: uuid.UUID | str | None = None,
) -> IdempotencyCheckResult:
    """Check idempotency key state.

    - If client_uuid exists:
        - If request_hash differs: raises HTTP 409 Conflict.
        - If request_hash matches and response_status exists: returns replayed cached response.
    - If client_uuid does not exist: creates a pending IdempotencyKey record and flushes.
    """
    if not client_uuid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency key / client_uuid must not be empty.",
        )

    req_hash = compute_request_hash(payload)

    stmt = select(IdempotencyKey).where(IdempotencyKey.client_uuid == str(client_uuid))
    existing = db.scalars(stmt).first()

    if existing is not None:
        # If payload was supplied and doesn't match the original request hash -> 409 Conflict
        if existing.request_hash and existing.request_hash != req_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Idempotency conflict: key '{client_uuid}' was previously submitted "
                    "with a different request payload."
                ),
            )

        # Check if already completed with cached response
        if existing.response_status is not None:
            parsed_body = None
            if existing.response_body:
                try:
                    parsed_body = json.loads(existing.response_body)
                except Exception:
                    parsed_body = existing.response_body

            return IdempotencyCheckResult(
                is_replayed=True,
                key_record=existing,
                cached_status=existing.response_status,
                cached_body=parsed_body,
            )

        # Pending key exists with same hash
        return IdempotencyCheckResult(
            is_replayed=False,
            key_record=existing,
        )

    # First time seeing this key: create record
    uid: uuid.UUID | None = None
    if user_id is not None:
        if isinstance(user_id, uuid.UUID):
            uid = user_id
        else:
            try:
                uid = uuid.UUID(str(user_id))
            except (ValueError, TypeError):
                uid = None

    new_key = IdempotencyKey(
        client_uuid=str(client_uuid),
        endpoint=endpoint,
        request_hash=req_hash,
        created_by=uid,
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(new_key)
    db.flush()

    return IdempotencyCheckResult(
        is_replayed=False,
        key_record=new_key,
    )


def store_idempotency_response(
    db: Session,
    *,
    client_uuid: str,
    response_status: int,
    response_body: Any = None,
) -> IdempotencyKey:
    """Store the completed HTTP response for an idempotency key."""
    stmt = select(IdempotencyKey).where(IdempotencyKey.client_uuid == str(client_uuid))
    key_record = db.scalars(stmt).first()

    if key_record is None:
        raise ValueError(f"Idempotency key '{client_uuid}' not found.")

    body_str: str | None = None
    if response_body is not None:
        if isinstance(response_body, str):
            body_str = response_body
        else:
            normalized = serialize_audit_data(response_body)
            body_str = json.dumps(normalized)

    key_record.response_status = response_status
    key_record.response_body = body_str
    db.flush()
    return key_record
