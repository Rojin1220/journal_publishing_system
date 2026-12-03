"""Authenticated user in-app notification inbox endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.notification import (
    NotificationListResponse,
    NotificationResponse,
    NotificationsReadAllResponse,
)
from app.services import notification_service

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "",
    response_model=NotificationListResponse,
    summary="List the authenticated user's notifications",
)
def list_my_notifications(
    unread_only: bool = Query(
        default=False,
        description="When true, return only unread notifications.",
    ),
    page: int = Query(default=1, ge=1, description="1-based page number."),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    """Return newest-first paginated notifications for the authenticated user plus unread badge count."""
    items, total, unread_count = notification_service.list_user_notifications_paginated(
        db,
        current_user=current_user,
        unread_only=unread_only,
        page=page,
        page_size=page_size,
    )
    return NotificationListResponse(
        page=page,
        page_size=page_size,
        total=total,
        unread_count=unread_count,
        items=[NotificationResponse.model_validate(item) for item in items],
    )


@router.post(
    "/read-all",
    response_model=NotificationsReadAllResponse,
    summary="Mark all unread notifications as read",
)
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationsReadAllResponse:
    """Mark every unread notification belonging to the current user as read."""
    updated_count = notification_service.mark_all_notifications_read(
        db,
        current_user=current_user,
    )
    return NotificationsReadAllResponse(updated_count=updated_count)


@router.post(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Mark a single notification as read",
)
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationResponse:
    """Mark one notification owned by the authenticated user as read."""
    notification = notification_service.mark_notification_read(
        db,
        notification_id=notification_id,
        current_user=current_user,
    )
    return NotificationResponse.model_validate(notification)
