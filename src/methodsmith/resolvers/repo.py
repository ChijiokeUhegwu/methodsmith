"""Resolver for upstream repository citation files (``CITATION.cff`` and README)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import yaml
from pydantic import BaseModel, Field

from methodsmith.citations.formatters import BibMetadata
from methodsmith.resolvers._http import (
    CachedHttpClient,
    extract_github_slug,
    validate_doi,
)

_README_DOI_RE = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)(10\.\d{4,9}/[^\s\)\]>\"']+)",
    re.IGNORECASE,
)


class RepoCitationResult(BaseModel):
    """Citation DOIs and metadata extracted from a GitHub repository.

    Attributes:
        preferred_doi: Primary DOI from ``preferred-citation`` or top-level CFF.
        alternate_dois: Secondary DOIs from CFF ``identifiers`` or README.
        inline_metadata: Optional bibliographic fields parsed from ``CITATION.cff``.
        source: Source label (``citation-cff`` or ``repo-readme``).
        identifier: GitHub ``owner/repo`` identifier.
        source_url: Raw file URL fetched.
        retrieved_on: UTC date when the file was retrieved.
    """

    preferred_doi: str
    alternate_dois: list[str] = Field(default_factory=list)
    inline_metadata: BibMetadata | None = None
    source: str
    identifier: str
    source_url: str
    retrieved_on: date


def _cff_authors(raw_authors: Any) -> list[str]:
    authors: list[str] = []
    if not isinstance(raw_authors, list):
        return authors
    for item in raw_authors:
        if not isinstance(item, dict):
            continue
        family = item.get("family-names")
        given = item.get("given-names")
        name = item.get("name")
        if isinstance(family, str) and family.strip():
            if isinstance(given, str) and given.strip():
                authors.append(f"{family.strip()}, {given.strip()}")
            else:
                authors.append(family.strip())
        elif isinstance(name, str) and name.strip():
            authors.append(name.strip())
    return authors


def parse_citation_cff(
    raw_yaml: str,
    identifier: str,
    source_url: str,
    retrieved_on: date,
) -> RepoCitationResult | None:
    """Parse a ``CITATION.cff`` document into a ``RepoCitationResult``.

    Args:
        raw_yaml: Raw YAML text of ``CITATION.cff``.
        identifier: Repository identifier (``owner/repo``).
        source_url: Raw URL where ``CITATION.cff`` was fetched.
        retrieved_on: UTC retrieval date.

    Returns:
        ``RepoCitationResult`` when at least one valid DOI is found, else ``None``.
    """
    try:
        loaded: Any = yaml.safe_load(raw_yaml)
    except yaml.YAMLError:
        return None

    if not isinstance(loaded, dict):
        return None

    preferred_doi: str | None = None
    alternate_dois: list[str] = []
    inline_meta: BibMetadata | None = None

    pref = loaded.get("preferred-citation")
    if isinstance(pref, dict) and isinstance(pref.get("doi"), str):
        try:
            preferred_doi = validate_doi(pref["doi"])
        except ValueError:
            preferred_doi = None
        if preferred_doi is not None:
            year_raw = pref.get("year")
            year = int(year_raw) if isinstance(year_raw, int) else None
            start = pref.get("start")
            end = pref.get("end")
            pages: str | None = None
            if start is not None and end is not None and str(start) != str(end):
                pages = f"{start}-{end}"
            elif start is not None:
                pages = str(start)
            inline_meta = BibMetadata(
                doi=preferred_doi,
                title=str(pref["title"]).strip() if pref.get("title") else None,
                authors=_cff_authors(pref.get("authors")),
                journal=str(pref["journal"]).strip() if pref.get("journal") else None,
                year=year,
                volume=str(pref["volume"]) if pref.get("volume") is not None else None,
                issue=str(pref["issue"]) if pref.get("issue") is not None else None,
                pages=pages,
                url=f"https://doi.org/{preferred_doi}",
            )

    top_doi: str | None = None
    if isinstance(loaded.get("doi"), str):
        try:
            top_doi = validate_doi(loaded["doi"])
        except ValueError:
            top_doi = None

    if preferred_doi is None and top_doi is not None:
        preferred_doi = top_doi
        year_from_release: int | None = None
        date_rel = loaded.get("date-released")
        if isinstance(date_rel, date):
            year_from_release = date_rel.year
        elif (
            isinstance(date_rel, str) and len(date_rel) >= 4 and date_rel[:4].isdigit()
        ):
            year_from_release = int(date_rel[:4])
        inline_meta = BibMetadata(
            doi=preferred_doi,
            title=str(loaded["title"]).strip() if loaded.get("title") else None,
            authors=_cff_authors(loaded.get("authors")),
            year=year_from_release,
            url=f"https://doi.org/{preferred_doi}",
        )
    elif top_doi is not None and top_doi.lower() != (preferred_doi or "").lower():
        alternate_dois.append(top_doi)

    raw_idents = loaded.get("identifiers")
    if isinstance(raw_idents, list):
        for ident in raw_idents:
            if not isinstance(ident, dict):
                continue
            if str(ident.get("type", "")).lower() != "doi":
                continue
            val = ident.get("value")
            if not isinstance(val, str):
                continue
            try:
                norm_doi = validate_doi(val)
            except ValueError:
                continue
            if preferred_doi is None:
                preferred_doi = norm_doi
            elif (
                norm_doi.lower() != preferred_doi.lower()
                and norm_doi not in alternate_dois
            ):
                alternate_dois.append(norm_doi)

    if preferred_doi is None:
        return None

    return RepoCitationResult(
        preferred_doi=preferred_doi,
        alternate_dois=alternate_dois,
        inline_metadata=inline_meta,
        source="citation-cff",
        identifier=identifier,
        source_url=source_url,
        retrieved_on=retrieved_on,
    )


def _extract_readme_dois(markdown: str) -> list[str]:
    """Extract DOIs appearing inside Citation / Reference sections of README."""
    in_cite_section = False
    section_lines: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip().lower()
            in_cite_section = any(
                kw in heading for kw in ("cit", "reference", "paper", "acknowledg")
            )
            continue
        if in_cite_section:
            section_lines.append(line)

    search_text = "\n".join(section_lines) if section_lines else ""
    dois: list[str] = []
    for match in _README_DOI_RE.finditer(search_text):
        candidate = match.group(1).rstrip(".,;:")
        try:
            clean = validate_doi(candidate)
        except ValueError:
            continue
        if clean not in dois:
            dois.append(clean)
    return dois


def resolve_repo_citation(
    repo_urls: list[str],
    http: CachedHttpClient,
) -> RepoCitationResult | None:
    """Resolve citations from ``CITATION.cff`` or README in upstream GitHub repos.

    Called only when sources 1-3 fail to return a citation (PRD section 10).

    Args:
        repo_urls: Candidate URLs discovered from package metadata.
        http: Cached HTTP client instance.

    Returns:
        ``RepoCitationResult`` if a citation DOI is found, otherwise ``None``.
    """
    slugs: list[tuple[str, str]] = []
    for url in repo_urls:
        slug = extract_github_slug(url)
        if slug and slug not in slugs:
            slugs.append(slug)

    for owner, repo in slugs:
        identifier = f"{owner}/{repo}"
        for branch in ("HEAD", "main", "master"):
            cff_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/CITATION.cff"
            entry = http.fetch_text("repo_cff", f"{identifier}@{branch}", cff_url)
            if entry is not None and isinstance(entry.payload, str):
                parsed = parse_citation_cff(
                    entry.payload,
                    identifier=identifier,
                    source_url=cff_url,
                    retrieved_on=entry.retrieved_on,
                )
                if parsed is not None:
                    return parsed
                break

        for readme_name in ("README.md", "README.rst"):
            readme_url = (
                f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/{readme_name}"
            )
            entry = http.fetch_text(
                "repo_readme", f"{identifier}/{readme_name}", readme_url
            )
            if entry is not None and isinstance(entry.payload, str):
                dois = _extract_readme_dois(entry.payload)
                if dois:
                    return RepoCitationResult(
                        preferred_doi=dois[0],
                        alternate_dois=dois[1:],
                        inline_metadata=None,
                        source="repo-readme",
                        identifier=identifier,
                        source_url=readme_url,
                        retrieved_on=entry.retrieved_on,
                    )
                break

    return None
