"""Resolver for Crossref REST API (DOI bibliographic metadata lookup)."""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

from methodsmith.citations.formatters import BibMetadata
from methodsmith.resolvers._http import CachedHttpClient, validate_doi


def _extract_year(message: dict[str, Any]) -> int | None:
    for field in ("published-print", "published-online", "issued", "created"):
        block = message.get(field)
        if not isinstance(block, dict):
            continue
        date_parts = block.get("date-parts")
        if (
            isinstance(date_parts, list)
            and date_parts
            and isinstance(date_parts[0], list)
            and date_parts[0]
            and isinstance(date_parts[0][0], int)
        ):
            return int(date_parts[0][0])
    return None


def _extract_authors(message: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    raw_authors = message.get("author")
    if not isinstance(raw_authors, list):
        return authors
    for item in raw_authors:
        if not isinstance(item, dict):
            continue
        family = item.get("family")
        given = item.get("given")
        org = item.get("name")
        if isinstance(family, str) and family.strip():
            if isinstance(given, str) and given.strip():
                authors.append(f"{family.strip()}, {given.strip()}")
            else:
                authors.append(family.strip())
        elif isinstance(org, str) and org.strip():
            authors.append(org.strip())
    return authors


def parse_crossref_work(message: dict[str, Any], doi: str) -> BibMetadata:
    """Convert a Crossref ``/works/{doi}`` ``message`` dict into ``BibMetadata``.

    Args:
        message: Crossref work message dictionary.
        doi: Normalised DOI string.

    Returns:
        Populated ``BibMetadata`` record containing only verified Crossref fields.
    """
    titles = message.get("title")
    title = (
        str(titles[0]).strip()
        if isinstance(titles, list) and titles and isinstance(titles[0], str)
        else None
    )

    containers = message.get("container-title")
    journal = (
        str(containers[0]).strip()
        if isinstance(containers, list)
        and containers
        and isinstance(containers[0], str)
        else None
    )

    pages_raw = message.get("page") or message.get("article-number")
    pages = (
        str(pages_raw).strip()
        if isinstance(pages_raw, str) and pages_raw.strip()
        else None
    )

    return BibMetadata(
        doi=str(message.get("DOI") or doi).strip(),
        title=title,
        authors=_extract_authors(message),
        journal=journal,
        year=_extract_year(message),
        volume=str(message["volume"]).strip() if message.get("volume") else None,
        issue=str(message["issue"]).strip() if message.get("issue") else None,
        pages=pages,
        url=str(message.get("URL") or f"https://doi.org/{doi}").strip(),
        work_type=str(message.get("type") or "article").strip(),
    )


def resolve_crossref_doi(
    doi: str,
    http: CachedHttpClient,
) -> tuple[BibMetadata | None, date | None, str]:
    """Fetch verified bibliographic metadata for a known DOI from Crossref.

    Crossref is used solely for verification and formatting of DOIs discovered
    by earlier sources, never for search or discovery.

    Args:
        doi: Discovered DOI string.
        http: Cached HTTP client instance.

    Returns:
        Tuple of ``(BibMetadata or None, retrieval date or None, endpoint URL)``.
    """
    clean_doi = validate_doi(doi)
    encoded = quote(clean_doi, safe="/")
    url = f"https://api.crossref.org/works/{encoded}"
    entry = http.fetch_json("crossref", clean_doi.lower(), url)
    if entry is None or not isinstance(entry.payload, dict):
        return None, None, url

    message = entry.payload.get("message")
    if not isinstance(message, dict):
        return None, None, url

    return parse_crossref_work(message, clean_doi), entry.retrieved_on, url
