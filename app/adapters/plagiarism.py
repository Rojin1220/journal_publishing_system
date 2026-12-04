"""Pluggable plagiarism screening provider interface and pure-Python deterministic implementation."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from app.adapters.similarity import (
    build_tfidf_vector,
    compute_combined_similarity,
    compute_idf,
    cosine_similarity,
    extract_matched_excerpts,
    extract_word_shingles,
    jaccard_similarity,
    tokenize_raw_words,
    tokenize_words,
)
from app.models.manuscript import ManuscriptStatus
from app.models.plagiarism import PlagiarismSourceScope, PlagiarismStatus

FLAGGED_SIMILARITY_THRESHOLD = 15.0
HIGH_SIMILARITY_THRESHOLD = 30.0
DOUBLE_SUBMISSION_THRESHOLD = 30.0
MIN_REPORTED_SOURCE_SCORE = 5.0
MAX_REPORTED_SOURCES = 10
SHINGLE_SIZE = 5
CONFIDENTIAL_CROSS_JOURNAL_TITLE = "Confidential manuscript in another journal"


@dataclass(frozen=True)
class PlagiarismCorpusDocument:
    """Comparison corpus entry representing the latest version of another non-draft manuscript.

    Contains strictly non-PII comparison metadata (never author names, emails, or ORCIDs).
    """

    manuscript_id: int
    version_number: int
    journal_id: int
    title: str
    status: str
    text: str


@dataclass(frozen=True)
class PlagiarismMatchedSource:
    """Single privacy-aware matched source returned by a PlagiarismProvider."""

    source_scope: PlagiarismSourceScope
    matched_manuscript_id: int | None
    matched_version_number: int | None
    journal_id: int | None
    title: str
    similarity_score: float
    matched_excerpts: list[str]


@dataclass(frozen=True)
class PlagiarismCheckResult:
    """Structured plagiarism screening outcome returned by a PlagiarismProvider."""

    similarity_score: float
    status: PlagiarismStatus
    potential_double_submission: bool
    matched_sources: list[PlagiarismMatchedSource]


def classify_similarity_status(similarity_score: float) -> PlagiarismStatus:
    """Classify a 0.0-100.0 similarity percentage into clean, flagged, or high_similarity."""
    if similarity_score >= HIGH_SIMILARITY_THRESHOLD:
        return PlagiarismStatus.HIGH_SIMILARITY
    if similarity_score >= FLAGGED_SIMILARITY_THRESHOLD:
        return PlagiarismStatus.FLAGGED
    return PlagiarismStatus.CLEAN


class PlagiarismProvider(ABC):
    """Abstract swappable interface for manuscript text-similarity screening."""

    @abstractmethod
    def check_similarity(
        self,
        *,
        target_manuscript_id: int,
        target_journal_id: int,
        target_text: str,
        corpus: Sequence[PlagiarismCorpusDocument],
    ) -> PlagiarismCheckResult:
        """Compare target_text against corpus documents and return a privacy-safe report."""


class LocalPlagiarismProvider(PlagiarismProvider):
    """Zero-cost pure-Python TF-IDF + 5-gram shingle Jaccard plagiarism screening engine."""

    def check_similarity(
        self,
        *,
        target_manuscript_id: int,
        target_journal_id: int,
        target_text: str,
        corpus: Sequence[PlagiarismCorpusDocument],
    ) -> PlagiarismCheckResult:
        # Defensive self-exclusion in addition to service-layer filtering.
        eligible_corpus = [
            doc for doc in corpus if doc.manuscript_id != target_manuscript_id
        ]
        if not target_text.strip() or not eligible_corpus:
            return PlagiarismCheckResult(
                similarity_score=0.0,
                status=PlagiarismStatus.CLEAN,
                potential_double_submission=False,
                matched_sources=[],
            )

        target_tfidf_tokens = tokenize_words(target_text, remove_stopwords=True)
        target_raw_tokens = tokenize_raw_words(target_text)
        target_shingles = extract_word_shingles(target_raw_tokens, n=SHINGLE_SIZE)

        corpus_tfidf_tokens = [
            tokenize_words(doc.text, remove_stopwords=True) for doc in eligible_corpus
        ]
        idf = compute_idf([target_tfidf_tokens, *corpus_tfidf_tokens])
        target_vec = build_tfidf_vector(target_tfidf_tokens, idf)

        max_similarity = 0.0
        potential_double_submission = False
        matched_sources: list[PlagiarismMatchedSource] = []

        for doc, doc_tfidf_tokens in zip(eligible_corpus, corpus_tfidf_tokens, strict=True):
            if not doc.text.strip():
                continue

            doc_vec = build_tfidf_vector(doc_tfidf_tokens, idf)
            tfidf_cos = cosine_similarity(target_vec, doc_vec)

            doc_raw_tokens = tokenize_raw_words(doc.text)
            doc_shingles = extract_word_shingles(doc_raw_tokens, n=SHINGLE_SIZE)
            has_shingles = bool(target_shingles) or bool(doc_shingles)
            shingle_jacc = jaccard_similarity(target_shingles, doc_shingles)

            combined = compute_combined_similarity(
                tfidf_cosine=tfidf_cos,
                shingle_jaccard=shingle_jacc,
                has_shingles=has_shingles,
            )
            pair_score = round(max(0.0, min(100.0, combined * 100.0)), 2)

            if pair_score > max_similarity:
                max_similarity = pair_score

            if doc.status == ManuscriptStatus.PUBLISHED.value:
                scope = PlagiarismSourceScope.PUBLISHED_REPOSITORY
            elif doc.journal_id == target_journal_id:
                scope = PlagiarismSourceScope.SAME_JOURNAL
            else:
                scope = PlagiarismSourceScope.CROSS_JOURNAL_UNPUBLISHED

            if (
                scope == PlagiarismSourceScope.CROSS_JOURNAL_UNPUBLISHED
                and pair_score >= DOUBLE_SUBMISSION_THRESHOLD
            ):
                potential_double_submission = True

            if pair_score < MIN_REPORTED_SOURCE_SCORE:
                continue

            if scope == PlagiarismSourceScope.CROSS_JOURNAL_UNPUBLISHED:
                matched_sources.append(
                    PlagiarismMatchedSource(
                        source_scope=scope,
                        matched_manuscript_id=None,
                        matched_version_number=None,
                        journal_id=None,
                        title=CONFIDENTIAL_CROSS_JOURNAL_TITLE,
                        similarity_score=pair_score,
                        matched_excerpts=[],
                    )
                )
            else:
                excerpts = extract_matched_excerpts(
                    target_text,
                    doc.text,
                    shingle_size=SHINGLE_SIZE,
                )
                matched_sources.append(
                    PlagiarismMatchedSource(
                        source_scope=scope,
                        matched_manuscript_id=doc.manuscript_id,
                        matched_version_number=doc.version_number,
                        journal_id=doc.journal_id,
                        title=doc.title,
                        similarity_score=pair_score,
                        matched_excerpts=excerpts,
                    )
                )

        matched_sources.sort(
            key=lambda item: (
                -item.similarity_score,
                item.source_scope.value,
                item.matched_manuscript_id or 0,
                item.title,
            )
        )
        top_sources = matched_sources[:MAX_REPORTED_SOURCES]

        overall_score = round(max(0.0, min(100.0, max_similarity)), 2)
        return PlagiarismCheckResult(
            similarity_score=overall_score,
            status=classify_similarity_status(overall_score),
            potential_double_submission=potential_double_submission,
            matched_sources=top_sources,
        )
