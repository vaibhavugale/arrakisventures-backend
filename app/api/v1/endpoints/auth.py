from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    ResetPasswordBodyRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.schemas.user import UserRegisterRequest, UserResponse
from app.services.auth_service import AuthService
from app.services.email_service import EmailService

router = APIRouter()


def get_email_service() -> EmailService:
    """Provide the EmailService instance."""
    return EmailService()


def get_auth_service(
    email_service: EmailService = Depends(get_email_service),
) -> AuthService:
    """Provide the AuthService instance."""
    return AuthService(email_service=email_service)


def _extract_request_base_url(request: Request) -> str:
    """Resolve the caller's base URL from Origin, Referer, or request.base_url."""
    origin = request.headers.get("origin")
    if origin and origin.strip():
        return origin.strip().rstrip("/")

    referer = request.headers.get("referer")
    if referer and referer.strip():
        parsed = urlparse(referer.strip())
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"

    return str(request.base_url).rstrip("/")


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new buyer account",
    responses={
        409: {"description": "Email already registered"},
        422: {"description": "Validation error"},
    },
)
async def register(
    payload: UserRegisterRequest,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """Sign up a new BUYER user with name, email, and password."""
    return await service.register(session, payload)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate with email or user_id and password",
    responses={
        401: {"description": "Invalid credentials"},
        403: {"description": "Inactive user account"},
        422: {"description": "Validation error"},
    },
)
async def login(
    payload: LoginRequest,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Authenticate using email (or user_id) and password and return JWT tokens."""
    return await service.login(session, payload)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
    responses={
        401: {"description": "Invalid or expired refresh token"},
        422: {"description": "Validation error"},
    },
)
async def refresh_token(
    payload: RefreshTokenRequest,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Exchange a valid refresh token for a new access and refresh token pair."""
    return await service.refresh_access_token(session, payload)


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    summary="Request a password reset magic link",
    responses={
        422: {"description": "Validation error"},
        502: {"description": "SMTP delivery failure"},
        503: {"description": "SMTP not configured in production"},
    },
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Send a password reset magic link ({request_origin}/reset/{token}) via SMTP."""
    base_url = _extract_request_base_url(request)
    return await service.forgot_password(session, payload, base_url=base_url)


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="Reset password using magic link token in body",
    responses={
        400: {"description": "Invalid or expired password reset token"},
        422: {"description": "Validation error"},
    },
)
async def reset_password(
    payload: ResetPasswordRequest,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Verify a password reset token from the request body and update the password."""
    return await service.reset_password(
        session,
        token=payload.token,
        new_password=payload.new_password,
    )


@router.post(
    "/reset/{token}",
    response_model=MessageResponse,
    summary="Reset password using magic link token in path",
    responses={
        400: {"description": "Invalid or expired password reset token"},
        422: {"description": "Validation error"},
    },
)
async def reset_password_by_path(
    token: str,
    payload: ResetPasswordBodyRequest,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Verify a password reset token from the URL path and update the password."""
    return await service.reset_password(
        session,
        token=token,
        new_password=payload.new_password,
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current authenticated user",
    responses={
        401: {"description": "Authentication required"},
    },
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return the currently authenticated user's profile."""
    return UserResponse.model_validate(current_user)
