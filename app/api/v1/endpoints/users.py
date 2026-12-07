import uuid

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import get_current_user, require_super_admin
from app.enums.marketplace import UserRole
from app.models.user import User
from app.schemas.user import (
    UserAdminUpdate,
    UserListResponse,
    UserProfileUpdate,
    UserResponse,
)
from app.services.user_service import UserService

router = APIRouter()


def get_user_service() -> UserService:
    """Provide the UserService instance."""
    return UserService()


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current user's profile",
    responses={401: {"description": "Authentication required"}},
)
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    """Return the authenticated user's profile."""
    return await service.get_profile(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update current user's profile",
    responses={
        401: {"description": "Authentication required"},
        422: {"description": "Validation error"},
    },
)
async def update_my_profile(
    payload: UserProfileUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    """Update the authenticated user's name and/or password."""
    return await service.update_profile(session, current_user, payload)


@router.get(
    "",
    response_model=UserListResponse,
    summary="List users (Admin only)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Administrator permissions required"},
    },
)
async def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=150),
    role: UserRole | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_super_admin),
    service: UserService = Depends(get_user_service),
) -> UserListResponse:
    """List users with pagination and filtering (Admin only)."""
    return await service.list_users(
        session,
        current_user,
        page=page,
        page_size=page_size,
        search=search,
        role=role,
        is_active=is_active,
    )


@router.get(
    "/{user_id}",
    response_model=UserResponse,
    summary="Get user by ID (self or Admin)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "User not found"},
    },
)
async def get_user_by_id(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    """Retrieve a user profile if self or administrator."""
    return await service.get_user_by_id(session, current_user, user_id)


@router.patch(
    "/{user_id}",
    response_model=UserResponse,
    summary="Update user role or active status (Admin only)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Administrator permissions required"},
        404: {"description": "User not found"},
        422: {"description": "Validation error"},
    },
)
async def admin_update_user(
    user_id: uuid.UUID,
    payload: UserAdminUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_super_admin),
    service: UserService = Depends(get_user_service),
) -> UserResponse:
    """Update a user's name, role, or active flag (Admin only)."""
    return await service.admin_update_user(session, current_user, user_id, payload)

