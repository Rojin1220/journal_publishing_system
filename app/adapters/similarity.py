"""Pure-Python deterministic text-similarity core (TF-IDF cosine + word n-gram shingles).

Designed with Python standard library only (zero external ML/numpy dependencies) so both
local plagiarism screening (ticket 09) and AI journal/editor/reviewer matching (ticket 10a)
can reuse the exact same tokenization, smooth IDF weighting, and cosine similarity routines.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import re
from typing import TypeVar

_T = TypeVar("_T")

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

# Compact domain-neutral English stopword list for TF-IDF term weighting.
ENGLISH_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "however",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "may",
        "me",
        "might",
        "more",
        "most",
        "must",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "same",
        "shall",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    }
)


@dataclass(frozen=True)
class TfidfMatch:
    """Deterministic TF-IDF similarity result for a single ranked candidate document."""

    candidate_id: str
    cosine_score: float
    similarity_percent: float
    matched_terms: list[str]


def tokenize_raw_words(text: str) -> list[str]:
    """Extract lowercase alphanumeric/Unicode word tokens preserving stopwords and order."""
    if not text:
        return []
    return _WORD_RE.findall(text.lower())


def tokenize_words(
    text: str,
    *,
    remove_stopwords: bool = True,
    min_length: int = 2,
) -> list[str]:
    """Extract normalized tokens suitable for TF-IDF indexing and topic matching."""
    raw = tokenize_raw_words(text)
    if not raw:
        return []

    filtered_len = [token for token in raw if len(token) >= min_length]
    if not filtered_len:
        return raw

    if not remove_stopwords:
        return filtered_len

    non_stop = [token for token in filtered_len if token not in ENGLISH_STOPWORDS]
    return non_stop if non_stop else filtered_len


def compute_idf(tokenized_documents: Sequence[Sequence[str]]) -> dict[str, float]:
    """Compute smooth inverse document frequency: log((1 + N) / (1 + df)) + 1.0."""
    n_docs = len(tokenized_documents)
    if n_docs == 0:
        return {}

    doc_freq: Counter[str] = Counter()
    for tokens in tokenized_documents:
        for term in set(tokens):
            doc_freq[term] += 1

    return {
        term: math.log((1.0 + n_docs) / (1.0 + df)) + 1.0
        for term, df in doc_freq.items()
    }


def build_tfidf_vector(
    tokens: Sequence[str],
    idf: Mapping[str, float],
    *,
    default_idf: float = 1.0,
) -> dict[str, float]:
    """Convert a token sequence into a sparse TF-IDF vector using the provided IDF table."""
    if not tokens:
        return {}
    counts = Counter(tokens)
    return {
        term: float(count) * idf.get(term, default_idf)
        for term, count in counts.items()
    }


def cosine_similarity(
    vec_a: Mapping[str, float],
    vec_b: Mapping[str, float],
) -> float:
    """Compute cosine similarity between two sparse non-negative feature vectors in [0.0, 1.0]."""
    if not vec_a or not vec_b:
        return 0.0

    # Iterate over the smaller mapping for speed.
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a

    dot_product = 0.0
    for term, weight_a in vec_a.items():
        weight_b = vec_b.get(term)
        if weight_b is not None:
            dot_product += weight_a * weight_b

    if dot_product <= 0.0:
        return 0.0

    norm_a = math.sqrt(sum(weight * weight for weight in vec_a.values()))
    norm_b = math.sqrt(sum(weight * weight for weight in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    score = dot_product / (norm_a * norm_b)
    return max(0.0, min(1.0, score))


def extract_word_shingles(tokens: Sequence[str], n: int = 5) -> set[tuple[str, ...]]:
    """Build the set of contiguous word n-gram shingles from an ordered token list."""
    if n <= 0 or len(tokens) < n:
        return set()
    return {tuple(tokens[index : index + n]) for index in range(len(tokens) - n + 1)}


def jaccard_similarity(set_a: set[_T], set_b: set[_T]) -> float:
    """Compute Jaccard similarity |A ∩ B| / |A ∪ B| in [0.0, 1.0]."""
    if not set_a or not set_b:
        return 0.0
    intersection_size = len(set_a.intersection(set_b))
    if intersection_size == 0:
        return 0.0
    union_size = len(set_a) + len(set_b) - intersection_size
    if union_size <= 0:
        return 0.0
    return max(0.0, min(1.0, intersection_size / union_size))


def compute_combined_similarity(
    *,
    tfidf_cosine: float,
    shingle_jaccard: float,
    has_shingles: bool,
    tfidf_weight: float = 0.6,
    shingle_weight: float = 0.4,
) -> float:
    """Blend TF-IDF cosine similarity and 5-gram shingle Jaccard similarity into [0.0, 1.0].

    When neither document is long enough to form word shingles, falls back cleanly to
    pure TF-IDF cosine similarity so short metadata fallbacks remain accurately scored.
    """
    if not has_shingles:
        return max(0.0, min(1.0, tfidf_cosine))
    blended = (tfidf_weight * tfidf_cosine) + (shingle_weight * shingle_jaccard)
    return max(0.0, min(1.0, blended))


def _truncate_excerpt(snippet: str, max_chars: int) -> str:
    collapsed = " ".join(snippet.split()).strip()
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max(1, max_chars - 3)].rstrip() + "..."


def extract_matched_excerpts(
    target_text: str,
    source_text: str,
    *,
    shingle_size: int = 5,
    max_excerpts: int = 3,
    max_excerpt_chars: int = 240,
) -> list[str]:
    """Extract deterministic matched passages from target_text overlapping with source_text."""
    if not target_text or not source_text or max_excerpts <= 0:
        return []

    source_raw_tokens = tokenize_raw_words(source_text)
    source_shingles = extract_word_shingles(source_raw_tokens, n=shingle_size)

    target_matches = list(_WORD_RE.finditer(target_text))
    target_raw_tokens = [m.group(0).lower() for m in target_matches]

    merged_spans: list[tuple[int, int]] = []
    if source_shingles and len(target_raw_tokens) >= shingle_size:
        for index in range(len(target_raw_tokens) - shingle_size + 1):
            shingle = tuple(target_raw_tokens[index : index + shingle_size])
            if shingle in source_shingles:
                span_start = index
                span_end = index + shingle_size
                if merged_spans and span_start <= merged_spans[-1][1]:
                    prev_start, prev_end = merged_spans[-1]
                    merged_spans[-1] = (prev_start, max(prev_end, span_end))
                else:
                    merged_spans.append((span_start, span_end))

    if merged_spans:
        candidates: list[tuple[int, int, str]] = []
        seen: set[str] = set()
        for span_start, span_end in merged_spans:
            char_start = target_matches[span_start].start()
            char_end = target_matches[span_end - 1].end()
            excerpt = _truncate_excerpt(target_text[char_start:char_end], max_excerpt_chars)
            lowered_key = excerpt.lower()
            if excerpt and lowered_key not in seen:
                seen.add(lowered_key)
                candidates.append((span_end - span_start, char_start, excerpt))

        # Prefer longer contiguous verbatim passages, tie-breaking by appearance order.
        candidates.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in candidates[:max_excerpts]]

    # Paraphrase fallback: pick target sentences sharing >= 3 non-stopword tokens with source.
    source_terms = set(tokenize_words(source_text, remove_stopwords=True))
    if not source_terms:
        return []

    sentence_hits: list[tuple[int, int, str]] = []
    seen_sentences: set[str] = set()
    for pos, raw_sentence in enumerate(_SENTENCE_SPLIT_RE.split(target_text)):
        cleaned = _truncate_excerpt(raw_sentence, max_excerpt_chars)
        if not cleaned:
            continue
        sentence_terms = set(tokenize_words(cleaned, remove_stopwords=True))
        overlap_count = len(sentence_terms.intersection(source_terms))
        lowered_key = cleaned.lower()
        if overlap_count >= 3 and lowered_key not in seen_sentences:
            seen_sentences.add(lowered_key)
            sentence_hits.append((overlap_count, pos, cleaned))

    sentence_hits.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in sentence_hits[:max_excerpts]]


def rank_candidates_by_tfidf(
    query_text: str,
    candidates: Sequence[tuple[str, str]],
    *,
    top_terms: int = 5,
) -> list[TfidfMatch]:
    """Rank candidate texts against query_text using deterministic smooth TF-IDF cosine similarity.

    Reusable foundation for journal recommendation, editor recommendation, and reviewer matching.
    """
    if not candidates:
        return []

    query_tokens = tokenize_words(query_text, remove_stopwords=True)
    candidate_tokens_list = [
        tokenize_words(candidate_text, remove_stopwords=True)
        for _, candidate_text in candidates
    ]

    idf = compute_idf([query_tokens, *candidate_tokens_list])
    query_vec = build_tfidf_vector(query_tokens, idf)

    results: list[TfidfMatch] = []
    for (candidate_id, _), cand_tokens in zip(candidates, candidate_tokens_list, strict=True):
        cand_vec = build_tfidf_vector(cand_tokens, idf)
        score = cosine_similarity(query_vec, cand_vec)
        shared_weights = [
            (query_vec[term] * cand_vec[term], term)
            for term in query_vec
            if term in cand_vec
        ]
        shared_weights.sort(key=lambda item: (-item[0], item[1]))
        matched_terms = [term for _, term in shared_weights[:top_terms]]
        results.append(
            TfidfMatch(
                candidate_id=candidate_id,
                cosine_score=score,
                similarity_percent=round(score * 100.0, 2),
                matched_terms=matched_terms,
            )
        )

    results.sort(key=lambda item: (-item.cosine_score, item.candidate_id))
    return results
