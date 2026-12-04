"""Pydantic response schemas for plagiarism screening reports and matched sources."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.plagiarism import PlagiarismSourceScope, PlagiarismStatus


class PlagiarismMatchedSourceResponse(BaseModel):
    """Privacy-preserving metadata for a single matched source in a plagiarism report.

    For `cross_journal_unpublished` matches, identifying cross-journal details are
    strictly masked (`matched_manuscript_id=None`, `matched_version_number=None`,
    `journal_id=None`, `title="Confidential manuscript in another journal"`,
    `matched_excerpts=[]`). Author PII is never included for any scope.
    """

    source_scope: PlagiarismSourceScope
    matched_manuscript_id: int | None = None
    matched_version_number: int | None = None
    journal_id: int | None = None
    title: str
    similarity_score: float = Field(..., ge=0.0, le=100.0)
    matched_excerpts: list[str] = Field(default_factory=list)


class PlagiarismReportResponse(BaseModel):
    """Full plagiarism screening report returned for creation, history, and detail endpoints."""

    id: int
    manuscript_id: int
    manuscript_version_id: int
    version_number: int
    similarity_score: float = Field(..., ge=0.0, le=100.0)
    status: PlagiarismStatus
    potential_double_submission: bool
    matched_sources: list[PlagiarismMatchedSourceResponse]
    checked_by_id: int | None
    created_at: datetime
