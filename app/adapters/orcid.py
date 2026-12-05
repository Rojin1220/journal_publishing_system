"""Pluggable ORCID public lookup adapter and HTTP client implementation."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.orcid import normalize_orcid


@dataclass(frozen=True)
class OrcidProfile:
    """Normalized researcher metadata retrieved from the ORCID Public API."""

    orcid: str
    profile_url: str
    verified_online: bool = False
    name: str | None = None
    given_name: str | None = None
    family_name: str | None = None
    credit_name: str | None = None
    affiliation: str | None = None
    affiliations: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


class OrcidLookupAdapter(ABC):
    """Abstract interface for resolving researcher metadata by ORCID identifier."""

    @abstractmethod
    def lookup_orcid(self, orcid: str) -> OrcidProfile:
        """Validate the ORCID checksum and fetch normalized public profile metadata."""


def _as_dict(value: Any) -> dict[str, Any]:
    """Return value if it is a dict, otherwise an empty dict (null-safe for JSON nulls)."""
    return value if isinstance(value, dict) else {}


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


def _extract_affiliations(record_payload: dict[str, Any]) -> tuple[str | None, list[str]]:
    """Extract primary (current/latest) affiliation and deduplicated affiliation list."""
    activities = _as_dict(record_payload.get("activities-summary"))
    employments = _as_dict(activities.get("employments"))
    groups = employments.get("affiliation-group")
    if not isinstance(groups, list):
        return None, []

    primary_current: str | None = None
    all_orgs: list[str] = []
    seen: set[str] = set()

    for group in groups:
        if not isinstance(group, dict):
            continue
        summaries = group.get("summaries")
        if not isinstance(summaries, list):
            continue
        for entry in summaries:
            summary = _as_dict(entry).get("employment-summary")
            if not isinstance(summary, dict):
                continue
            org_name = _extract_nested_value(summary, "organization", "name")
            if not org_name:
                continue

            key = org_name.lower()
            if key not in seen:
                seen.add(key)
                all_orgs.append(org_name)

            if summary.get("end-date") is None and primary_current is None:
                primary_current = org_name

    primary = primary_current or (all_orgs[0] if all_orgs else None)
    return primary, all_orgs


def _extract_keywords(record_payload: dict[str, Any]) -> list[str]:
    """Extract deduplicated research keywords from an ORCID record payload."""
    person = _as_dict(record_payload.get("person"))
    keywords_block = _as_dict(person.get("keywords"))
    raw_keywords = keywords_block.get("keyword")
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
    """HTTP adapter for querying the ORCID Public API v3.0 with offline-safe fallback."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        base_url: str = "https://pub.orcid.org/v3.0",
        timeout_seconds: float = 10.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.enabled = enabled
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

    @staticmethod
    def _offline_fallback(canonical_orcid: str) -> OrcidProfile:
        return OrcidProfile(
            orcid=canonical_orcid,
            profile_url=f"https://orcid.org/{canonical_orcid}",
            verified_online=False,
            name=None,
            given_name=None,
            family_name=None,
            credit_name=None,
            affiliation=None,
            affiliations=[],
            keywords=[],
        )

    def lookup_orcid(self, orcid: str) -> OrcidProfile:
        """Validate ORCID checksum locally and optionally enrich metadata from ORCID Public API."""
        canonical_orcid = normalize_orcid(orcid)

        if not self.enabled:
            return self._offline_fallback(canonical_orcid)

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
        except httpx.HTTPError:
            return self._offline_fallback(canonical_orcid)

        if response.status_code != 200:
            return self._offline_fallback(canonical_orcid)

        try:
            payload = response.json()
        except ValueError:
            return self._offline_fallback(canonical_orcid)

        if not isinstance(payload, dict):
            return self._offline_fallback(canonical_orcid)

        return self._parse_record(canonical_orcid, payload)

    @staticmethod
    def _parse_record(canonical_orcid: str, payload: dict[str, Any]) -> OrcidProfile:
        person = _as_dict(payload.get("person"))
        name_block = _as_dict(person.get("name"))
        given_name = _extract_nested_value(name_block, "given-names", "value")
        family_name = _extract_nested_value(name_block, "family-name", "value")
        credit_name = _extract_nested_value(name_block, "credit-name", "value")

        if credit_name:
            resolved_name: str | None = credit_name
        elif given_name and family_name:
            resolved_name = f"{given_name} {family_name}"
        else:
            resolved_name = given_name or family_name

        primary_affiliation, all_affiliations = _extract_affiliations(payload)

        return OrcidProfile(
            orcid=canonical_orcid,
            profile_url=f"https://orcid.org/{canonical_orcid}",
            verified_online=True,
            name=resolved_name,
            given_name=given_name,
            family_name=family_name,
            credit_name=credit_name,
            affiliation=primary_affiliation,
            affiliations=all_affiliations,
            keywords=_extract_keywords(payload),
        )