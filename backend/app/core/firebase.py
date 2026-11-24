"""Firebase Admin initialization and token verification."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from fastapi import HTTPException, status
from app.core.config import settings

logger = logging.getLogger("factoryflow.firebase")

_firebase_initialized = False


def init_firebase() -> bool:
    """Initialize Firebase Admin app safely and idempotently."""
    global _firebase_initialized
    if _firebase_initialized:
        return True

    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        logger.warning("firebase_admin package not installed.")
        return False

    if firebase_admin._apps:
        _firebase_initialized = True
        return True

    cred = None
    cred_json = settings.FIREBASE_SERVICE_ACCOUNT_JSON or os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
    project_id = settings.FIREBASE_PROJECT_ID or os.environ.get("FIREBASE_PROJECT_ID")

    if cred_json:
        if os.path.exists(cred_json):
            try:
                cred = credentials.Certificate(cred_json)
            except Exception as e:
                logger.error(f"Failed to load service account file '{cred_json}': {e}")
        else:
            try:
                data = json.loads(cred_json)
                cred = credentials.Certificate(data)
            except Exception as e:
                logger.error(f"Failed to parse FIREBASE_SERVICE_ACCOUNT_JSON inline content: {e}")

    options: dict[str, Any] = {}
    if project_id:
        options["projectId"] = project_id

    try:
        if cred:
            firebase_admin.initialize_app(cred, options=options if options else None)
            _firebase_initialized = True
            logger.info("Firebase Admin initialized with service account credentials.")
            return True
        elif project_id:
            firebase_admin.initialize_app(options=options)
            _firebase_initialized = True
            logger.info("Firebase Admin initialized with project ID: %s", project_id)
            return True
        else:
            # Attempt default application credentials
            try:
                firebase_admin.initialize_app()
                _firebase_initialized = True
                logger.info("Firebase Admin initialized with default credentials.")
                return True
            except Exception as e:
                logger.info("Firebase Admin running in standby (no service credentials configured yet: %s)", e)
                return False
    except Exception as e:
        logger.warning("Could not initialize Firebase Admin: %s", e)
        return False


def verify_firebase_id_token(token: str) -> dict[str, Any] | None:
    """Verify a Firebase ID token.
    
    Returns decoded claims dictionary on success.
    Returns None if verification fails or Firebase is not configured.
    """
    if not init_firebase():
        return None

    try:
        from firebase_admin import auth
        claims = auth.verify_id_token(token)
        return claims
    except Exception as e:
        logger.debug("Firebase token verification failed: %s", e)
        return None
