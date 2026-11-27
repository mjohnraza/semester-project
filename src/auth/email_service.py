"""Email / Gmail verification sender supporting Gmail SMTP with dev fallback."""
import logging
import smtplib
from email.message import EmailMessage
from typing import Tuple

from src.config import settings

logger = logging.getLogger(__name__)


def send_verification_email(recipient_email: str, recipient_name: str, code: str) -> Tuple[str, str]:
    """Send a 6-digit verification code via SMTP if configured, or return dev_preview delivery mode.

    Returns (delivery_mode, detail_message).
    """
    smtp_ready = bool(settings.smtp_host and settings.smtp_user and settings.smtp_password)
    if smtp_ready:
        msg = EmailMessage()
        msg["Subject"] = "Verify your email — Agentic Digital Product Recommender"
        msg["From"] = settings.smtp_from_email or settings.smtp_user
        msg["To"] = recipient_email
        msg.set_content(
            f"Hello {recipient_name},\n\n"
            f"Your 6-digit verification code is: {code}\n\n"
            "This code expires in 15 minutes.\n"
            "If you did not request this account, you can safely ignore this email.\n"
        )
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
            logger.info("Sent verification email via SMTP to %s", recipient_email)
            return "smtp", f"Verification code sent to {recipient_email}."
        except Exception as exc:
            logger.error("SMTP delivery failed for %s: %s", recipient_email, exc)
            if settings.app_env != "development":
                raise

    return (
        "dev_preview",
        f"SMTP is not configured in .env; use local verification code for {recipient_email}.",
    )
