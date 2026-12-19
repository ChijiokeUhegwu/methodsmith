"""Shared normalisation, deduplication, and warning helpers for parsers."""

from __future__ import annotations

from methodsmith.models import ParsedTool, VersionEvidence

_RANGE_CHARS = frozenset({"<", ">", "!", "~", ",", "|", "*"})
_UNPINNED_TAGS = frozenset({"latest", "stable", "main", "master", "dev", "edge"})
_EVIDENCE_PRIORITY = {
    VersionEvidence.EXECUTED_REPORT: 4,
    VersionEvidence.ENVIRONMENT_PIN: 3,
    VersionEvidence.STATIC_DIRECTIVE: 2,
    VersionEvidence.INFERRED: 1,
}


def strongest_evidence(
    first: VersionEvidence, second: VersionEvidence
) -> VersionEvidence:
    """Return the stronger version-evidence level."""
    if _EVIDENCE_PRIORITY[second] > _EVIDENCE_PRIORITY[first]:
        return second
    return first


def is_unpinned_version(version_spec: str | None) -> bool:
    """Return True if a version string is missing, ranged, wildcarded, or 'latest'.

    Args:
        version_spec: Extracted version or constraint string, or None.

    Returns:
        True when the version does not identify an exact fixed release.
    """
    if version_spec is None:
        return True
    cleaned = version_spec.strip()
    if not cleaned:
        return True
    if cleaned.lower() in _UNPINNED_TAGS:
        return True
    return any(ch in _RANGE_CHARS for ch in cleaned)


def prefer_source(first: str, second: str) -> str:
    """Prefer a specific source/channel over generic labels when merging duplicates."""
    generic = {"conda", "nextflow", "plain"}
    if first in generic and second not in generic:
        return second
    return first


def merge_parsed_tools(
    tools: list[ParsedTool],
) -> tuple[list[ParsedTool], list[str]]:
    """Merge duplicate tool entries deterministically and record version conflicts.

    Args:
        tools: Raw list of parsed tool entries.

    Returns:
        Tuple of ``(deduplicated tools, conflict warnings)``.
    """
    merged: dict[str, ParsedTool] = {}
    order: list[str] = []
    warnings: list[str] = []

    for tool in tools:
        key = tool.name.lower()
        if key not in merged:
            merged[key] = tool
            order.append(key)
            continue

        existing = merged[key]
        if existing.version == tool.version:
            merged[key] = ParsedTool(
                name=existing.name,
                version=existing.version,
                source=prefer_source(existing.source, tool.source),
                pinned=existing.pinned or tool.pinned,
                evidence=strongest_evidence(existing.evidence, tool.evidence),
                build_string=existing.build_string or tool.build_string,
                channel=existing.channel or tool.channel,
            )
            continue

        if existing.version is None and tool.version is not None:
            merged[key] = ParsedTool(
                name=existing.name,
                version=tool.version,
                source=prefer_source(existing.source, tool.source),
                pinned=tool.pinned,
                evidence=tool.evidence,
                build_string=tool.build_string or existing.build_string,
                channel=tool.channel or existing.channel,
            )
            warnings.append(
                f"Duplicate tool '{existing.name}' found with unpinned and "
                f"pinned entries; using version '{tool.version}'."
            )
            continue

        if tool.version is None and existing.version is not None:
            warnings.append(
                f"Duplicate tool '{existing.name}' found with unpinned and "
                f"pinned entries; using version '{existing.version}'."
            )
            continue

        if _EVIDENCE_PRIORITY[tool.evidence] > _EVIDENCE_PRIORITY[existing.evidence]:
            merged[key] = ParsedTool(
                name=existing.name,
                version=tool.version,
                source=prefer_source(tool.source, existing.source),
                pinned=tool.pinned,
                evidence=tool.evidence,
                build_string=tool.build_string or existing.build_string,
                channel=tool.channel or existing.channel,
            )
        warnings.append(
            f"Duplicate tool '{existing.name}' found with conflicting versions: "
            f"'{existing.version}' ({existing.evidence.value}) and "
            f"'{tool.version}' ({tool.evidence.value})."
        )

    return [merged[key] for key in order], warnings


def collect_unpinned_warnings(tools: list[ParsedTool]) -> list[str]:
    """Build deterministic warnings for every unpinned tool entry.

    Args:
        tools: Deduplicated list of ``ParsedTool`` records.

    Returns:
        List of human-readable warnings for unpinned or unversioned tools.
    """
    warnings: list[str] = []
    for tool in tools:
        if tool.pinned:
            continue
        if tool.version is None:
            warnings.append(f"{tool.name} has no version specified.")
        elif tool.version.strip().lower() in _UNPINNED_TAGS:
            warnings.append(
                f"{tool.name} uses unpinned version '{tool.version.strip()}'."
            )
        else:
            warnings.append(
                f"{tool.name} has an unpinned version constraint ({tool.version})."
            )
    return warnings
