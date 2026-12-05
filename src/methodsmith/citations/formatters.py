"""Deterministic BibTeX, RIS, and plain-text citation formatters."""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel, Field

from methodsmith.models import ErrorCode, MethodsmithError

VALID_CITATION_STYLES = frozenset({"bibtex", "ris", "text"})


class BibMetadata(BaseModel):
    """Structured bibliographic metadata obtained from Crossref, CFF, or overrides.

    Attributes:
        doi: Digital Object Identifier.
        title: Publication title, if available.
        authors: Ordered list of author names formatted as ``Family, Given``.
        journal: Journal or container title, if available.
        year: Publication year, if available.
        volume: Journal volume, if available.
        issue: Journal issue, if available.
        pages: Page range or article number, if available.
        url: Canonical publication URL.
        work_type: Crossref/CFF work type (for example ``journal-article``).
    """

    doi: str
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    journal: str | None = None
    year: int | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    url: str | None = None
    work_type: str = "article"


def _ascii_slug(text: str) -> str:
    """Normalise text to lowercase ASCII alphanumeric characters."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", ascii_only.lower())


def build_citation_key(meta: BibMetadata, fallback_name: str = "ref") -> str:
    """Generate a deterministic citation key from first author surname and year.

    Args:
        meta: Verified bibliographic metadata.
        fallback_name: Fallback prefix used when author metadata is unavailable.

    Returns:
        Safe ASCII citation key (for example ``danecek2021``).
    """
    author_slug = ""
    if meta.authors:
        first_author = meta.authors[0]
        surname = first_author.split(",", 1)[0].strip()
        author_slug = _ascii_slug(surname)

    if not author_slug:
        author_slug = _ascii_slug(fallback_name) or "ref"

    if meta.year is not None:
        return f"{author_slug}{meta.year}"

    doi_slug = _ascii_slug(meta.doi.split("/", 1)[-1])[:12]
    return f"{author_slug}_{doi_slug}" if doi_slug else author_slug


def _escape_bibtex(value: str) -> str:
    """Escape characters with special meaning in BibTeX field values."""
    return value.replace("{", "\\{").replace("}", "\\}")


def format_bibtex(meta: BibMetadata, key: str) -> str:
    """Format verified bibliographic metadata as a BibTeX entry.

    Args:
        meta: Verified bibliographic metadata.
        key: Citation key for the entry header.

    Returns:
        Multi-line BibTeX entry string.
    """
    entry_type = "article" if meta.journal else "misc"
    lines: list[str] = [f"@{entry_type}{{{key},"]

    if meta.authors:
        author_str = " and ".join(meta.authors)
        lines.append(f"  author = {{{_escape_bibtex(author_str)}}},")
    if meta.title:
        lines.append(f"  title = {{{{{_escape_bibtex(meta.title)}}}}},")
    if meta.journal:
        lines.append(f"  journal = {{{_escape_bibtex(meta.journal)}}},")
    if meta.year is not None:
        lines.append(f"  year = {{{meta.year}}},")
    if meta.volume:
        lines.append(f"  volume = {{{_escape_bibtex(meta.volume)}}},")
    if meta.issue:
        lines.append(f"  number = {{{_escape_bibtex(meta.issue)}}},")
    if meta.pages:
        lines.append(f"  pages = {{{_escape_bibtex(meta.pages)}}},")

    lines.append(f"  doi = {{{meta.doi}}},")
    url = meta.url or f"https://doi.org/{meta.doi}"
    lines.append(f"  url = {{{url}}}")
    lines.append("}")
    return "\n".join(lines)


def format_ris(meta: BibMetadata) -> str:
    """Format verified bibliographic metadata as an RIS record.

    Args:
        meta: Verified bibliographic metadata.

    Returns:
        RIS-formatted reference string ending with ``ER  - ``.
    """
    ty = "JOUR" if meta.journal else "GEN"
    lines: list[str] = [f"TY  - {ty}"]
    for author in meta.authors:
        lines.append(f"AU  - {author}")
    if meta.title:
        lines.append(f"TI  - {meta.title}")
    if meta.journal:
        lines.append(f"JO  - {meta.journal}")
    if meta.year is not None:
        lines.append(f"PY  - {meta.year}")
    if meta.volume:
        lines.append(f"VL  - {meta.volume}")
    if meta.issue:
        lines.append(f"IS  - {meta.issue}")
    if meta.pages:
        if "-" in meta.pages:
            start, end = meta.pages.split("-", 1)
            lines.append(f"SP  - {start.strip()}")
            lines.append(f"EP  - {end.strip()}")
        else:
            lines.append(f"SP  - {meta.pages}")
    lines.append(f"DO  - {meta.doi}")
    url = meta.url or f"https://doi.org/{meta.doi}"
    lines.append(f"UR  - {url}")
    lines.append("ER  - ")
    return "\n".join(lines)


def format_plain_text(meta: BibMetadata, key: str) -> str:
    """Format verified bibliographic metadata as a readable plain-text citation.

    Args:
        meta: Verified bibliographic metadata.
        key: Citation key prefix.

    Returns:
        Single-line plain-text reference string.
    """
    parts: list[str] = []
    if meta.authors:
        if len(meta.authors) > 3:
            authors_text = f"{meta.authors[0]} et al."
        else:
            authors_text = "; ".join(meta.authors)
        parts.append(authors_text)
    if meta.year is not None:
        parts.append(f"({meta.year})")
    if meta.title:
        parts.append(meta.title.rstrip(".") + ".")
    if meta.journal:
        journal_bits = meta.journal
        if meta.volume:
            journal_bits += f" {meta.volume}"
            if meta.issue:
                journal_bits += f"({meta.issue})"
        if meta.pages:
            journal_bits += f":{meta.pages}"
        parts.append(journal_bits.rstrip(".") + ".")
    parts.append(f"https://doi.org/{meta.doi}")
    return f"[{key}] " + " ".join(parts)


def format_citation(meta: BibMetadata, key: str, style: str = "bibtex") -> str:
    """Format verified bibliographic metadata in the requested citation style.

    Args:
        meta: Verified bibliographic metadata.
        key: Citation key used in BibTeX and plain-text output.
        style: One of ``bibtex``, ``ris``, or ``text``.

    Returns:
        Formatted citation string.

    Raises:
        MethodsmithError: With ``ErrorCode.INVALID_INPUT`` if ``style`` is unsupported.
    """
    normalised = style.strip().lower()
    if normalised not in VALID_CITATION_STYLES:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Unsupported citation style '{style}'.",
            hint="Use one of: bibtex, ris, text.",
        )
    if normalised == "bibtex":
        return format_bibtex(meta, key)
    if normalised == "ris":
        return format_ris(meta)
    return format_plain_text(meta, key)
