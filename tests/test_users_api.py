from collections.abc import AsyncIterator
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlmodel import select

from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token, hash_password
from app.enums.marketplace import UserRole
from app.main import app
from app.models.user import User
from app.schemas.user import mask_display_name


@pytest_asyncio.fixture
async def users_api_context() -> AsyncIterator[dict[str, object]]:
    """Provision admin and buyer users plus tracked cleanup for registered test emails."""
    suffix = uuid.uuid4().hex[:8]
    raw_password = "UserTestPass!123"
    admin_user = User(
        name="Seed Admin",
        email=f"seed-admin-{suffix}@example.com",
        password_hash=hash_password(raw_password),
        role=UserRole.SUPER_ADMIN,
        is_active=True,
    )
    buyer_user = User(
        name="Rahul Sharma",
        email=f"seed-buyer-{suffix}@example.com",
        password_hash=hash_password(raw_password),
        role=UserRole.BUYER,
        is_active=True,
    )
    extra_emails: list[str] = []

    async with async_session_factory() as session:
        session.add_all([admin_user, buyer_user])
        await session.commit()

    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin_user.id, admin_user.role.value)}"
    }
    buyer_headers = {
        "Authorization": f"Bearer {create_access_token(buyer_user.id, buyer_user.role.value)}"
    }

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "admin": admin_user,
                "buyer": buyer_user,
                "admin_headers": admin_headers,
                "buyer_headers": buyer_headers,
                "password": raw_password,
                "suffix": suffix,
                "extra_emails": extra_emails,
            }
    finally:
        async with async_session_factory() as cleanup:
            for uid in (admin_user.id, buyer_user.id):
                usr = await cleanup.get(User, uid)
                if usr is not None:
                    await cleanup.delete(usr)
            if extra_emails:
                extra_users = (
                    await cleanup.exec(
                        select(User).where(User.email.in_(extra_emails))  # type: ignore[attr-defined]
                    )
                ).all()
                for usr in extra_users:
                    await cleanup.delete(usr)
            await cleanup.commit()
        await dispose_engine()


def test_mask_display_name() -> None:
    """Verify bidder name masking for public bid history."""
    assert mask_display_name("Rahul") == "R***l"
    assert mask_display_name("Ramesh") == "R****h"
    assert mask_display_name("Al") == "A*"
    assert mask_display_name("A") == "*"


@pytest.mark.asyncio
async def test_register_and_email_login_flow(
    users_api_context: dict[str, object],
) -> None:
    """Register a new BUYER, prevent duplicate email/role escalation, and log in via email."""
    client: AsyncClient = users_api_context["client"]  # type: ignore[assignment]
    suffix: str = users_api_context["suffix"]  # type: ignore[assignment]
    extra_emails: list[str] = users_api_context["extra_emails"]  # type: ignore[assignment]

    email = f"newbuyer-{suffix}@example.com"
    extra_emails.append(email)

    # Role escalation in register payload must be rejected -> 422
    bad_reg = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Sneaky User",
            "email": email,
            "password": "StrongPassword!123",
            "role": "SUPER_ADMIN",
        },
    )
    assert bad_reg.status_code == 422

    # Valid registration -> 201 with BUYER role and tokens
    reg_res = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "New Buyer",
            "email": email.upper(),
            "password": "StrongPassword!123",
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    reg_body = reg_res.json()
    assert reg_body["user"]["email"] == email
    assert reg_body["user"]["role"] == "BUYER"
    assert reg_body["access_token"]
    assert "refresh_token" not in reg_body
    assert reg_res.cookies.get("refresh_token")

    # Duplicate email -> 409
    dup_res = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Duplicate Buyer",
            "email": email,
            "password": "StrongPassword!123",
        },
    )
    assert dup_res.status_code == 409

    # Login with email + password
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!123"},
    )
    assert login_res.status_code == 200
    assert login_res.json()["access_token"]


@pytest.mark.asyncio
async def test_user_profile_and_admin_management_routes(
    users_api_context: dict[str, object],
) -> None:
    """Verify /users/me, /users/{id}, /users listing, and admin role/active updates."""
    client: AsyncClient = users_api_context["client"]  # type: ignore[assignment]
    admin: User = users_api_context["admin"]  # type: ignore[assignment]
    buyer: User = users_api_context["buyer"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = users_api_context["admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = users_api_context["buyer_headers"]  # type: ignore[assignment]
    raw_password: str = users_api_context["password"]  # type: ignore[assignment]

    # Unauthenticated /users/me -> 401
    assert (await client.get("/api/v1/users/me")).status_code == 401

    # Buyer gets own profile
    me_res = await client.get("/api/v1/users/me", headers=buyer_headers)
    assert me_res.status_code == 200
    assert me_res.json()["id"] == str(buyer.id)

    # Buyer cannot self-promote via /users/me -> 422
    promote_self = await client.patch(
        "/api/v1/users/me",
        json={"role": "SUPER_ADMIN"},
        headers=buyer_headers,
    )
    assert promote_self.status_code == 422

    # Buyer updates own name and password
    upd_me = await client.patch(
        "/api/v1/users/me",
        json={"name": "Rahul Updated", "password": "UpdatedPassword!999"},
        headers=buyer_headers,
    )
    assert upd_me.status_code == 200
    assert upd_me.json()["name"] == "Rahul Updated"

    # Old password fails, new password succeeds
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": buyer.email, "password": raw_password},
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": buyer.email, "password": "UpdatedPassword!999"},
    )
    assert new_login.status_code == 200

    # Buyer cannot list all users or view/edit another user -> 403
    assert (await client.get("/api/v1/users", headers=buyer_headers)).status_code == 403
    assert (
        await client.get(f"/api/v1/users/{admin.id}", headers=buyer_headers)
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/users/{admin.id}",
            json={"is_active": False},
            headers=buyer_headers,
        )
    ).status_code == 403

    # Buyer can view self via /users/{buyer.id}
    assert (
        await client.get(f"/api/v1/users/{buyer.id}", headers=buyer_headers)
    ).status_code == 200

    # Admin lists users with search/role filters
    list_res = await client.get(
        "/api/v1/users",
        params={"search": "Rahul Updated", "role": "BUYER"},
        headers=admin_headers,
    )
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["id"] == str(buyer.id)

    # Admin cannot deactivate or demote themselves -> 422
    self_deact = await client.patch(
        f"/api/v1/users/{admin.id}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert self_deact.status_code == 422

    # Admin can promote buyer to SELLER and then deactivate buyer -> 200
    promote = await client.patch(
        f"/api/v1/users/{buyer.id}",
        json={"role": "SELLER"},
        headers=admin_headers,
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == "SELLER"

    deact = await client.patch(
        f"/api/v1/users/{buyer.id}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False
    assert (
        await client.get("/api/v1/users/me", headers=buyer_headers)
    ).status_code == 401
