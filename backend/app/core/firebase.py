"""Firebase Admin / Google ID token verification without GCE metadata timeouts."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from app.core.config import settings

logger = logging.getLogger("factoryflow.firebase")

_firebase_admin_app_ready = False
_firebase_has_service_account = False
_google_request: Any = None


def _get_google_request() -> Any:
    global _google_request
    if _google_request is None:
        from google.auth.transport import requests as google_requests
        import requests
        session = requests.Session()
        _google_request = google_requests.Request(session=session)
    return _google_request


def init_firebase() -> bool:
    """Initialize Firebase verification safely and idempotently.

    - If FIREBASE_SERVICE_ACCOUNT_JSON is provided (path or JSON string),
      initialize Firebase Admin SDK using explicit Certificate credentials.
    - If only FIREBASE_PROJECT_ID is provided, avoid ApplicationDefault credential
      probing (which stalls 12s on GCP Compute Metadata server outside GCP) and verify
      RS256 Firebase ID tokens via google.oauth2.id_token.verify_firebase_token.
    """
    global _firebase_admin_app_ready, _firebase_has_service_account
    if _firebase_admin_app_ready:
        return True

    cred_json = settings.FIREBASE_SERVICE_ACCOUNT_JSON or os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
    project_id = settings.FIREBASE_PROJECT_ID or os.environ.get("FIREBASE_PROJECT_ID")

    if cred_json:
        try:
            import firebase_admin
            from firebase_admin import credentials

            if firebase_admin._apps:
                _firebase_admin_app_ready = True
                _firebase_has_service_account = True
                return True

            cred = None
            if os.path.exists(cred_json):
                cred = credentials.Certificate(cred_json)
            else:
                cred = credentials.Certificate(json.loads(cred_json))

            options = {"projectId": project_id} if project_id else None
            firebase_admin.initialize_app(cred, options=options)
            _firebase_admin_app_ready = True
            _firebase_has_service_account = True
            logger.info("Firebase Admin initialized with explicit service account credentials.")
            return True
        except Exception as e:
            logger.error("Failed to initialize Firebase Admin with service account: %s", e)

    if project_id:
        _firebase_admin_app_ready = True
        _firebase_has_service_account = False
        logger.info("Firebase token verification initialized using Project ID (%s) public key verification.", project_id)
        return True

    logger.info("Firebase Auth in standby (neither FIREBASE_PROJECT_ID nor FIREBASE_SERVICE_ACCOUNT_JSON configured).")
    return False


def verify_firebase_id_token(token: str) -> dict[str, Any] | None:
    """Verify an RS256 Firebase ID token and return claims or None on failure."""
    if not init_firebase():
        return None

    project_id = settings.FIREBASE_PROJECT_ID or os.environ.get("FIREBASE_PROJECT_ID")

    if _firebase_has_service_account:
        try:
            from firebase_admin import auth
            return auth.verify_id_token(token)
        except Exception as e:
            logger.debug("Firebase Admin token verification failed: %s", e)
            return None

    if project_id:
        try:
            from google.oauth2 import id_token as google_id_token
            claims = google_id_token.verify_firebase_token(
                token,
                _get_google_request(),
                audience=project_id,
            )
            if claims:
                # Normalize 'sub'/'user_id' -> 'uid' to match firebase_admin.auth claims
                if "uid" not in claims and ("user_id" in claims or "sub" in claims):
                    claims["uid"] = claims.get("user_id") or claims.get("sub")
            return claims
        except Exception as e:
            logger.debug("Google OAuth2 Firebase token verification failed: %s", e)
            return None

    return None
