import uuid

from sqlalchemy import func, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import UserRole
from app.models.base import utc_now
from app.models.user import User


def _escape_ilike(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class UserRepository:
    """Database access layer for User persistence and queries."""

    async def get_by_id(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
    ) -> User | None:
        """Fetch a user by primary key."""
        return await session.get(User, user_id)

    async def get_by_email(
        self,
        session: AsyncSession,
        email: str,
    ) -> User | None:
        """Fetch a user by normalized email address."""
        statement = select(User).where(func.lower(User.email) == email.strip().lower())
        return (await session.exec(statement)).first()

    async def create_user(
        self,
        session: AsyncSession,
        user: User,
    ) -> User:
        """Persist a new user inside a transaction."""
        try:
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user
        except Exception:
            await session.rollback()
            raise

    async def update_user(
        self,
        session: AsyncSession,
        user: User,
    ) -> User:
        """Persist updates to an existing user."""
        try:
            user.updated_at = utc_now()
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user
        except Exception:
            await session.rollback()
            raise

    async def list_users(
        self,
        session: AsyncSession,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
        role: UserRole | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[User], int]:
        """List users with optional search, role, active filters, and pagination."""
        conditions: list[object] = []

        if search:
            pattern = f"%{_escape_ilike(search.strip())}%"
            conditions.append(
                or_(
                    User.name.ilike(pattern, escape="\\"),
                    User.email.ilike(pattern, escape="\\"),
                )
            )
        if role is not None:
            conditions.append(User.role == role)
        if is_active is not None:
            conditions.append(User.is_active.is_(is_active))  # type: ignore[attr-defined]

        count_stmt = select(func.count(User.id)).where(*conditions)  # type: ignore[arg-type]
        total = int((await session.exec(count_stmt)).one())

        offset = (page - 1) * page_size
        items_stmt = (
            select(User)
            .where(*conditions)  # type: ignore[arg-type]
            .order_by(User.created_at.desc(), User.id.desc())
            .offset(offset)
            .limit(page_size)
        )
        items = list((await session.exec(items_stmt)).all())
        return items, total

