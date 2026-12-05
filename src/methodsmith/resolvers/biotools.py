"""Resolver for the ELIXIR bio.tools registry REST API."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from methodsmith.models import ConfidenceLevel
from methodsmith.resolvers._http import (
    CachedHttpClient,
    url_quote_segment,
    validate_tool_identifier,
)


class BioToolsPublication(BaseModel):
    """Single publication entry from a bio.tools tool record.

    Attributes:
        doi: Publication DOI string.
        pub_type: Role tags from bio.tools (for example ``["Primary"]``).
        note: Optional publication title/note from bio.tools.
    """

    doi: str
    pub_type: list[str] = Field(default_factory=list)
    note: str | None = None

    @property
    def is_primary(self) -> bool:
        """Return True if bio.tools marks this publication as ``Primary``."""
        return any(item.strip().lower() == "primary" for item in self.pub_type)


class BioToolsResult(BaseModel):
    """Resolved tool record and publication DOIs from bio.tools.

    Attributes:
        canonical_name: Official tool name in bio.tools.
        homepage: Tool homepage URL.
        biotools_id: Canonical bio.tools ID.
        licence: SPDX or licence string from bio.tools.
        confidence: Confidence of the name/ID match.
        publications: Extracted publications carrying DOIs.
        alternatives: Candidate matches when search is ambiguous.
        source_url: API URL queried.
        retrieved_on: UTC date when the response was retrieved.
    """

    canonical_name: str
    homepage: str | None = None
    biotools_id: str
    licence: str | None = None
    confidence: ConfidenceLevel
    publications: list[BioToolsPublication] = Field(default_factory=list)
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    source_url: str
    retrieved_on: date


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _parse_entry(
    payload: dict[str, Any],
    confidence: ConfidenceLevel,
    source_url: str,
    retrieved_on: date,
    alternatives: list[dict[str, Any]] | None = None,
) -> BioToolsResult | None:
    biotools_id = payload.get("biotoolsID")
    name = payload.get("name")
    if not isinstance(biotools_id, str) or not biotools_id.strip():
        return None
    canonical = name.strip() if isinstance(name, str) and name.strip() else biotools_id
    homepage = (
        payload["homepage"].strip()
        if isinstance(payload.get("homepage"), str) and payload["homepage"].strip()
        else None
    )
    licence = (
        payload["license"].strip()
        if isinstance(payload.get("license"), str) and payload["license"].strip()
        else None
    )

    publications: list[BioToolsPublication] = []
    seen_dois: set[str] = set()
    raw_pubs = payload.get("publication")
    if isinstance(raw_pubs, list):
        for pub in raw_pubs:
            if not isinstance(pub, dict):
                continue
            doi = pub.get("doi")
            if not isinstance(doi, str) or not doi.strip():
                continue
            clean_doi = doi.strip()
            if clean_doi.lower() in seen_dois:
                continue
            seen_dois.add(clean_doi.lower())
            pub_types = [
                str(t).strip()
                for t in (pub.get("type") or [])
                if isinstance(t, str) and t.strip()
            ]
            note = (
                pub["note"].strip()
                if isinstance(pub.get("note"), str) and pub["note"].strip()
                else None
            )
            publications.append(
                BioToolsPublication(doi=clean_doi, pub_type=pub_types, note=note)
            )

    return BioToolsResult(
        canonical_name=canonical,
        homepage=homepage,
        biotools_id=biotools_id.strip(),
        licence=licence,
        confidence=confidence,
        publications=publications,
        alternatives=alternatives or [],
        source_url=source_url,
        retrieved_on=retrieved_on,
    )


def resolve_biotools(
    name: str,
    biotools_id: str | None,
    http: CachedHttpClient,
) -> BioToolsResult | None:
    """Resolve a tool against the ``bio.tools`` REST API.

    Tries direct ID lookup first (using ``biotools_id`` if provided, else the
    tool name), then falls back to strict search scoring when direct lookup
    returns 404.

    Args:
        name: Tool name to resolve.
        biotools_id: Known bio.tools identifier from upstream recipe metadata.
        http: Cached HTTP client instance.

    Returns:
        ``BioToolsResult`` when a credible match is found, otherwise ``None``.
    """
    safe_name = validate_tool_identifier(name)
    lookup_id = (
        validate_tool_identifier(biotools_id) if biotools_id else safe_name.lower()
    )
    direct_url = (
        f"https://bio.tools/api/tool/{url_quote_segment(lookup_id)}?format=json"
    )
    direct_entry = http.fetch_json("biotools_tool", lookup_id.lower(), direct_url)

    if direct_entry is not None and isinstance(direct_entry.payload, dict):
        return _parse_entry(
            direct_entry.payload,
            confidence=ConfidenceLevel.HIGH,
            source_url=direct_url,
            retrieved_on=direct_entry.retrieved_on,
        )

    # Search fallback when direct ID lookup returns 404
    search_url = (
        f"https://bio.tools/api/tool/?q={url_quote_segment(safe_name)}&format=json"
    )
    search_entry = http.fetch_json("biotools_search", safe_name.lower(), search_url)
    if search_entry is None or not isinstance(search_entry.payload, dict):
        return None

    candidates = search_entry.payload.get("list")
    if not isinstance(candidates, list) or not candidates:
        return None

    target_slug = _slug(safe_name)
    exact_matches: list[dict[str, Any]] = []
    slug_matches: list[dict[str, Any]] = []

    for item in candidates:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("biotoolsID") or "").strip()
        item_name = str(item.get("name") or "").strip()
        if (
            item_id.lower() == safe_name.lower()
            or item_name.lower() == safe_name.lower()
        ):
            exact_matches.append(item)
        elif _slug(item_id) == target_slug or _slug(item_name) == target_slug:
            slug_matches.append(item)

    if len(exact_matches) == 1:
        return _parse_entry(
            exact_matches[0],
            confidence=ConfidenceLevel.MEDIUM,
            source_url=search_url,
            retrieved_on=search_entry.retrieved_on,
        )

    pool = exact_matches if len(exact_matches) > 1 else slug_matches
    if not pool:
        return None

    alternatives = [
        {
            "canonical_name": str(c.get("name") or c.get("biotoolsID") or ""),
            "biotools_id": str(c.get("biotoolsID") or ""),
            "homepage": c.get("homepage"),
        }
        for c in pool[1:5]
    ]
    return _parse_entry(
        pool[0],
        confidence=ConfidenceLevel.LOW,
        source_url=search_url,
        retrieved_on=search_entry.retrieved_on,
        alternatives=alternatives,
    )
