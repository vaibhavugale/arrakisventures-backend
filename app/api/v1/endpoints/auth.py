from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    ResetPasswordBodyRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.schemas.user import UserRegisterRequest, UserResponse
from app.services.auth_service import AuthService
from app.services.email_service import EmailService

router = APIRouter()

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def get_email_service() -> EmailService:
    """Provide the EmailService instance."""
    return EmailService()


def get_auth_service(
    email_service: EmailService = Depends(get_email_service),
) -> AuthService:
    """Provide the AuthService instance."""
    return AuthService(email_service=email_service)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.ENVIRONMENT == "production",
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        path=REFRESH_COOKIE_PATH,
    )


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
    response: Response,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """Sign up a new BUYER user, set refresh_token cookie, and return access_token."""
    auth_response, refresh_token = await service.register(session, payload)
    _set_refresh_cookie(response, refresh_token)
    return auth_response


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
    response: Response,
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Authenticate, set HttpOnly refresh_token cookie, and return access_token."""
    token_response, refresh_token = await service.login(session, payload)
    _set_refresh_cookie(response, refresh_token)
    return token_response


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token using HttpOnly refresh_token cookie",
    responses={
        401: {"description": "Missing, invalid, or expired refresh token cookie"},
    },
)
async def refresh_token(
    response: Response,
    refresh_token_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    session: AsyncSession = Depends(get_session),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Rotate refresh_token cookie and return a new access_token."""
    token_response, new_refresh_token = await service.refresh_access_token(
        session,
        refresh_token_cookie,
    )
    _set_refresh_cookie(response, new_refresh_token)
    return token_response


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Log out and clear refresh_token cookie",
)
async def logout(response: Response) -> MessageResponse:
    """Clear the HttpOnly refresh_token cookie."""
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH)
    return MessageResponse(message="Logged out successfully.")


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
    """Send a password reset magic link ({request_base_url}/reset/{token}) via SMTP."""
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
