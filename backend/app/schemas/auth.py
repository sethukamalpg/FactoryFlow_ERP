"""Pydantic v2 schemas for auth endpoints."""
from __future__ import annotations

import uuid
from pydantic import BaseModel, field_validator


class LoginRequest(BaseModel):
    username: str  # accepts username OR email
    password: str


class FirebaseLoginRequest(BaseModel):
    email: str
    id_token: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    full_name: str


class UserMeResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str
    role: str
    is_active: bool

    model_config = {"from_attributes": True}


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    full_name: str
    role: str


class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str
    role: str
    is_active: bool

    model_config = {"from_attributes": True}

