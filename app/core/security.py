from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any
import uuid

import bcrypt
import jwt
from jwt import InvalidTokenError

from app.core.config import settings


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def create_access_token(
    subject: uuid.UUID | str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token for an authenticated user."""
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def create_refresh_token(
    subject: uuid.UUID | str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT refresh token used to mint new access tokens."""
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": role,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(
        payload,
        settings.JWT_REFRESH_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def _decode_token(
    token: str,
    *,
    secret_key: str,
    expected_type: str,
) -> dict[str, Any]:
    payload = jwt.decode(
        token,
        secret_key,
        algorithms=[settings.JWT_ALGORITHM],
    )
    if not isinstance(payload, dict) or "sub" not in payload:
        raise InvalidTokenError("Token payload is missing subject.")
    if payload.get("type") != expected_type:
        raise InvalidTokenError(f"Expected {expected_type} token.")
    return payload


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT access token, raising InvalidTokenError on failure."""
    return _decode_token(
        token,
        secret_key=settings.JWT_SECRET_KEY,
        expected_type="access",
    )


def decode_refresh_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT refresh token, raising InvalidTokenError on failure."""
    return _decode_token(
        token,
        secret_key=settings.JWT_REFRESH_SECRET_KEY,
        expected_type="refresh",
    )


def password_hash_fingerprint(password_hash: str) -> str:
    """Return a short hash fingerprint to invalidate reset tokens after password change."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def create_password_reset_token(
    subject: uuid.UUID | str,
    password_hash: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived one-time JWT for password reset magic links."""
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "pwd_fp": password_hash_fingerprint(password_hash),
        "type": "password_reset",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_password_reset_token(token: str) -> dict[str, Any]:
    """Decode and verify a password reset JWT, raising InvalidTokenError on failure."""
    payload = _decode_token(
        token,
        secret_key=settings.JWT_SECRET_KEY,
        expected_type="password_reset",
    )
    if "pwd_fp" not in payload:
        raise InvalidTokenError("Password reset token is missing fingerprint.")
    return payload
