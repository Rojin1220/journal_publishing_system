"""System Administrator email delivery audit log endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_system_admin
from app.core.database import get_db
from app.core.pagination import PaginatedResponse
from app.models.notification import EmailLogStatus
from app.models.user import User
from app.schemas.notification import EmailLogResponse
from app.services import notification_service

router = APIRouter(prefix="/admin/email-logs", tags=["Admin: Email Logs"])


@router.get(
    "",
    response_model=PaginatedResponse[EmailLogResponse],
    summary="List outgoing email delivery audit logs (System Admin only)",
)
def list_email_logs(
    page: int = Query(default=1, ge=1, description="1-based page number."),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page."),
    status_filter: EmailLogStatus | None = Query(
        default=None,
        alias="status",
        description="Optional filter by delivery status (logged, sent, failed).",
    ),
    recipient_email: str | None = Query(
        default=None,
        description="Optional case-insensitive substring filter by recipient email.",
    ),
    _admin: User = Depends(require_system_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EmailLogResponse]:
    """Return newest-first paginated audit entries of all dispatched notification emails."""
    items, total = notification_service.list_email_logs_paginated(
        db,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        recipient_email=recipient_email,
    )
    return PaginatedResponse[EmailLogResponse](
        page=page,
        page_size=page_size,
        total=total,
        items=[EmailLogResponse.model_validate(item) for item in items],
    )
