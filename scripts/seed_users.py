import asyncio

from app.core.database import async_session_factory, dispose_engine
from app.core.security import hash_password
from app.enums.marketplace import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository

SEED_USERS = [
    ("Super Admin", "superadmin@arrakisventures.com", "SuperAdmin@123", UserRole.SUPER_ADMIN),
    ("Buyer One", "buyer1@arrakisventures.com", "Buyer@123", UserRole.BUYER),
    ("Buyer Two", "buyer2@arrakisventures.com", "Buyer@123", UserRole.BUYER),
    ("Seller One", "seller1@arrakisventures.com", "Seller@123", UserRole.SELLER),
    ("Seller Two", "seller2@arrakisventures.com", "Seller@123", UserRole.SELLER),
]


async def seed_users() -> None:
    """Idempotently seed 1 SUPER_ADMIN, 2 BUYERs, and 2 SELLERs."""
    user_repo = UserRepository()
    created = 0
    try:
        async with async_session_factory() as session:
            for name, email, password, role in SEED_USERS:
                existing = await user_repo.get_by_email(session, email)
                if existing is None:
                    session.add(
                        User(
                            name=name,
                            email=email,
                            password_hash=hash_password(password),
                            role=role,
                        )
                    )
                    created += 1
            await session.commit()
            print(f"User seed complete: created={created}, total={len(SEED_USERS)}")
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(seed_users())

