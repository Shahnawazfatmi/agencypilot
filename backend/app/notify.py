"""Notifications: Slack incoming webhook and/or email. Falls back to logging when not configured."""
import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import get_settings

log = logging.getLogger("agencypilot.notify")


def send(subject: str, body: str) -> list[str]:
    """Send to every configured channel. Never raises: a failed alert must not break lead capture."""
    s = get_settings()
    sent: list[str] = []
    if s.slack_webhook_url:
        try:
            httpx.post(s.slack_webhook_url, json={"text": f"*{subject}*\n{body}"}, timeout=10).raise_for_status()
            sent.append("slack")
        except httpx.HTTPError:
            log.exception("Slack notification failed")
    if s.smtp_host and s.alert_email_to:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = s.smtp_from or s.smtp_user
            msg["To"] = s.alert_email_to
            msg.set_content(body)
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
            sent.append("email")
        except (OSError, smtplib.SMTPException):
            log.exception("Email notification failed")
    if not sent:
        log.info("[notification] %s\n%s", subject, body)
        sent.append("log")
    return sent
