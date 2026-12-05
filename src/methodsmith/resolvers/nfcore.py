"""Resolver for nf-core module metadata (``meta.yml``)."""

from __future__ import annotations

from datetime import date
from typing import Any

import yaml
from pydantic import BaseModel

from methodsmith.citations.formatters import BibMetadata
from methodsmith.resolvers._http import (
    CachedHttpClient,
    url_quote_segment,
    validate_tool_identifier,
)


class NfCoreResult(BaseModel):
    """Tool and citation metadata extracted from an nf-core module ``meta.yml``.

    Attributes:
        canonical_name: Tool name inside the module ``tools:`` section.
        homepage: Tool homepage URL if present.
        licence: Licence string joined from ``licence`` list if present.
        biotools_id: Extracted bio.tools ID (without ``biotools:`` prefix).
        doi: Publication DOI if present.
        inline_metadata: Optional bibliographic fields embedded in ``meta.yml``.
        source_url: Raw ``meta.yml`` URL fetched.
        retrieved_on: UTC date when the metadata was retrieved.
    """

    canonical_name: str
    homepage: str | None = None
    licence: str | None = None
    biotools_id: str | None = None
    doi: str | None = None
    inline_metadata: BibMetadata | None = None
    source_url: str
    retrieved_on: date


def _parse_nfcore_meta_yaml(
    tool_name: str,
    raw_yaml: str,
    source_url: str,
    retrieved_on: date,
) -> NfCoreResult | None:
    try:
        loaded: Any = yaml.safe_load(raw_yaml)
    except yaml.YAMLError:
        return None

    if not isinstance(loaded, dict):
        return None

    tools_block = loaded.get("tools")
    if not isinstance(tools_block, list):
        return None

    target_lower = tool_name.lower()
    chosen_key: str | None = None
    chosen_meta: dict[str, Any] | None = None

    for entry in tools_block:
        if not isinstance(entry, dict):
            continue
        for key, val in entry.items():
            if not isinstance(key, str) or not isinstance(val, dict):
                continue
            if key.strip().lower() == target_lower:
                chosen_key = key.strip()
                chosen_meta = val
                break
            if chosen_meta is None:
                chosen_key = key.strip()
                chosen_meta = val
        if chosen_key and chosen_key.lower() == target_lower:
            break

    if chosen_meta is None or chosen_key is None:
        return None

    homepage = (
        chosen_meta["homepage"].strip()
        if isinstance(chosen_meta.get("homepage"), str)
        and chosen_meta["homepage"].strip()
        else None
    )

    licence_val = chosen_meta.get("licence") or chosen_meta.get("license")
    licence: str | None = None
    if isinstance(licence_val, list):
        parts = [
            str(x).strip() for x in licence_val if isinstance(x, str) and x.strip()
        ]
        licence = ", ".join(parts) if parts else None
    elif isinstance(licence_val, str) and licence_val.strip():
        licence = licence_val.strip()

    ident = chosen_meta.get("identifier")
    biotools_id: str | None = None
    if isinstance(ident, str) and ident.strip().lower().startswith("biotools:"):
        biotools_id = ident.split(":", 1)[1].strip() or None

    doi = (
        chosen_meta["doi"].strip()
        if isinstance(chosen_meta.get("doi"), str) and chosen_meta["doi"].strip()
        else None
    )

    inline_meta: BibMetadata | None = None
    pub = chosen_meta.get("publication")
    if doi and isinstance(pub, dict):
        year_val = pub.get("year")
        year: int | None = None
        if isinstance(year_val, int):
            year = year_val
        elif isinstance(year_val, str) and year_val.strip().isdigit():
            year = int(year_val.strip())
        inline_meta = BibMetadata(
            doi=doi,
            title=str(pub["title"]).strip() if pub.get("title") else None,
            authors=([str(pub["author"]).strip()] if pub.get("author") else []),
            journal=str(pub["source"]).strip() if pub.get("source") else None,
            year=year,
            url=f"https://doi.org/{doi}",
        )

    return NfCoreResult(
        canonical_name=chosen_key,
        homepage=homepage,
        licence=licence,
        biotools_id=biotools_id,
        doi=doi,
        inline_metadata=inline_meta,
        source_url=source_url,
        retrieved_on=retrieved_on,
    )


def resolve_nfcore(
    name: str,
    http: CachedHttpClient,
    allow_subcommand_lookup: bool = True,
) -> NfCoreResult | None:
    """Resolve tool metadata from the ``nf-core/modules`` repository.

    Checks ``modules/nf-core/<tool>/meta.yml`` first, and if missing (as for
    suite tools such as ``samtools``), checks the GitHub directory listing to
    locate the first subcommand module ``meta.yml``.

    Args:
        name: Tool name.
        http: Cached HTTP client instance.
        allow_subcommand_lookup: Whether to check the GitHub contents API for
            subcommand modules when top-level ``meta.yml`` returns 404.

    Returns:
        ``NfCoreResult`` if found, otherwise ``None``.
    """
    safe_name = validate_tool_identifier(name).lower()
    encoded = url_quote_segment(safe_name)
    direct_url = (
        "https://raw.githubusercontent.com/nf-core/modules/master/"
        f"modules/nf-core/{encoded}/meta.yml"
    )
    entry = http.fetch_text("nfcore_meta", safe_name, direct_url)
    if entry is not None and isinstance(entry.payload, str):
        parsed = _parse_nfcore_meta_yaml(
            safe_name, entry.payload, direct_url, entry.retrieved_on
        )
        if parsed is not None:
            return parsed

    if not allow_subcommand_lookup:
        return None

    dir_url = (
        "https://api.github.com/repos/nf-core/modules/contents/"
        f"modules/nf-core/{encoded}"
    )
    dir_entry = http.fetch_json("nfcore_dir", safe_name, dir_url)
    if dir_entry is None or not isinstance(dir_entry.payload, list):
        return None

    subdirs = sorted(
        item["name"]
        for item in dir_entry.payload
        if isinstance(item, dict)
        and item.get("type") == "dir"
        and isinstance(item.get("name"), str)
    )
    if not subdirs:
        return None

    sub = url_quote_segment(subdirs[0])
    sub_url = (
        "https://raw.githubusercontent.com/nf-core/modules/master/"
        f"modules/nf-core/{encoded}/{sub}/meta.yml"
    )
    sub_entry = http.fetch_text("nfcore_meta", f"{safe_name}/{subdirs[0]}", sub_url)
    if sub_entry is not None and isinstance(sub_entry.payload, str):
        return _parse_nfcore_meta_yaml(
            safe_name, sub_entry.payload, sub_url, sub_entry.retrieved_on
        )
    return None
