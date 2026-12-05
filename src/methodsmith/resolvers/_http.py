"""Safe cached HTTP client and outbound identifier validation."""

from __future__ import annotations

import contextlib
import os
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from methodsmith import __version__
from methodsmith.cache import CacheEntry, DiskCache

_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9._+-]{1,128}$")
_DOI_RE = re.compile(r"^10\.\d{4,9}/[^\s\"'<>]{1,200}$")
_GITHUB_REPO_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git|/.*)?$"
)
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRIES = 2
_MAX_RETRY_DELAY_SECONDS = 3.0


class UpstreamUnavailableError(Exception):
    """Raised when an upstream metadata service fails or times out."""


class OfflineMissError(Exception):
    """Raised when offline mode encounters a cache miss."""


def build_user_agent() -> str:
    """Build a descriptive User-Agent header, including optional polite-pool email.

    Returns:
        Descriptive User-Agent string compliant with Crossref polite-pool norms.
    """
    base = f"methodsmith/{__version__} (https://github.com/ChijiokeUhegwu/methodsmith)"
    email = os.environ.get("METHODSMITH_CONTACT_EMAIL", "").strip()
    if email and "@" in email and "\n" not in email and "\r" not in email:
        return f"{base}; mailto:{email}"
    return base


def validate_tool_identifier(name: str) -> str:
    """Validate that a tool identifier is safe to send to external APIs.

    Enforces ``FR-035`` by rejecting paths, file contents, whitespace, and
    control characters before any outbound request is constructed.

    Args:
        name: Raw tool name or bio.tools identifier.

    Returns:
        Validated identifier string.

    Raises:
        ValueError: If the identifier contains unsafe or non-identifier characters.
    """
    cleaned = name.strip()
    if not cleaned or not _TOOL_NAME_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Unsafe or invalid tool identifier: {name!r}")
    return cleaned


def validate_doi(doi: str) -> str:
    """Normalise and validate a DOI string before querying Crossref.

    Args:
        doi: Raw DOI or ``https://doi.org/...`` string.

    Returns:
        Normalised DOI string (``10.xxxx/...``).

    Raises:
        ValueError: If the string is not a valid DOI.
    """
    cleaned = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "DOI:"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    if not _DOI_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Invalid DOI identifier: {doi!r}")
    return cleaned


def extract_github_slug(url: str | None) -> tuple[str, str] | None:
    """Extract ``(owner, repo)`` from a public GitHub URL, or return None."""
    if not url:
        return None
    match = _GITHUB_REPO_RE.match(url.strip())
    if not match:
        return None
    owner, repo = match.group(1), match.group(2)
    if ".." in owner or ".." in repo:
        return None
    return owner, repo


def url_quote_segment(value: str) -> str:
    """URL-encode a validated identifier for safe inclusion in a URL path."""
    return quote(value, safe="")


class CachedHttpClient:
    """HTTP GET wrapper routing all external calls through ``DiskCache``.

    Args:
        cache: DiskCache instance used for caching and offline checks.
        client: Optional pre-configured ``httpx.Client`` (primarily for tests).
        timeout_seconds: Per-request HTTP timeout in seconds.
    """

    def __init__(
        self,
        cache: DiskCache,
        client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.cache = cache
        self._external_client = client
        self._owned_client: httpx.Client | None = None
        self._timeout = timeout_seconds
        self._headers = {
            "User-Agent": build_user_agent(),
            "Accept": "application/json, text/plain, */*",
        }

    def __enter__(self) -> CachedHttpClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the internally owned ``httpx.Client`` if one was created."""
        if self._owned_client is not None:
            self._owned_client.close()
            self._owned_client = None

    def _get_client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        if self._owned_client is None:
            self._owned_client = httpx.Client(
                headers=self._headers,
                timeout=self._timeout,
                follow_redirects=True,
            )
        return self._owned_client

    def fetch_json(self, namespace: str, key: str, url: str) -> CacheEntry | None:
        """Fetch JSON from cache or upstream URL, returning None on 404.

        Args:
            namespace: Cache namespace name.
            key: Normalised lookup key (identifier only).
            url: Target public API URL.

        Returns:
            ``CacheEntry`` on HTTP 200, or ``None`` on HTTP 404.

        Raises:
            OfflineMissError: In offline mode when the cache has no entry.
            UpstreamUnavailableError: On network errors, timeouts, 5xx/429
                exhaustion, or malformed JSON responses.
        """
        return self._fetch(namespace=namespace, key=key, url=url, expect_json=True)

    def fetch_text(self, namespace: str, key: str, url: str) -> CacheEntry | None:
        """Fetch plain text/YAML from cache or upstream URL, returning None on 404.

        Args:
            namespace: Cache namespace name.
            key: Normalised lookup key (identifier only).
            url: Target public raw file URL.

        Returns:
            ``CacheEntry`` on HTTP 200, or ``None`` on HTTP 404.

        Raises:
            OfflineMissError: In offline mode when the cache has no entry.
            UpstreamUnavailableError: On network errors, timeouts, or 5xx/429.
        """
        return self._fetch(namespace=namespace, key=key, url=url, expect_json=False)

    def _fetch(
        self,
        namespace: str,
        key: str,
        url: str,
        expect_json: bool,
    ) -> CacheEntry | None:
        cached = self.cache.get(namespace, key)
        if cached is not None:
            if cached.status_code == 404:
                return None
            return cached

        if self.cache.offline:
            raise OfflineMissError(
                f"Offline mode enabled and cache missed for {namespace}:{key}."
            )

        response = self._request_with_backoff(url)
        if response.status_code == 404:
            self.cache.set(namespace, key, payload=None, status_code=404)
            return None

        if response.status_code != 200:
            raise UpstreamUnavailableError(
                f"Upstream returned status {response.status_code} for {url}."
            )

        payload: Any
        if expect_json:
            try:
                payload = response.json()
            except ValueError as exc:
                raise UpstreamUnavailableError(
                    f"Malformed JSON response from {url}."
                ) from exc
        else:
            payload = response.text

        return self.cache.set(namespace, key, payload=payload, status_code=200)

    def _request_with_backoff(self, url: str) -> httpx.Response:
        client = self._get_client()
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES + 1):
            try:
                resp = client.get(url, headers=self._headers)
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < _MAX_RETRIES:
                    time.sleep(min(0.5 * (2**attempt), _MAX_RETRY_DELAY_SECONDS))
                    continue
                raise UpstreamUnavailableError(
                    f"Network error contacting {url}: {exc}"
                ) from exc

            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < _MAX_RETRIES:
                retry_after = resp.headers.get("Retry-After")
                delay = 0.5 * (2**attempt)
                if retry_after:
                    with contextlib.suppress(ValueError):
                        delay = float(retry_after)
                time.sleep(min(max(delay, 0.1), _MAX_RETRY_DELAY_SECONDS))
                continue

            return resp

        raise UpstreamUnavailableError(
            f"Failed to contact {url}: {last_exc}"
        )  # pragma: no cover
