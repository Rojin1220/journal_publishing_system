"""Plagiarism screening report ORM entity and canonical status/scope enums."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import User

if TYPE_CHECKING:
    from app.models.manuscript import Manuscript, ManuscriptVersion


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PlagiarismStatus(StrEnum):
    """Deterministic similarity classification for a plagiarism report."""

    CLEAN = "clean"
    FLAGGED = "flagged"
    HIGH_SIMILARITY = "high_similarity"


class PlagiarismSourceScope(StrEnum):
    """Visibility and tenant scope of a matched comparison corpus manuscript."""

    SAME_JOURNAL = "same_journal"
    PUBLISHED_REPOSITORY = "published_repository"
    CROSS_JOURNAL_UNPUBLISHED = "cross_journal_unpublished"


class PlagiarismReport(Base):
    """Persisted historical plagiarism screening report for a specific manuscript version."""

    __tablename__ = "plagiarism_reports"
    __table_args__ = (
        Index(
            "ix_plagiarism_reports_manuscript_version_created",
            "manuscript_id",
            "version_number",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    manuscript_id: Mapped[int] = mapped_column(
        ForeignKey("manuscripts.id", ondelete="CASCADE"),
        nullable=False,
    )
    manuscript_version_id: Mapped[int] = mapped_column(
        ForeignKey("manuscript_versions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    potential_double_submission: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    matched_sources_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="[]",
        server_default="[]",
    )
    checked_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )

    manuscript: Mapped["Manuscript"] = relationship(
        "Manuscript",
        back_populates="plagiarism_reports",
    )
    manuscript_version: Mapped["ManuscriptVersion"] = relationship(
        "ManuscriptVersion",
        foreign_keys=[manuscript_version_id],
    )
    checked_by: Mapped[User | None] = relationship(
        "User",
        foreign_keys=[checked_by_id],
    )
