"""Pydantic request and response schemas for notifications, email audit logs, and email templates."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.pagination import PaginatedResponse


class NotificationResponse(BaseModel):
    """Serialized in-app notification item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    event_type: str
    title: str
    body: str
    entity_type: str | None
    entity_id: int | None
    is_read: bool
    created_at: datetime


class NotificationListResponse(PaginatedResponse[NotificationResponse]):
    """Paginated notification inbox payload including the user's total unread badge count."""

    unread_count: int = Field(..., ge=0)


class NotificationsReadAllResponse(BaseModel):
    """Summary returned after marking all unread notifications as read."""

    updated_count: int = Field(..., ge=0)


class EmailLogResponse(BaseModel):
    """Serialized outgoing email audit log entry (System Admin only)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    recipient_email: str
    subject: str
    body: str
    status: str
    provider: str
    error_message: str | None
    created_at: datetime


class JournalEmailTemplateResponse(BaseModel):
    """Effective email template for a journal event type (built-in default or customized override)."""

    journal_id: int
    event_type: str
    subject_template: str
    body_template: str
    is_active: bool
    customized: bool
    available_placeholders: list[str]
    updated_at: datetime | None = None


class JournalEmailTemplateUpsertRequest(BaseModel):
    """Payload to create or update a per-journal email template override."""

    subject_template: str = Field(..., min_length=1, max_length=500)
    body_template: str = Field(..., min_length=1, max_length=10000)
    is_active: bool = Field(
        default=True,
        description=(
            "Whether automated email dispatch is enabled for this event in this journal "
            "(in-app notifications remain active regardless)."
        ),
    )

    @field_validator("subject_template")
    @classmethod
    def _validate_single_line_subject(cls, value: str) -> str:
        if "\r" in value or "\n" in value:
            raise ValueError("Subject template must be a single line without newline characters.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Template text must not be empty or whitespace-only.")
        return cleaned

    @field_validator("body_template")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Template text must not be empty or whitespace-only.")
        return cleaned
