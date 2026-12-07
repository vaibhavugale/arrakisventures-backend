import argparse
import asyncio

from app.core.database import async_session_factory, dispose_engine
from app.core.security import hash_password
from app.enums.marketplace import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository


async def seed_user(
    *,
    name: str,
    email: str,
    password: str,
    role: UserRole,
) -> None:
    """Create or update a seeded user in the configured PostgreSQL database."""
    repo = UserRepository()
    normalized_email = email.strip().lower()

    try:
        async with async_session_factory() as session:
            existing = await repo.get_by_email(session, normalized_email)
            if existing is not None:
                existing.name = name
                existing.password_hash = hash_password(password)
                existing.role = role
                existing.is_active = True
                updated = await repo.update_user(session, existing)
                print(
                    f"Updated user: id={updated.id} email={updated.email} "
                    f"role={updated.role.value}"
                )
            else:
                user = User(
                    name=name,
                    email=normalized_email,
                    password_hash=hash_password(password),
                    role=role,
                    is_active=True,
                )
                created = await repo.create_user(session, user)
                print(
                    f"Created user: id={created.id} email={created.email} "
                    f"role={created.role.value}"
                )
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a marketplace user.")
    parser.add_argument("--name", default="Vaibhav", help="User display name")
    parser.add_argument(
        "--email",
        default="vaibhav1262002@gmail.com",
        help="User email address",
    )
    parser.add_argument(
        "--password",
        default="Vaibhav@123",
        help="Plaintext password to hash and store",
    )
    parser.add_argument(
        "--role",
        default=UserRole.SUPER_ADMIN.value,
        choices=[role.value for role in UserRole],
        help="User role (BUYER, SELLER, or SUPER_ADMIN)",
    )
    args = parser.parse_args()

    asyncio.run(
        seed_user(
            name=args.name,
            email=args.email,
            password=args.password,
            role=UserRole(args.role),
        )
    )


if __name__ == "__main__":
    main()

