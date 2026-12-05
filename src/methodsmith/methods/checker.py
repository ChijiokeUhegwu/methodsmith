"""Comparator checking an existing methods paragraph against an inventory."""

from __future__ import annotations

import re
from typing import Any

from methodsmith.methods.gaps import NormalizedTool, normalize_inventory
from methodsmith.models import ErrorCode, MethodsmithError, ToolResponse
from methodsmith.parsers import MAX_INPUT_BYTES

_VERSION_AFTER_TOOL_RE = re.compile(
    r"^\s*(?:\(|,)?\s*(?:version\s+|v\.?\s*|==|=)?\s*"
    r"([0-9]+\.[0-9]+(?:[._-][0-9A-Za-z_-]+)*)",
    re.IGNORECASE,
)
_TEXT_TOOL_VERSION_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9._-]{1,40})\s*(?:\(|,)?\s*"
    r"(?:version\s+|v\.?\s*|==|=)\s*([0-9]+\.[0-9]+(?:[._-][0-9A-Za-z_-]+)*)",
    re.IGNORECASE,
)
_GENERIC_VERSIONED_WORDS = frozenset(
    {
        "version",
        "release",
        "python",
        "table",
        "figure",
        "step",
        "phase",
        "database",
        "pipeline",
        "workflow",
        "section",
    }
)


def _normalize_ver(ver: str) -> str:
    cleaned = ver.strip()
    if cleaned.lower().startswith("v") and len(cleaned) > 1 and cleaned[1].isdigit():
        return cleaned[1:]
    return cleaned


def _find_tool_mentions(text: str, norm_tool: NormalizedTool) -> list[re.Match[str]]:
    """Find all case-insensitive word-boundary mentions of a tool name or alias."""
    t = norm_tool.record
    names = [t.name]
    if t.canonical_name and t.canonical_name.lower() != t.name.lower():
        names.append(t.canonical_name)

    matches: list[re.Match[str]] = []
    for candidate in names:
        pattern = re.compile(
            rf"(?<![A-Za-z0-9._-]){re.escape(candidate)}(?![A-Za-z0-9._-])",
            re.IGNORECASE,
        )
        matches.extend(pattern.finditer(text))
    matches.sort(key=lambda m: m.start())
    return matches


def _tool_is_cited_in_text(
    text: str,
    norm_tool: NormalizedTool,
    dois_by_key: dict[str, str],
) -> bool:
    """Return True if the tool's citation key or DOI appears in ``text``."""
    key = norm_tool.citation_key
    if not key:
        return False
    key_pattern = re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(key)}(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )
    if key_pattern.search(text):
        return True
    doi = dois_by_key.get(key.lower())
    return bool(doi and doi.lower() in text.lower())


def check_methods_against_inventory(
    text: str,
    inventory: dict[str, Any],
) -> ToolResponse:
    """Compare an existing methods paragraph against a verified inventory.

    Implements ``FR-031`` and PRD section 9.7: reports missing tools,
    version mismatches, uncited tools, and unrecognised versioned mentions.

    Args:
        text: Draft or submitted methods paragraph text.
        inventory: Verified inventory dictionary.

    Returns:
        ``ToolResponse`` with ``missing_tools[]``, ``version_mismatches[]``,
        ``uncited_tools[]``, and ``unrecognised_mentions[]``.

    Raises:
        MethodsmithError: With ``ErrorCode.INVALID_INPUT`` or
            ``ErrorCode.INPUT_TOO_LARGE`` on invalid inputs.
    """
    if not isinstance(text, str) or not text.strip():
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Methods 'text' must be a non-empty string.",
            hint="Provide the methods paragraph text to check.",
        )

    if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise MethodsmithError(
            code=ErrorCode.INPUT_TOO_LARGE,
            message=f"Methods text exceeds the {MAX_INPUT_BYTES}-byte limit.",
            hint="Supply a shorter methods section excerpt.",
        )

    inv = normalize_inventory(inventory)
    dois_by_key = {c.key.lower(): c.doi for c in inv.citations}

    missing_tools: list[str] = []
    version_mismatches: list[dict[str, Any]] = []
    uncited_tools: list[str] = []
    warnings: list[str] = []

    known_names: set[str] = set()
    for db in inv.databases:
        known_names.add(db.name.lower())

    for norm_tool in inv.tools:
        t = norm_tool.record
        known_names.add(t.name.lower())
        if t.canonical_name:
            known_names.add(t.canonical_name.lower())

        mentions = _find_tool_mentions(text, norm_tool)
        if not mentions:
            missing_tools.append(t.name)
            uncited_tools.append(t.name)
            continue

        # Extract any version directly following a mention of this tool
        found_versions: list[str] = []
        for m in mentions:
            trailing = text[m.end() : m.end() + 48]
            ver_match = _VERSION_AFTER_TOOL_RE.match(trailing)
            if ver_match:
                found_versions.append(ver_match.group(1))

        if t.pinned and t.version:
            expected_norm = _normalize_ver(t.version)
            if not found_versions:
                version_mismatches.append(
                    {
                        "tool": t.name,
                        "expected_version": t.version,
                        "found_version": None,
                        "reason": "version-omitted",
                    }
                )
            elif all(_normalize_ver(fv) != expected_norm for fv in found_versions):
                version_mismatches.append(
                    {
                        "tool": t.name,
                        "expected_version": t.version,
                        "found_version": found_versions[0],
                        "reason": "version-mismatch",
                    }
                )
        elif not t.pinned and found_versions:
            version_mismatches.append(
                {
                    "tool": t.name,
                    "expected_version": t.version,
                    "found_version": found_versions[0],
                    "reason": "unverified-version-claim",
                }
            )

        if not _tool_is_cited_in_text(text, norm_tool, dois_by_key):
            uncited_tools.append(t.name)
            if norm_tool.citation_key is None:
                warnings.append(
                    f"{t.name} is uncited in text and has no resolved "
                    "citation in inventory."
                )

    unrecognised_mentions: list[dict[str, str]] = []
    seen_unrec: set[str] = set()
    for match in _TEXT_TOOL_VERSION_RE.finditer(text):
        token = match.group(1).strip()
        ver = match.group(2).strip()
        lowered = token.lower()
        if (
            lowered in known_names
            or lowered in _GENERIC_VERSIONED_WORDS
            or lowered in seen_unrec
        ):
            continue
        seen_unrec.add(lowered)
        unrecognised_mentions.append({"name": token, "version": ver})

    issue_count = (
        len(missing_tools)
        + len(version_mismatches)
        + len(uncited_tools)
        + len(unrecognised_mentions)
    )
    if issue_count == 0:
        summary = (
            f"Methods text matches all {len(inv.tools)} inventory tools, "
            "versions, and citations."
        )
    else:
        summary = (
            f"Checked methods text against {len(inv.tools)} inventory tools: "
            f"{len(missing_tools)} missing, {len(version_mismatches)} version "
            f"mismatch(es), {len(uncited_tools)} uncited, "
            f"{len(unrecognised_mentions)} unrecognised mention(s)."
        )

    return ToolResponse(
        summary=summary,
        data={
            "missing_tools": missing_tools,
            "version_mismatches": version_mismatches,
            "uncited_tools": uncited_tools,
            "unrecognised_mentions": unrecognised_mentions,
        },
        warnings=warnings,
    )
