"""Unit tests for ISO 7064 Mod 11-2 ORCID checksum validation and OrcidClient adapter."""

import httpx
import pytest

from app.adapters.orcid import OrcidClient, OrcidProfile
from app.core.orcid import compute_orcid_check_digit, is_valid_orcid, normalize_orcid


class TestOrcidChecksumValidation:
    """Tests for ISO/IEC 7064 Mod 11-2 checksum computation and normalization."""

    @pytest.mark.parametrize(
        ("base_digits", "expected_check"),
        [
            ("000000021825009", "7"),  # Josiah Carberry (official ORCID sandbox example)
            ("000000015109370", "0"),
            ("000000021694233", "X"),  # Check digit 'X' (remainder result == 10)
            ("000000031415926", "9"),
        ],
    )
    def test_compute_orcid_check_digit(self, base_digits: str, expected_check: str) -> None:
        assert compute_orcid_check_digit(base_digits) == expected_check

    @pytest.mark.parametrize(
        "bad_base",
        [
            "",
            "1234",
            "0000000218250097",
            "00000002182500A",
            "²" * 15,  # Non-ASCII superscript digits must be rejected
            "０００００００２１８２５００９",  # Full-width Unicode digits must be rejected
        ],
    )
    def test_compute_orcid_check_digit_rejects_invalid_base(self, bad_base: str) -> None:
        with pytest.raises(ValueError):
            compute_orcid_check_digit(bad_base)

    @pytest.mark.parametrize(
        ("raw_input", "expected_canonical"),
        [
            ("0000-0002-1825-0097", "0000-0002-1825-0097"),
            ("  0000-0002-1825-0097  ", "0000-0002-1825-0097"),
            ("0000000218250097", "0000-0002-1825-0097"),
            ("https://orcid.org/0000-0002-1825-0097", "0000-0002-1825-0097"),
            ("http://www.orcid.org/0000-0002-1694-233x/", "0000-0002-1694-233X"),
            ("https://sandbox.orcid.org/0000-0002-1694-233X", "0000-0002-1694-233X"),
        ],
    )
    def test_normalize_orcid_valid_formats(
        self, raw_input: str, expected_canonical: str
    ) -> None:
        assert normalize_orcid(raw_input) == expected_canonical
        assert is_valid_orcid(raw_input) is True

    @pytest.mark.parametrize(
        "invalid_orcid",
        [
            "",
            "   ",
            "not-an-orcid",
            "0000-0002-1825-0098",  # Bad check digit (should be 7)
            "0000-0002-1825-009X",  # Bad check digit 'X'
            "0000-0002-1694-2331",  # Bad check digit (should be X)
            "0000-0002-1825-009",   # Too short
            "0000-0002-1825-00971", # Too long
            "0000_0002_1825_0097",  # Wrong delimiter
            "https://example.com/0000-0002-1825-0097",  # Wrong host
            "0000-0002-1825-0097/",  # Trailing slash without URL prefix
            "https://orcid.org/0000-0002-1825-0097///",  # Multiple trailing slashes
            "００００-０００２-１８２５-００９7",  # Full-width Unicode digits
        ],
    )
    def test_normalize_orcid_rejects_invalid_or_bad_checksum(self, invalid_orcid: str) -> None:
        with pytest.raises(ValueError):
            normalize_orcid(invalid_orcid)
        assert is_valid_orcid(invalid_orcid) is False

    def test_is_valid_orcid_handles_none(self) -> None:
        assert is_valid_orcid(None) is False


class TestOrcidClientAdapter:
    """Tests for OrcidClient public lookup adapter using mocked httpx transport."""

    @staticmethod
    def _make_client(handler, *, enabled: bool = True) -> OrcidClient:
        transport = httpx.MockTransport(handler)
        http_client = httpx.Client(transport=transport)
        return OrcidClient(
            enabled=enabled,
            base_url="https://pub.orcid.org/v3.0",
            timeout_seconds=5.0,
            http_client=http_client,
        )

    def test_lookup_orcid_disabled_by_default_returns_offline_fallback(self) -> None:
        called = False

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={})

        transport = httpx.MockTransport(handler)
        http_client = httpx.Client(transport=transport)
        client = OrcidClient(http_client=http_client)  # enabled defaults to False

        profile = client.lookup_orcid("https://orcid.org/0000-0002-1825-0097")

        assert called is False
        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is False
        assert profile.name is None
        assert profile.affiliation is None
        assert profile.affiliations == []
        assert profile.keywords == []
        assert profile.profile_url == "https://orcid.org/0000-0002-1825-0097"

    def test_lookup_orcid_success_parses_profile_and_affiliations(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v3.0/0000-0002-1825-0097/record"
            assert request.headers["Accept"] == "application/json"
            return httpx.Response(
                200,
                json={
                    "person": {
                        "name": {
                            "given-names": {"value": "Josiah"},
                            "family-name": {"value": "Carberry"},
                            "credit-name": {"value": "J. S. Carberry"},
                        },
                        "keywords": {
                            "keyword": [
                                {"content": "Psychoceramics"},
                                {"content": "psychoceramics"},  # duplicate case-insensitive
                                {"content": "   "},
                                {"content": "Epistemology"},
                            ]
                        },
                    },
                    "activities-summary": {
                        "employments": {
                            "affiliation-group": [
                                {
                                    "summaries": [
                                        {
                                            "employment-summary": {
                                                "organization": {"name": "Former University"},
                                                "end-date": {"year": {"value": "2018"}},
                                            }
                                        }
                                    ]
                                },
                                {
                                    "summaries": [
                                        {
                                            "employment-summary": {
                                                "organization": {"name": "Brown University"},
                                                "end-date": None,
                                            }
                                        }
                                    ]
                                },
                            ]
                        }
                    },
                },
            )

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("https://orcid.org/0000-0002-1825-0097")

        assert isinstance(profile, OrcidProfile)
        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is True
        assert profile.name == "J. S. Carberry"
        assert profile.given_name == "Josiah"
        assert profile.family_name == "Carberry"
        assert profile.credit_name == "J. S. Carberry"
        assert profile.affiliation == "Brown University"
        assert profile.affiliations == ["Former University", "Brown University"]
        assert profile.keywords == ["Psychoceramics", "Epistemology"]
        assert profile.profile_url == "https://orcid.org/0000-0002-1825-0097"

    def test_lookup_orcid_falls_back_to_given_and_family_name(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "person": {
                        "name": {
                            "given-names": {"value": "Ada"},
                            "family-name": {"value": "Lovelace"},
                            "credit-name": None,
                        },
                        "keywords": {"keyword": []},
                    },
                    "activities-summary": {"employments": {"affiliation-group": []}},
                },
            )

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1694-233X")

        assert profile.verified_online is True
        assert profile.name == "Ada Lovelace"
        assert profile.affiliation is None
        assert profile.affiliations == []
        assert profile.keywords == []

    @pytest.mark.parametrize(
        "null_payload",
        [
            {"person": None, "activities-summary": None},
            {"person": {"name": None, "keywords": None}, "activities-summary": {"employments": None}},
            {
                "person": {"name": {"given-names": None, "family-name": None, "credit-name": None}},
                "activities-summary": {
                    "employments": {
                        "affiliation-group": [
                            None,
                            {"summaries": None},
                            {"summaries": [None, {"employment-summary": None}]},
                        ]
                    }
                },
            },
        ],
    )
    def test_lookup_orcid_handles_null_json_sections_gracefully(
        self, null_payload: dict
    ) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=null_payload)

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1825-0097")

        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is True
        assert profile.name is None
        assert profile.affiliation is None
        assert profile.affiliations == []
        assert profile.keywords == []

    def test_lookup_orcid_rejects_bad_checksum_before_http_call(self) -> None:
        called = False

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={})

        client = self._make_client(handler, enabled=True)
        with pytest.raises(ValueError, match="Invalid ORCID checksum"):
            client.lookup_orcid("0000-0002-1825-0090")

        assert called is False

    def test_lookup_orcid_not_found_returns_offline_fallback(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"response-code": 404})

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1825-0097")

        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is False
        assert profile.name is None
        assert profile.affiliations == []

    def test_lookup_orcid_upstream_503_returns_offline_fallback(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="Service Unavailable")

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1825-0097")

        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is False
        assert profile.name is None
        assert profile.affiliations == []

    def test_lookup_orcid_timeout_returns_offline_fallback(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Timed out", request=request)

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1825-0097")

        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is False
        assert profile.name is None
        assert profile.affiliations == []

    def test_lookup_orcid_malformed_json_returns_offline_fallback(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"{not-valid-json")

        client = self._make_client(handler, enabled=True)
        profile = client.lookup_orcid("0000-0002-1825-0097")

        assert profile.orcid == "0000-0002-1825-0097"
        assert profile.verified_online is False
        assert profile.name is None
        assert profile.affiliations == []