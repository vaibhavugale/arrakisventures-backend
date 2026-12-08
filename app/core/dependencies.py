import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.security import decode_access_token
from app.enums.marketplace import UserRole
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)

ALLOWED_PRODUCT_MANAGER_ROLES: frozenset[UserRole] = frozenset(
    {UserRole.SELLER, UserRole.SUPER_ADMIN}
)


def _unauthorized_error(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _resolve_user_from_credentials(
    credentials: HTTPAuthorizationCredentials,
    session: AsyncSession,
) -> User:
    if credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized_error("Invalid authentication scheme.")

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(payload["sub"]))
    except (InvalidTokenError, ValueError, KeyError) as exc:
        raise _unauthorized_error("Invalid or expired authentication token.") from exc

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized_error("Authenticated user account is inactive or missing.")

    return user


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    """Return the authenticated active user if a Bearer token is provided, else None."""
    if credentials is None:
        return None
    return await _resolve_user_from_credentials(credentials, session)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    """Require and return the authenticated active user."""
    if credentials is None:
        raise _unauthorized_error("Authentication credentials were not provided.")
    return await _resolve_user_from_credentials(credentials, session)


async def require_product_manager(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user is a SELLER or SUPER_ADMIN."""
    if current_user.role not in ALLOWED_PRODUCT_MANAGER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to manage products.",
        )
    return current_user


async def require_super_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user is a SUPER_ADMIN."""
    if current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super administrator permissions are required.",
        )
    return current_user


async def require_buyer(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user has the BUYER role."""
    if current_user.role != UserRole.BUYER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only BUYER accounts can perform this action.",
        )
    return current_user

