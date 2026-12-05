"""System Administrator journal management listing endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_system_admin
from app.core.database import get_db
from app.core.pagination import PaginatedResponse
from app.models.user import User
from app.schemas.journal import JournalResponse
from app.services import journal_service

router = APIRouter(prefix="/admin/journals", tags=["Admin: Journals"])


@router.get(
    "",
    response_model=PaginatedResponse[JournalResponse],
    summary="List all journals including inactive (System Admin only)",
)
def list_admin_journals(
    page: int = Query(default=1, ge=1, description="1-based page number."),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page."),
    is_active: bool | None = Query(
        default=None,
        description="Optional filter by active status (omit to list both active and inactive journals).",
    ),
    _admin: User = Depends(require_system_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[JournalResponse]:
    """Return a paginated directory of journals for System Administrators."""
    items, total = journal_service.list_journals_paginated(
        db,
        page=page,
        page_size=page_size,
        is_active=is_active,
    )
    return PaginatedResponse[JournalResponse](
        page=page,
        page_size=page_size,
        total=total,
        items=[JournalResponse.model_validate(j) for j in items],
    )
