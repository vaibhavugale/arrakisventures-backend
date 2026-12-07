import math
import uuid

from fastapi import HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.security import hash_password
from app.enums.marketplace import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import (
    UserAdminUpdate,
    UserListResponse,
    UserProfileUpdate,
    UserResponse,
)


class UserService:
    """Business logic for user profile management and admin user operations."""

    def __init__(self, repository: UserRepository | None = None) -> None:
        self._repository = repository or UserRepository()

    async def get_profile(self, current_user: User) -> UserResponse:
        """Return the authenticated user's profile."""
        return UserResponse.model_validate(current_user)

    async def update_profile(
        self,
        session: AsyncSession,
        current_user: User,
        payload: UserProfileUpdate,
    ) -> UserResponse:
        """Update the authenticated user's name and/or password."""
        if payload.name is not None:
            current_user.name = payload.name
        if payload.password is not None:
            current_user.password_hash = hash_password(payload.password)

        updated = await self._repository.update_user(session, current_user)
        return UserResponse.model_validate(updated)

    async def list_users(
        self,
        session: AsyncSession,
        current_user: User,
        *,
        page: int,
        page_size: int,
        search: str | None,
        role: UserRole | None,
        is_active: bool | None,
    ) -> UserListResponse:
        """Return paginated users (Admin only)."""
        self._require_admin(current_user)
        items, total = await self._repository.list_users(
            session,
            page=page,
            page_size=page_size,
            search=search,
            role=role,
            is_active=is_active,
        )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return UserListResponse(
            items=[UserResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def get_user_by_id(
        self,
        session: AsyncSession,
        current_user: User,
        user_id: uuid.UUID,
    ) -> UserResponse:
        """Return a user by ID for the user themselves or an administrator."""
        if current_user.role != UserRole.SUPER_ADMIN and current_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view this user.",
            )

        user = await self._repository.get_by_id(session, user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found.",
            )
        return UserResponse.model_validate(user)

    async def admin_update_user(
        self,
        session: AsyncSession,
        current_user: User,
        user_id: uuid.UUID,
        payload: UserAdminUpdate,
    ) -> UserResponse:
        """Update user name, role, or active status (Admin only)."""
        self._require_admin(current_user)
        user = await self._repository.get_by_id(session, user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found.",
            )

        if user.id == current_user.id:
            if payload.is_active is False:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Administrators cannot deactivate their own account.",
                )
            if payload.role is not None and payload.role != UserRole.SUPER_ADMIN:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Administrators cannot demote their own role.",
                )

        if payload.name is not None:
            user.name = payload.name
        if payload.role is not None:
            user.role = payload.role
        if payload.is_active is not None:
            user.is_active = payload.is_active

        updated = await self._repository.update_user(session, user)
        return UserResponse.model_validate(updated)

    @staticmethod
    def _require_admin(current_user: User) -> None:
        if current_user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super administrator permissions are required.",
            )

