"""Pluggable email delivery adapter interface with database-audit and optional SMTP implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage
import logging
import smtplib

from app.core.config import Settings
from app.models.notification import EmailLogStatus, EmailProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailDispatchResult:
    """Outcome metadata returned by an EmailAdapter after processing a message."""

    status: EmailLogStatus
    provider: EmailProvider | str
    error_message: str | None = None
    persist_audit_log: bool = True


class EmailAdapter(ABC):
    """Abstract interface for dispatching outgoing notification emails."""

    @abstractmethod
    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> EmailDispatchResult:
        """Deliver or log an outgoing email without raising on transport failures."""


class DatabaseEmailAdapter(EmailAdapter):
    """Zero-cost default adapter recording structured log output for DB-backed audit logging."""

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> EmailDispatchResult:
        _ = body
        logger.info(
            "Email dispatched via database adapter: recipient=%s subject=%r",
            recipient_email,
            subject,
        )
        return EmailDispatchResult(
            status=EmailLogStatus.LOGGED,
            provider=EmailProvider.DATABASE,
            error_message=None,
            persist_audit_log=True,
        )


class SmtpEmailAdapter(EmailAdapter):
    """Optional SMTP delivery adapter activated via environment variables.

    Returns a structured EmailDispatchResult ('sent' or 'failed' with error_message)
    and never raises transport errors to callers so editorial HTTP workflows never fail.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _deliver_via_smtp(
        self,
        *,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> None:
        host = (self.settings.smtp_host or "").strip()
        if not host:
            raise ValueError("SMTP_HOST is not configured.")

        safe_subject = " ".join(subject.splitlines()).strip()
        message = EmailMessage()
        message["From"] = self.settings.smtp_from_email
        message["To"] = recipient_email
        message["Subject"] = safe_subject
        message.set_content(body)

        with smtplib.SMTP(
            host=host,
            port=self.settings.smtp_port,
            timeout=self.settings.smtp_timeout_seconds,
        ) as client:
            if self.settings.smtp_use_tls:
                client.starttls()
            if self.settings.smtp_username and self.settings.smtp_password:
                client.login(self.settings.smtp_username, self.settings.smtp_password)
            client.send_message(message)

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> EmailDispatchResult:
        try:
            self._deliver_via_smtp(
                recipient_email=recipient_email,
                subject=subject,
                body=body,
            )
            logger.info(
                "Email delivered via SMTP: recipient=%s subject=%r host=%s",
                recipient_email,
                subject,
                self.settings.smtp_host,
            )
            return EmailDispatchResult(
                status=EmailLogStatus.SENT,
                provider=EmailProvider.SMTP,
                error_message=None,
                persist_audit_log=True,
            )
        except Exception as exc:
            error_message = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "SMTP email delivery failed (non-fatal): recipient=%s subject=%r error=%s",
                recipient_email,
                subject,
                error_message,
            )
            return EmailDispatchResult(
                status=EmailLogStatus.FAILED,
                provider=EmailProvider.SMTP,
                error_message=error_message,
                persist_audit_log=True,
            )
