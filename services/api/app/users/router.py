"""
/users endpoints: registration (public) plus protected CRUD.

A new account can't log in until an admin activates it. Email, role and activation can only be changed by an
admin: RFP_APPROVERS gives permissions by email, so choosing your own email would be choosing your permissions.
The first admin is made from the server: `python -m app.users.make_admin <email>`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import rate_limit
from app.auth.audit import security_event
from app.auth.security import get_current_user, require_admin
from app.users import service as users_service
from app.users.models import Role, UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


def _require_self_or_admin(request: Request, current_user: dict, target_id: int):
    if current_user["id"] != target_id and current_user["role"] != Role.ADMIN.value:
        security_event("access_denied", request, user_id=current_user["id"], needs="self_or_admin")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to act on this user.",
        )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit.limited(rate_limit.registration))])
async def register_user(payload: UserCreate, request: Request):
    existing = users_service.get_user_by_email(payload.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists.",
        )
    user = users_service.create_user(payload)
    security_event("user_registered", request, level=logging.INFO, user_id=user["id"], active=user["is_active"])
    return user


@router.get("", response_model=list[UserOut])
async def list_users(admin: dict = Depends(require_admin)):
    return users_service.list_users()


@router.get("/{user_id}", response_model=UserOut)
async def get_user(user_id: int, request: Request, current_user: dict = Depends(get_current_user)):
    _require_self_or_admin(request, current_user, user_id)
    user = users_service.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


@router.put("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    payload: UserUpdate,
    request: Request,
    admin: dict = Depends(require_admin),
):
    if users_service.get_user_by_id(user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if payload.email is not None:
        owner = users_service.get_user_by_email(payload.email)
        if owner is not None and owner["id"] != user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user with this email already exists.",
            )

    updated = users_service.update_user(
        user_id, email=payload.email, role=payload.role, is_active=payload.is_active
    )
    security_event("user_updated", request, level=logging.INFO, user_id=user_id, by=admin["id"],
                   changed=sorted(payload.model_dump(exclude_none=True)))
    return updated


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: int, request: Request, current_user: dict = Depends(get_current_user)):
    existing = users_service.get_user_by_id(user_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    _require_self_or_admin(request, current_user, user_id)

    users_service.delete_user(user_id)
    security_event("user_deleted", request, level=logging.INFO, user_id=user_id, by=current_user["id"])
    return None
