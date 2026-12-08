from collections.abc import AsyncIterator
from datetime import timedelta
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.api.v1.endpoints.auth import get_email_service
from app.core.database import async_session_factory, dispose_engine
from app.core.security import (
    create_password_reset_token,
    create_refresh_token,
    hash_password,
)
from app.enums.marketplace import UserRole
from app.main import app
from app.models.user import User
from app.services.email_service import EmailService


class FakeEmailService(EmailService):
    """Captures outgoing password reset emails during tests."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        user_name: str,
        reset_url: str,
    ) -> None:
        self.sent.append(
            {
                "to_email": to_email,
                "user_name": user_name,
                "reset_url": reset_url,
            }
        )


@pytest_asyncio.fixture
async def auth_context() -> AsyncIterator[dict[str, object]]:
    """Provision active and inactive users with bcrypt passwords and an AsyncClient."""
    suffix = uuid.uuid4().hex[:8]
    raw_password = "StrongTestPassword!123"
    active_user = User(
        name="Auth Active User",
        email=f"auth-active-{suffix}@example.com",
        password_hash=hash_password(raw_password),
        role=UserRole.SUPER_ADMIN,
        is_active=True,
    )
    inactive_user = User(
        name="Auth Inactive User",
        email=f"auth-inactive-{suffix}@example.com",
        password_hash=hash_password(raw_password),
        role=UserRole.BUYER,
        is_active=False,
    )

    async with async_session_factory() as session:
        session.add_all([active_user, inactive_user])
        await session.commit()

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "active_user": active_user,
                "inactive_user": inactive_user,
                "password": raw_password,
            }
    finally:
        async with async_session_factory() as cleanup:
            for uid in (active_user.id, inactive_user.id):
                usr = await cleanup.get(User, uid)
                if usr is not None:
                    await cleanup.delete(usr)
            await cleanup.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_auth_routes_in_openapi(auth_context: dict[str, object]) -> None:
    """Verify OpenAPI exposes login, refresh, and me routes."""
    client: AsyncClient = auth_context["client"]  # type: ignore[assignment]
    res = await client.get("/openapi.json")
    assert res.status_code == 200
    paths = res.json()["paths"]
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/auth/refresh" in paths
    assert "/api/v1/auth/me" in paths


@pytest.mark.asyncio
async def test_cors_allows_configured_origin(auth_context: dict[str, object]) -> None:
    """Verify CORS preflight returns expected headers for configured origins."""
    client: AsyncClient = auth_context["client"]  # type: ignore[assignment]
    res = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert res.headers.get("access-control-allow-credentials") == "true"


@pytest.mark.asyncio
async def test_login_with_user_id_and_password_and_refresh_flow(
    auth_context: dict[str, object],
) -> None:
    """Test login (user_id and userId), HttpOnly refresh cookie, /me, and logout."""
    client: AsyncClient = auth_context["client"]  # type: ignore[assignment]
    user: User = auth_context["active_user"]  # type: ignore[assignment]
    password: str = auth_context["password"]  # type: ignore[assignment]

    # Login with snake_case user_id
    res = await client.post(
        "/api/v1/auth/login",
        json={"user_id": str(user.id), "password": password},
    )
    assert res.status_code == 200, res.text
    tokens = res.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] > 0
    assert tokens["access_token"]
    assert "refresh_token" not in tokens

    refresh_cookie = res.cookies.get("refresh_token")
    assert refresh_cookie

    # Login also accepts camelCase userId
    camel_res = await client.post(
        "/api/v1/auth/login",
        json={"userId": str(user.id), "password": password},
    )
    assert camel_res.status_code == 200
    assert camel_res.cookies.get("refresh_token")

    # Access /me with access_token
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me_res.status_code == 200
    me_body = me_res.json()
    assert me_body["id"] == str(user.id)
    assert me_body["email"] == user.email
    assert "password_hash" not in me_body

    # Refresh token cannot be used as an access token -> 401
    wrong_use_me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {refresh_cookie}"},
    )
    assert wrong_use_me.status_code == 401

    # Access token cannot be used as refresh_token cookie -> 401
    wrong_use_refresh = await client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": tokens["access_token"]},
    )
    assert wrong_use_refresh.status_code == 401

    # Valid refresh_token cookie yields fresh access_token and rotated cookie
    refresh_res = await client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": refresh_cookie},
    )
    assert refresh_res.status_code == 200, refresh_res.text
    refreshed = refresh_res.json()
    assert "refresh_token" not in refreshed
    assert refreshed["access_token"] != tokens["access_token"]
    assert refresh_res.cookies.get("refresh_token") != refresh_cookie

    me_after_refresh = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {refreshed['access_token']}"},
    )
    assert me_after_refresh.status_code == 200
    assert me_after_refresh.json()["id"] == str(user.id)

    # Logout clears refresh_token cookie
    logout_res = await client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 200
    assert (await client.post("/api/v1/auth/refresh")).status_code == 401


@pytest.mark.asyncio
async def test_login_and_refresh_failure_cases(
    auth_context: dict[str, object],
) -> None:
    """Reject wrong password, unknown userId, inactive user, and expired refresh token."""
    client: AsyncClient = auth_context["client"]  # type: ignore[assignment]
    active_user: User = auth_context["active_user"]  # type: ignore[assignment]
    inactive_user: User = auth_context["inactive_user"]  # type: ignore[assignment]
    password: str = auth_context["password"]  # type: ignore[assignment]

    # Wrong password -> 401
    bad_pw = await client.post(
        "/api/v1/auth/login",
        json={"user_id": str(active_user.id), "password": "wrong-password"},
    )
    assert bad_pw.status_code == 401

    # Non-existent user_id -> 401
    missing_user = await client.post(
        "/api/v1/auth/login",
        json={"user_id": str(uuid.uuid4()), "password": password},
    )
    assert missing_user.status_code == 401

    # Inactive user -> 403
    inactive_res = await client.post(
        "/api/v1/auth/login",
        json={"user_id": str(inactive_user.id), "password": password},
    )
    assert inactive_res.status_code == 403

    # Expired refresh token cookie -> 401
    expired_refresh = create_refresh_token(
        active_user.id,
        active_user.role.value,
        expires_delta=timedelta(seconds=-10),
    )
    expired_res = await client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": expired_refresh},
    )
    assert expired_res.status_code == 401

    # Inactive user refresh token cookie -> 401
    inactive_refresh = create_refresh_token(
        inactive_user.id,
        inactive_user.role.value,
    )
    inactive_refresh_res = await client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": inactive_refresh},
    )
    assert inactive_refresh_res.status_code == 401


@pytest.mark.asyncio
async def test_forgot_password_and_reset_flow(
    auth_context: dict[str, object],
) -> None:
    """Test magic link generation from request Origin/base URL and one-time reset."""
    client: AsyncClient = auth_context["client"]  # type: ignore[assignment]
    active_user: User = auth_context["active_user"]  # type: ignore[assignment]
    inactive_user: User = auth_context["inactive_user"]  # type: ignore[assignment]
    old_password: str = auth_context["password"]  # type: ignore[assignment]

    fake_email = FakeEmailService()
    app.dependency_overrides[get_email_service] = lambda: fake_email

    try:
        # Unknown email -> 200 without sending email
        unknown_res = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "nobody@example.com"},
            headers={"Origin": "https://shop.example.com"},
        )
        assert unknown_res.status_code == 200
        assert len(fake_email.sent) == 0

        # Inactive user -> 200 without sending email
        inactive_res = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": inactive_user.email},
            headers={"Origin": "https://shop.example.com"},
        )
        assert inactive_res.status_code == 200
        assert len(fake_email.sent) == 0

        # Active user with Origin header -> link uses Origin/reset/<token>
        ok_res = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": active_user.email},
            headers={"Origin": "https://shop.example.com"},
        )
        assert ok_res.status_code == 200
        assert len(fake_email.sent) == 1
        reset_url = fake_email.sent[0]["reset_url"]
        assert reset_url.startswith("https://shop.example.com/reset/")
        token = reset_url.split("/reset/", maxsplit=1)[1]

        # Without Origin or Referer, falls back to request.base_url
        fallback_res = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": active_user.email},
        )
        assert fallback_res.status_code == 200
        assert len(fake_email.sent) == 2
        assert fake_email.sent[1]["reset_url"].startswith("http://testserver/reset/")

        # Reset password via /api/v1/auth/reset/{token}
        new_password = "BrandNewPassword!999"
        reset_res = await client.post(
            f"/api/v1/auth/reset/{token}",
            json={"new_password": new_password},
        )
        assert reset_res.status_code == 200, reset_res.text

        # Reusing the same token must fail (one-time use) -> 400
        reuse_res = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": token, "new_password": "AnotherPassword!999"},
        )
        assert reuse_res.status_code == 400

        # Expired token fails -> 400
        expired_token = create_password_reset_token(
            active_user.id,
            active_user.password_hash,
            expires_delta=timedelta(seconds=-5),
        )
        expired_res = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": expired_token, "new_password": "AnotherPassword!999"},
        )
        assert expired_res.status_code == 400

        # Old password rejected, new password succeeds
        old_login = await client.post(
            "/api/v1/auth/login",
            json={"email": active_user.email, "password": old_password},
        )
        assert old_login.status_code == 401
        new_login = await client.post(
            "/api/v1/auth/login",
            json={"email": active_user.email, "password": new_password},
        )
        assert new_login.status_code == 200
    finally:
        app.dependency_overrides.pop(get_email_service, None)

