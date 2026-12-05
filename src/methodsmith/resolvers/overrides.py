"""Loader for curated citation overrides shipped in ``data/overrides.yaml``."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from importlib.resources import files
from typing import Any

import yaml
from pydantic import BaseModel, Field

from methodsmith.citations.formatters import BibMetadata


class OverrideEntry(BaseModel):
    """Schema for a single curated tool override in ``data/overrides.yaml``.

    Attributes:
        tool: Lowercase tool name key.
        canonical_name: Canonical display name, if recorded.
        homepage: Verified tool homepage URL, if recorded.
        biotools_id: Verified bio.tools identifier, if recorded.
        licence: Verified software licence string, if recorded.
        doi: Preferred DOI verified from an authoritative source.
        reason: Explanation for why this override exists.
        reviewer: Maintainer or reviewer identifier.
        source: URL or reference backing the override claim.
        reviewed_on: ISO date when the override was reviewed.
        citation: Optional verified bibliographic fields for offline formatting.
    """

    tool: str
    canonical_name: str | None = None
    homepage: str | None = None
    biotools_id: str | None = None
    licence: str | None = None
    doi: str
    reason: str
    reviewer: str
    source: str
    reviewed_on: date
    citation: dict[str, Any] = Field(default_factory=dict)

    def to_bib_metadata(self) -> BibMetadata | None:
        """Build ``BibMetadata`` from verified citation fields when present.

        Returns:
            ``BibMetadata`` if ``title`` or ``authors`` exist in the override,
            otherwise ``None``.
        """
        if not self.citation:
            return None
        title = self.citation.get("title")
        authors = self.citation.get("authors") or []
        if not title and not authors:
            return None
        return BibMetadata(
            doi=self.doi,
            title=str(title) if title is not None else None,
            authors=[str(a) for a in authors],
            journal=(
                str(self.citation["journal"])
                if self.citation.get("journal") is not None
                else None
            ),
            year=(
                int(self.citation["year"])
                if self.citation.get("year") is not None
                else None
            ),
            volume=(
                str(self.citation["volume"])
                if self.citation.get("volume") is not None
                else None
            ),
            issue=(
                str(self.citation["issue"])
                if self.citation.get("issue") is not None
                else None
            ),
            pages=(
                str(self.citation["pages"])
                if self.citation.get("pages") is not None
                else None
            ),
            url=(
                str(self.citation["url"])
                if self.citation.get("url") is not None
                else f"https://doi.org/{self.doi}"
            ),
        )


@lru_cache(maxsize=1)
def load_overrides() -> dict[str, OverrideEntry]:
    """Load and validate curated overrides from packaged ``overrides.yaml``.

    Returns:
        Mapping from lowercase tool name to ``OverrideEntry``.
    """
    resource = files("methodsmith.data").joinpath("overrides.yaml")
    raw_text = resource.read_text(encoding="utf-8")
    loaded: Any = yaml.safe_load(raw_text)
    if not isinstance(loaded, dict):
        return {}
    entries_raw = loaded.get("overrides")
    if not isinstance(entries_raw, list):
        return {}

    result: dict[str, OverrideEntry] = {}
    for item in entries_raw:
        if not isinstance(item, dict):
            continue
        entry = OverrideEntry.model_validate(item)
        result[entry.tool.strip().lower()] = entry
    return result


def get_override(tool_name: str) -> OverrideEntry | None:
    """Look up a curated override by tool name (case-insensitive).

    Args:
        tool_name: Tool name to check.

    Returns:
        Matching ``OverrideEntry`` if present and carrying a reason, else ``None``.
    """
    entry = load_overrides().get(tool_name.strip().lower())
    if entry is None or not entry.reason.strip():
        return None
    return entry
