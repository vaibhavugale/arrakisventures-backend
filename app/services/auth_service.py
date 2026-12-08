import uuid

from fastapi import HTTPException, status
from jwt import InvalidTokenError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    create_refresh_token,
    decode_password_reset_token,
    decode_refresh_token,
    hash_password,
    password_hash_fingerprint,
    verify_password,
)
from app.enums.marketplace import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    TokenResponse,
)
from app.schemas.user import UserRegisterRequest, UserResponse
from app.services.email_service import EmailService


class AuthService:
    """Authentication business logic for sign-up, login, refresh, and password reset."""

    def __init__(
        self,
        user_repository: UserRepository | None = None,
        email_service: EmailService | None = None,
    ) -> None:
        self._user_repo = user_repository or UserRepository()
        self._email_service = email_service or EmailService()

    async def register(
        self,
        session: AsyncSession,
        payload: UserRegisterRequest,
    ) -> tuple[AuthResponse, str]:
        """Register a new BUYER user and return AuthResponse + refresh token."""
        existing = await self._user_repo.get_by_email(session, str(payload.email))
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        user = User(
            name=payload.name,
            email=str(payload.email),
            password_hash=hash_password(payload.password),
            role=UserRole.BUYER,
            is_active=True,
        )
        created = await self._user_repo.create_user(session, user)
        tokens, refresh_token = self._build_token_pair(created)
        return (
            AuthResponse(
                user=UserResponse.model_validate(created),
                **tokens.model_dump(),
            ),
            refresh_token,
        )

    async def login(
        self,
        session: AsyncSession,
        payload: LoginRequest,
    ) -> tuple[TokenResponse, str]:
        """Authenticate a user and return access TokenResponse + refresh token."""
        user: User | None = None
        if payload.email is not None:
            user = await self._user_repo.get_by_email(session, str(payload.email))
        elif payload.user_id is not None:
            user = await self._user_repo.get_by_id(session, payload.user_id)

        if user is None or not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive.",
            )

        return self._build_token_pair(user)

    async def refresh_access_token(
        self,
        session: AsyncSession,
        refresh_token: str | None,
    ) -> tuple[TokenResponse, str]:
        """Verify a refresh token cookie and issue a new access + refresh token pair."""
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token cookie is missing.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            claims = decode_refresh_token(refresh_token)
            user_id = uuid.UUID(str(claims["sub"]))
        except (InvalidTokenError, ValueError, KeyError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        user = await self._user_repo.get_by_id(session, user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user account is inactive or missing.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        return self._build_token_pair(user)

    async def forgot_password(
        self,
        session: AsyncSession,
        payload: ForgotPasswordRequest,
        *,
        base_url: str,
    ) -> MessageResponse:
        """Send a password reset magic link if an active user exists for the email."""
        user = await self._user_repo.get_by_email(session, str(payload.email))
        if user is not None and user.is_active:
            token = create_password_reset_token(user.id, user.password_hash)
            reset_url = f"{base_url.rstrip('/')}/reset/{token}"
            await self._email_service.send_password_reset_email(
                to_email=user.email,
                user_name=user.name,
                reset_url=reset_url,
            )

        return MessageResponse(
            message="If an account with that email exists, a password reset link has been sent."
        )

    async def reset_password(
        self,
        session: AsyncSession,
        *,
        token: str,
        new_password: str,
    ) -> MessageResponse:
        """Verify a one-time password reset token and update the user's password."""
        invalid_exc = HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )
        try:
            claims = decode_password_reset_token(token)
            user_id = uuid.UUID(str(claims["sub"]))
            token_fp = str(claims["pwd_fp"])
        except (InvalidTokenError, ValueError, KeyError) as exc:
            raise invalid_exc from exc

        user = await self._user_repo.get_by_id(session, user_id)
        if user is None or not user.is_active:
            raise invalid_exc

        if password_hash_fingerprint(user.password_hash) != token_fp:
            raise invalid_exc

        user.password_hash = hash_password(new_password)
        await self._user_repo.update_user(session, user)
        return MessageResponse(message="Password has been reset successfully.")

    @staticmethod
    def _build_token_pair(user: User) -> tuple[TokenResponse, str]:
        access_token = create_access_token(user.id, user.role.value)
        refresh_token = create_refresh_token(user.id, user.role.value)
        return (
            TokenResponse(
                access_token=access_token,
                expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            ),
            refresh_token,
        )
