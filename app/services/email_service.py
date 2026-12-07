import asyncio
from email.message import EmailMessage
import logging
import smtplib

from fastapi import HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailService:
    """SMTP email delivery service for transactional auth notifications."""

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        user_name: str,
        reset_url: str,
    ) -> None:
        """Send a password reset magic link email via SMTP."""
        if not settings.is_smtp_configured:
            if settings.ENVIRONMENT == "production":
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="SMTP email service is not configured.",
                )
            logger.info(
                "SMTP not configured; password reset link for %s: %s",
                to_email,
                reset_url,
            )
            return

        message = EmailMessage()
        message["Subject"] = f"{settings.APP_NAME} - Reset Your Password"
        message["From"] = settings.SMTP_FROM_EMAIL
        message["To"] = to_email
        message.set_content(
            f"Hi {user_name},\n\n"
            f"We received a request to reset your password for {settings.APP_NAME}.\n"
            f"Click the link below to set a new password (expires in "
            f"{settings.PASSWORD_RESET_EXPIRE_MINUTES} minutes):\n\n"
            f"{reset_url}\n\n"
            "If you did not request this, you can safely ignore this email.\n"
        )

        try:
            await asyncio.to_thread(self._send_smtp_sync, message)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to send password reset email.",
            ) from exc

    @staticmethod
    def _send_smtp_sync(message: EmailMessage) -> None:
        if settings.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(message)
            return

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            server.send_message(message)

