"""
/auth endpoints: login, me, and the password reset/change flows.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import rate_limit
from app.auth.audit import client_ip, security_event
from app.auth.email import send_reset_email
from app.auth.models import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    ResetPasswordRequest,
    TokenResponse,
)
from app.auth.security import (
    JWTError,
    create_access_token,
    create_reset_token,
    decode_token,
    get_current_user,
    hash_password,
    validate_reset_token,
    verify_nobody,
    verify_password,
)
from app.profiles import service as profiles_service
from app.users import service as users_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, request: Request):
    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password.",
    )

    address = client_ip(request)
    account = f"{address}|{users_service.normalise_email(payload.email)}"
    rate_limit.login_account.check(account, request)
    rate_limit.login_address.check(address, request)

    user = users_service.get_user_by_email(payload.email)
    if user is None:
        verify_nobody(payload.password)
    if user is None or not verify_password(payload.password, user["hashed_password"]):
        rate_limit.login_account.hit(account)
        rate_limit.login_address.hit(address)
        security_event("login_failed", request, user_id=user["id"] if user else None)
        raise invalid_credentials

    rate_limit.login_account.forget(account)
    if not user.get("is_active", True):
        security_event("login_inactive_account", request, user_id=user["id"])
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account is inactive. An administrator has to activate it.",
        )

    security_event("login_succeeded", request, level=logging.INFO, user_id=user["id"])
    token = create_access_token(user_id=user["id"], role=user["role"])
    return TokenResponse(access_token=token)


@router.get("/me", response_model=MeResponse)
async def read_current_user(current_user: dict = Depends(get_current_user)):
    profile = profiles_service.get_profile_by_user_id(current_user["id"])
    return MeResponse(
        id=current_user["id"],
        email=current_user["email"],
        role=current_user["role"],
        profile=profile,
    )


@router.post("/forgot-password", dependencies=[Depends(rate_limit.limited(rate_limit.password_reset))])
async def forgot_password(payload: ForgotPasswordRequest):
    # Always returns the same response regardless of whether the email
    # exists -- an attacker must not be able to use this endpoint to
    # discover which addresses are registered.
    user = users_service.get_user_by_email(payload.email)
    if user is not None:
        token = create_reset_token(user["id"])
        try:
            send_reset_email(user["email"], token)
        except Exception as exc:
            # Never let a send failure change the response or leak
            # anything to the client -- still always 200.
            #
            # M1: logger.exception() logs the exception'''s own message
            # plus a full traceback. Many email-provider SDKs embed the
            # recipient address directly in their failure message (e.g.
            # "could not deliver to user@example.com"), which would
            # write a real registered user'''s email address to server
            # logs from a completely unauthenticated endpoint. Logging
            # only the user id and the exception type is enough to
            # investigate a delivery problem without that leak.
            logger.error(
                "Failed to send password reset email for user_id=%s (%s)",
                user["id"],
                type(exc).__name__,
            )

    return {"message": "If that address is registered, a reset link has been sent."}


@router.post("/reset-password", dependencies=[Depends(rate_limit.limited(rate_limit.password_reset))])
async def reset_password(payload: ResetPasswordRequest, request: Request):
    invalid_token = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid or expired token.",
    )

    try:
        raw_payload = decode_token(payload.token)
    except JWTError:
        raise invalid_token

    try:
        user_id = int(raw_payload.get("sub"))
    except (TypeError, ValueError):
        raise invalid_token

    user = users_service.get_user_by_id(user_id)
    if user is None:
        raise invalid_token

    jti = validate_reset_token(payload.token, user)
    if jti is None:
        raise invalid_token

    new_hashed = hash_password(payload.new_password)
    users_service.bump_password_changed_at(user_id, new_hashed, used_reset_jti=jti)
    security_event("password_reset", request, level=logging.INFO, user_id=user_id)

    return {"message": "Password has been reset successfully."}


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    if not verify_password(payload.current_password, current_user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    new_hashed = hash_password(payload.new_password)
    users_service.bump_password_changed_at(current_user["id"], new_hashed)
    security_event("password_changed", request, level=logging.INFO, user_id=current_user["id"])

    # Every older session has just ended, this one included: it continues with a new token.
    token = create_access_token(user_id=current_user["id"], role=current_user["role"])
    return {"message": "Password changed successfully.", "access_token": token}
