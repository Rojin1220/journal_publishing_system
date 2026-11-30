"""Pluggable ORCID public lookup adapter and HTTP client implementation."""

from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.core.errors import BadGatewayError, BadRequestError, NotFoundError
from app.core.orcid import normalize_orcid


class OrcidProfile(BaseModel):
    """Normalized researcher metadata retrieved from the ORCID Public API."""

    orcid: str
    given_name: str | None = None
    family_name: str | None = None
    credit_name: str | None = None
    full_name: str | None = None
    affiliation: str | None = None
    keywords: list[str] = Field(default_factory=list)
    profile_url: str


class OrcidLookupAdapter(ABC):
    """Abstract interface for resolving researcher metadata by ORCID identifier."""

    @abstractmethod
    def lookup_orcid(self, orcid: str) -> OrcidProfile:
        """Validate the ORCID checksum and fetch normalized public profile metadata."""


def _extract_nested_value(container: Any, *keys: str) -> str | None:
    """Safely traverse nested dicts from ORCID JSON payloads and return a stripped string."""
    current = container
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    if isinstance(current, str):
        stripped = current.strip()
        return stripped or None
    return None


def _extract_latest_affiliation(record_payload: dict[str, Any]) -> str | None:
    """Extract the most prominent current or recent employment organization name."""
    groups = (
        record_payload.get("activities-summary", {})
        .get("employments", {})
        .get("affiliation-group", [])
    )
    if not isinstance(groups, list):
        return None

    fallback_org: str | None = None
    for group in groups:
        if not isinstance(group, dict):
            continue
        summaries = group.get("summaries", [])
        if not isinstance(summaries, list):
            continue
        for entry in summaries:
            summary = entry.get("employment-summary") if isinstance(entry, dict) else None
            if not isinstance(summary, dict):
                continue
            org_name = _extract_nested_value(summary, "organization", "name")
            if not org_name:
                continue
            if summary.get("end-date") is None:
                return org_name
            if fallback_org is None:
                fallback_org = org_name

    return fallback_org


def _extract_keywords(record_payload: dict[str, Any]) -> list[str]:
    """Extract deduplicated research keywords from an ORCID record payload."""
    raw_keywords = (
        record_payload.get("person", {})
        .get("keywords", {})
        .get("keyword", [])
    )
    if not isinstance(raw_keywords, list):
        return []

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_keywords:
        content = _extract_nested_value(item, "content")
        if not content:
            continue
        key = content.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(content)
    return cleaned


class OrcidClient(OrcidLookupAdapter):
    """HTTP adapter for querying the ORCID Public API v3.0."""

    def __init__(
        self,
        *,
        base_url: str = "https://pub.orcid.org/v3.0",
        timeout_seconds: float = 10.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._external_client = http_client

    def _build_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            headers={
                "Accept": "application/json",
                "User-Agent": "ScholarlyJournalBackend/0.1.0",
            },
        )

    def lookup_orcid(self, orcid: str) -> OrcidProfile:
        """Validate ORCID checksum, query ORCID Public API, and map the response."""
        try:
            canonical_orcid = normalize_orcid(orcid)
        except ValueError as exc:
            raise BadRequestError(str(exc), code="invalid_orcid") from exc

        endpoint = f"/{canonical_orcid}/record"

        try:
            if self._external_client is not None:
                response = self._external_client.get(
                    f"{self.base_url}{endpoint}",
                    headers={"Accept": "application/json"},
                )
            else:
                with self._build_client() as client:
                    response = client.get(endpoint)
        except httpx.TimeoutException as exc:
            raise BadGatewayError(
                f"ORCID lookup timed out for '{canonical_orcid}'.",
                code="orcid_upstream_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise BadGatewayError(
                f"Failed to communicate with ORCID Public API for '{canonical_orcid}'.",
                code="orcid_upstream_error",
            ) from exc

        if response.status_code == 404:
            raise NotFoundError(
                f"ORCID record '{canonical_orcid}' was not found.",
                code="orcid_not_found",
            )

        if response.status_code >= 400:
            raise BadGatewayError(
                f"ORCID Public API returned HTTP {response.status_code} for '{canonical_orcid}'.",
                code="orcid_upstream_error",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise BadGatewayError(
                "ORCID Public API returned malformed JSON.",
                code="orcid_invalid_payload",
            ) from exc

        if not isinstance(payload, dict):
            raise BadGatewayError(
                "ORCID Public API returned an unexpected payload structure.",
                code="orcid_invalid_payload",
            )

        return self._parse_record(canonical_orcid, payload)

    @staticmethod
    def _parse_record(canonical_orcid: str, payload: dict[str, Any]) -> OrcidProfile:
        name_block = payload.get("person", {}).get("name", {})
        given_name = _extract_nested_value(name_block, "given-names", "value")
        family_name = _extract_nested_value(name_block, "family-name", "value")
        credit_name = _extract_nested_value(name_block, "credit-name", "value")

        if credit_name:
            full_name: str | None = credit_name
        elif given_name and family_name:
            full_name = f"{given_name} {family_name}"
        else:
            full_name = given_name or family_name

        return OrcidProfile(
            orcid=canonical_orcid,
            given_name=given_name,
            family_name=family_name,
            credit_name=credit_name,
            full_name=full_name,
            affiliation=_extract_latest_affiliation(payload),
            keywords=_extract_keywords(payload),
            profile_url=f"https://orcid.org/{canonical_orcid}",
        )