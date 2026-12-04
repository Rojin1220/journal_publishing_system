"""Business logic for plagiarism screening, corpus construction, privacy masking, and report history."""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.plagiarism import (
    LocalPlagiarismProvider,
    PlagiarismCorpusDocument,
    PlagiarismProvider,
)
from app.adapters.similarity import tokenize_raw_words
from app.core.errors import ForbiddenError, NotFoundError
from app.models.manuscript import Manuscript, ManuscriptStatus, ManuscriptVersion
from app.models.plagiarism import PlagiarismReport, PlagiarismStatus
from app.models.user import User
from app.schemas.plagiarism import (
    PlagiarismMatchedSourceResponse,
    PlagiarismReportResponse,
)
from app.services import manuscript_service

MIN_EXTRACTED_TEXT_WORDS = 15
MIN_EXTRACTED_TEXT_CHARS = 80


def build_manuscript_comparison_text(
    manuscript: Manuscript,
    version: ManuscriptVersion,
) -> str:
    """Return extracted PDF text, automatically falling back to title + abstract + keywords when sparse."""
    extracted = (version.extracted_text or "").strip()
    if (
        len(extracted) >= MIN_EXTRACTED_TEXT_CHARS
        and len(tokenize_raw_words(extracted)) >= MIN_EXTRACTED_TEXT_WORDS
    ):
        return extracted

    parts: list[str] = []
    if manuscript.title and manuscript.title.strip():
        parts.append(manuscript.title.strip())
    if manuscript.abstract and manuscript.abstract.strip():
        parts.append(manuscript.abstract.strip())
    if manuscript.keywords:
        keyword_line = " ".join(str(k).strip() for k in manuscript.keywords if str(k).strip())
        if keyword_line:
            parts.append(keyword_line)
    if not parts and extracted:
        return extracted
    return "\n\n".join(parts).strip()


def _require_plagiarism_editorial_access(
    db: Session,
    *,
    manuscript: Manuscript,
    current_user: User,
) -> None:
    """Enforce editorial access (assigned Handling Editor, non-COI Chief Editor, or System Admin)."""
    if not manuscript_service.has_editorial_access(
        db,
        manuscript=manuscript,
        user=current_user,
    ):
        raise ForbiddenError(
            "Only the assigned Handling Editor, non-conflicted journal Chief Editor, or System Admin can access plagiarism screening for this manuscript.",
            code="plagiarism_access_forbidden",
            details={
                "manuscript_id": manuscript.id,
                "journal_id": manuscript.journal_id,
            },
        )


def _load_comparison_corpus(
    db: Session,
    *,
    exclude_manuscript_id: int,
) -> list[PlagiarismCorpusDocument]:
    """Load the latest version of every other non-draft manuscript for similarity comparison."""
    rows = db.execute(
        select(Manuscript, ManuscriptVersion)
        .join(
            ManuscriptVersion,
            (ManuscriptVersion.manuscript_id == Manuscript.id)
            & (ManuscriptVersion.version_number == Manuscript.current_version_number),
        )
        .where(
            Manuscript.id != exclude_manuscript_id,
            Manuscript.status != ManuscriptStatus.DRAFT.value,
            Manuscript.current_version_number > 0,
        )
        .order_by(Manuscript.id.asc())
    ).all()

    corpus: list[PlagiarismCorpusDocument] = []
    for other_manuscript, latest_version in rows:
        corpus.append(
            PlagiarismCorpusDocument(
                manuscript_id=other_manuscript.id,
                version_number=latest_version.version_number,
                journal_id=other_manuscript.journal_id,
                title=other_manuscript.title,
                status=other_manuscript.status,
                text=build_manuscript_comparison_text(other_manuscript, latest_version),
            )
        )
    return corpus


def serialize_plagiarism_report(report: PlagiarismReport) -> PlagiarismReportResponse:
    """Deserialize persisted matched_sources_json into a typed PlagiarismReportResponse."""
    try:
        raw_sources = json.loads(report.matched_sources_json or "[]")
    except json.JSONDecodeError:
        raw_sources = []

    matched_sources = [
        PlagiarismMatchedSourceResponse.model_validate(item)
        for item in raw_sources
        if isinstance(item, dict)
    ]
    return PlagiarismReportResponse(
        id=report.id,
        manuscript_id=report.manuscript_id,
        manuscript_version_id=report.manuscript_version_id,
        version_number=report.version_number,
        similarity_score=report.similarity_score,
        status=PlagiarismStatus(report.status),
        potential_double_submission=report.potential_double_submission,
        matched_sources=matched_sources,
        checked_by_id=report.checked_by_id,
        created_at=report.created_at,
    )


def run_plagiarism_check(
    db: Session,
    *,
    manuscript_id: int,
    version_number: int,
    current_user: User,
    provider: PlagiarismProvider | None = None,
) -> PlagiarismReport:
    """Run a plagiarism check on a manuscript version and persist a new historical report."""
    manuscript = manuscript_service.get_manuscript_or_404(db, manuscript_id)
    _require_plagiarism_editorial_access(
        db,
        manuscript=manuscript,
        current_user=current_user,
    )

    version = db.scalar(
        select(ManuscriptVersion).where(
            ManuscriptVersion.manuscript_id == manuscript.id,
            ManuscriptVersion.version_number == version_number,
        )
    )
    if version is None:
        raise NotFoundError(
            f"Version v{version_number} was not found for manuscript {manuscript_id}.",
            code="manuscript_version_not_found",
            details={"manuscript_id": manuscript_id, "version_number": version_number},
        )

    target_text = build_manuscript_comparison_text(manuscript, version)
    corpus = _load_comparison_corpus(db, exclude_manuscript_id=manuscript.id)

    active_provider = provider or LocalPlagiarismProvider()
    result = active_provider.check_similarity(
        target_manuscript_id=manuscript.id,
        target_journal_id=manuscript.journal_id,
        target_text=target_text,
        corpus=corpus,
    )

    serialized_sources = [
        {
            "source_scope": src.source_scope.value,
            "matched_manuscript_id": src.matched_manuscript_id,
            "matched_version_number": src.matched_version_number,
            "journal_id": src.journal_id,
            "title": src.title,
            "similarity_score": src.similarity_score,
            "matched_excerpts": list(src.matched_excerpts),
        }
        for src in result.matched_sources
    ]

    report = PlagiarismReport(
        manuscript_id=manuscript.id,
        manuscript_version_id=version.id,
        version_number=version.version_number,
        similarity_score=result.similarity_score,
        status=result.status.value,
        potential_double_submission=result.potential_double_submission,
        matched_sources_json=json.dumps(serialized_sources, ensure_ascii=False),
        checked_by_id=current_user.id,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def list_plagiarism_reports_for_manuscript(
    db: Session,
    *,
    manuscript_id: int,
    current_user: User,
    version_number: int | None = None,
) -> list[PlagiarismReport]:
    """List a manuscript's plagiarism report history newest-first (optionally filtered by version)."""
    manuscript = manuscript_service.get_manuscript_or_404(db, manuscript_id)
    _require_plagiarism_editorial_access(
        db,
        manuscript=manuscript,
        current_user=current_user,
    )

    query = select(PlagiarismReport).where(
        PlagiarismReport.manuscript_id == manuscript.id
    )
    if version_number is not None:
        query = query.where(PlagiarismReport.version_number == version_number)

    return list(
        db.scalars(
            query.order_by(
                PlagiarismReport.created_at.desc(),
                PlagiarismReport.id.desc(),
            )
        ).all()
    )


def get_plagiarism_report_for_user(
    db: Session,
    *,
    report_id: int,
    current_user: User,
) -> PlagiarismReport:
    """Return a single plagiarism report if the caller has non-COI editorial access."""
    report = db.get(PlagiarismReport, report_id)
    if report is None:
        raise NotFoundError(
            f"Plagiarism report {report_id} was not found.",
            code="plagiarism_report_not_found",
            details={"report_id": report_id},
        )

    manuscript = manuscript_service.get_manuscript_or_404(db, report.manuscript_id)
    _require_plagiarism_editorial_access(
        db,
        manuscript=manuscript,
        current_user=current_user,
    )
    return report


def get_latest_plagiarism_report_for_version(
    db: Session,
    *,
    manuscript_id: int,
    version_number: int,
) -> PlagiarismReport | None:
    """Return the most recent plagiarism report for a specific manuscript version, or None."""
    return db.scalar(
        select(PlagiarismReport)
        .where(
            PlagiarismReport.manuscript_id == manuscript_id,
            PlagiarismReport.version_number == version_number,
        )
        .order_by(
            PlagiarismReport.created_at.desc(),
            PlagiarismReport.id.desc(),
        )
        .limit(1)
    )
