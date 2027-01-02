"""
Auth security primitives: password hashing, JWT tokens, and the
get_current_user dependency used to protect routes.
"""

import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWTError as JWTError
from passlib.hash import bcrypt

from app.auth.audit import security_event
from app.database import get_users_table

# --- Configuration -----------------------------------------------------
# There is no fallback: whoever knows the secret can sign a token for any user, admins included,
# and a default written here is known to everybody who can read the repo.
MIN_SECRET_CHARS = 32
PLACEHOLDERS = ("change-me", "replace-with", "placeholder")


def load_secret() -> str:
    secret = os.environ.get("JWT_SECRET_KEY", "")
    if len(secret) < MIN_SECRET_CHARS or any(word in secret.lower() for word in PLACEHOLDERS):
        raise RuntimeError(
            f"JWT_SECRET_KEY must be a random value of at least {MIN_SECRET_CHARS} characters. Create one with: "
            'python -c "import secrets; print(secrets.token_hex(32))"'
        )
    return secret


JWT_SECRET_KEY = load_secret()
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
RESET_TOKEN_EXPIRE_MINUTES = int(os.environ.get("RESET_TOKEN_EXPIRE_MINUTES", "30"))

# Used purely to register the Bearer auth scheme in OpenAPI (so Swagger
# shows the Authorize button) and to extract the token from the
# Authorization header. Login itself is a plain JSON POST, not an
# OAuth2 form -- consistent with every other endpoint in this API.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


# --- Password hashing ----------------------------------------------------

def hash_password(plain_password: str) -> str:
    return bcrypt.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.verify(plain_password, hashed_password)


_NOBODY = bcrypt.hash(secrets.token_urlsafe(16))


def verify_nobody(plain_password: str) -> None:
    """Takes as long as a real check, so the response time doesn't tell which emails are registered."""
    bcrypt.verify(plain_password, _NOBODY)


# --- JWT tokens ------------------------------------------------------------

def create_access_token(user_id: int, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    """Raises JWTError on any invalid/expired/malformed token."""
    return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])


def create_reset_token(user_id: int) -> str:
    """A short-lived, single-purpose token for the password reset flow.
    Distinct 'type' claim from access tokens so one can never be used
    in place of the other. Carries a random 'jti' so this specific
    token (not just "any token issued around this time") can be
    marked used after a single successful reset."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "reset",
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "exp": now + timedelta(minutes=RESET_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def validate_reset_token(token: str, user: dict) -> Optional[str]:
    """Returns the token's jti if it's a valid, not-yet-used reset
    token for this user; otherwise None.

    A JWT exp claim alone can't be invalidated after a single use, so
    this also checks the token's unique jti against the user's
    last_used_reset_jti -- once a specific token has been used to
    reset the password, that exact jti is recorded, and any later
    attempt to reuse the same token is rejected. (Comparing timestamps
    instead of an explicit per-token id was tried first, but a JWT's
    iat is truncated to whole seconds while stored timestamps carry
    microseconds, which caused incorrect rejections/acceptances for
    tokens issued or reused within the same second -- an explicit jti
    has no such ambiguity.)
    """
    try:
        payload = decode_token(token)
    except JWTError:
        return None

    if payload.get("type") != "reset":
        return None

    user_id_raw = payload.get("sub")
    if user_id_raw is None:
        return None

    try:
        user_id = int(user_id_raw)
    except (TypeError, ValueError):
        return None

    if user_id != user.get("id"):
        return None

    jti = payload.get("jti")
    if not jti:
        return None

    if jti == user.get("last_used_reset_jti"):
        return None

    if issued_before_password_change(payload, user):  # an older link, when a newer one was already used
        return None

    return jti


# --- get_current_user dependency --------------------------------------------

def issued_before_password_change(payload: dict, user: dict) -> bool:
    """A new password ends the sessions opened with the old one. `iat` has whole seconds, so the stored
    time is rounded down: a token from that same second is still accepted."""
    changed_at = user.get("password_changed_at")
    if not changed_at:
        return False
    return int(payload.get("iat", 0)) < int(datetime.fromisoformat(changed_at).timestamp())


def _authenticate(token: Optional[str]) -> tuple[Optional[dict], str]:
    """The user of an access token or, if it isn't good, None and why."""
    if not token:
        return None, "no_token"
    try:
        payload = decode_token(token)
    except JWTError as exc:
        return None, type(exc).__name__
    if payload.get("type") != "access":
        return None, "wrong_token_type"
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        return None, "bad_subject"

    user = get_users_table().get(doc_id=user_id)
    if user is None:
        return None, "unknown_user"
    if not user.get("is_active", True):
        return None, "inactive_user"
    if issued_before_password_change(payload, user):
        return None, "password_changed"
    return {**user, "id": user_id}, ""


def user_from_token(token: Optional[str], request: Optional[Request] = None) -> dict:
    user, reason = _authenticate(token)
    if user is None:
        if reason not in ("no_token", "ExpiredSignatureError"):  # those two are everyday traffic
            security_event("token_rejected", request, reason=reason)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user(request: Request, token: Optional[str] = Depends(oauth2_scheme)) -> dict:
    return user_from_token(token, request)


def require_admin(request: Request, user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        security_event("access_denied", request, user_id=user["id"], needs="admin")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an administrator can do this.")
    return user
