"""Pluggable plagiarism screening provider interface and pure-Python deterministic implementation.

This adapter layer performs strictly domain-agnostic text similarity scoring on opaque
document IDs and plain text. Multi-tenant privacy projection, source-scope classification,
status thresholds, and double-submission policy live strictly in `app/services/plagiarism_service.py`.
"""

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

SHINGLE_SIZE = 5


@dataclass(frozen=True)
class PlagiarismCorpusDocument:
    """Domain-agnostic comparison corpus document carrying only an opaque ID and plain text."""

    document_id: int
    text: str


@dataclass(frozen=True)
class PlagiarismSourceMatch:
    """Raw pairwise text similarity result for a single corpus document."""

    document_id: int
    similarity_score: float
    matched_excerpts: list[str]


@dataclass(frozen=True)
class PlagiarismCheckResult:
    """Domain-agnostic similarity screening output returned by a PlagiarismProvider."""

    similarity_score: float
    matches: list[PlagiarismSourceMatch]


class PlagiarismProvider(ABC):
    """Abstract swappable interface for manuscript text-similarity screening."""

    @abstractmethod
    def check_similarity(
        self,
        *,
        target_document_id: int,
        target_text: str,
        corpus: Sequence[PlagiarismCorpusDocument],
    ) -> PlagiarismCheckResult:
        """Compare target_text against corpus documents and return pairwise similarity scores."""


class LocalPlagiarismProvider(PlagiarismProvider):
    """Zero-cost pure-Python TF-IDF + 5-gram shingle Jaccard text-similarity provider."""

    def check_similarity(
        self,
        *,
        target_document_id: int,
        target_text: str,
        corpus: Sequence[PlagiarismCorpusDocument],
    ) -> PlagiarismCheckResult:
        eligible_corpus = [
            doc for doc in corpus if doc.document_id != target_document_id
        ]
        if not target_text.strip() or not eligible_corpus:
            return PlagiarismCheckResult(similarity_score=0.0, matches=[])

        target_tfidf_tokens = tokenize_words(target_text, remove_stopwords=True)
        target_raw_tokens = tokenize_raw_words(target_text)
        target_shingles = extract_word_shingles(target_raw_tokens, n=SHINGLE_SIZE)

        corpus_tfidf_tokens = [
            tokenize_words(doc.text, remove_stopwords=True) for doc in eligible_corpus
        ]
        idf = compute_idf([target_tfidf_tokens, *corpus_tfidf_tokens])
        target_vec = build_tfidf_vector(target_tfidf_tokens, idf)

        max_similarity = 0.0
        matches: list[PlagiarismSourceMatch] = []

        for doc, doc_tfidf_tokens in zip(eligible_corpus, corpus_tfidf_tokens, strict=True):
            if not doc.text.strip():
                continue

            doc_vec = build_tfidf_vector(doc_tfidf_tokens, idf)
            tfidf_cos = cosine_similarity(target_vec, doc_vec)

            doc_raw_tokens = tokenize_raw_words(doc.text)
            doc_shingles = extract_word_shingles(doc_raw_tokens, n=SHINGLE_SIZE)
            has_shingles = bool(target_shingles) and bool(doc_shingles)
            shingle_jacc = jaccard_similarity(target_shingles, doc_shingles)

            combined = compute_combined_similarity(
                tfidf_cosine=tfidf_cos,
                shingle_jaccard=shingle_jacc,
                has_shingles=has_shingles,
            )
            pair_score = round(max(0.0, min(100.0, combined * 100.0)), 2)

            if pair_score > max_similarity:
                max_similarity = pair_score

            if pair_score > 0.0:
                excerpts = extract_matched_excerpts(
                    target_text,
                    doc.text,
                    shingle_size=SHINGLE_SIZE,
                )
                matches.append(
                    PlagiarismSourceMatch(
                        document_id=doc.document_id,
                        similarity_score=pair_score,
                        matched_excerpts=excerpts,
                    )
                )

        matches.sort(key=lambda item: (-item.similarity_score, item.document_id))
        overall_score = round(max(0.0, min(100.0, max_similarity)), 2)
        return PlagiarismCheckResult(
            similarity_score=overall_score,
            matches=matches,
        )
