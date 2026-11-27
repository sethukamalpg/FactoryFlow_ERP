import os
import firebase_admin
from firebase_admin import credentials, auth
from fastapi import Header, HTTPException

PROJECT_ID = os.environ["FIREBASE_PROJECT_ID"]

if not firebase_admin._apps:
    cred = credentials.ApplicationDefault()
    firebase_admin.initialize_app(
        cred,
        {"projectId": PROJECT_ID}
    )

def verify_firebase_token(
    authorization: str | None = Header(default=None)
):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing Firebase authentication token"
        )

    token = authorization.split(" ", 1)[1]

    try:
        decoded = auth.verify_id_token(token, check_revoked=True)
        return decoded
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Firebase token"
        )