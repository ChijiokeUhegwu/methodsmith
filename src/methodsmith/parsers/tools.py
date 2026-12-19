"""Parser for plain tool lists (free text or CSV)."""

from __future__ import annotations

import csv
import io
import re

from methodsmith.models import ParsedTool, VersionEvidence
from methodsmith.parsers._common import (
    collect_unpinned_warnings,
    is_unpinned_version,
    merge_parsed_tools,
)

_BULLET_PREFIX_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s+")
_TOOL_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_PINNED_EQ_RE = re.compile(r"^([A-Za-z0-9._-]+)\s*(?:==|=)\s*([^\s,;#]+)$")
_RANGE_LINE_RE = re.compile(r"^([A-Za-z0-9._-]+)\s*(>=|<=|!=|~=|>|<)\s*([^\s,;#]+)$")
_SPACE_VER_RE = re.compile(
    r"^([A-Za-z0-9._-]+)\s+(?:v)?([0-9][A-Za-z0-9.+_-]*|\*|latest)$",
    re.IGNORECASE,
)
_PAREN_VER_RE = re.compile(
    r"^([A-Za-z0-9._-]+)\s*\(\s*(?:v)?([0-9][A-Za-z0-9.+_-]*|latest)\s*\)$",
    re.IGNORECASE,
)
_CSV_HEADER_NAMES = frozenset({"tool", "name", "package", "software"})


def _parse_single_tool_line(
    raw_line: str,
) -> tuple[ParsedTool | None, str | None]:
    """Parse one non-comment line from a plain tool list."""
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None, None

    if " #" in line:
        line = line.split(" #", 1)[0].strip()

    line = _BULLET_PREFIX_RE.sub("", line).strip()
    if not line:
        return None, None

    # CSV row check: name,version (or name,)
    if "," in line and not any(op in line for op in ("<", ">", "!=", "~=")):
        row = next(csv.reader(io.StringIO(line)))
        if len(row) == 2:
            name_cell = row[0].strip()
            ver_cell = row[1].strip()
            if name_cell.lower() in _CSV_HEADER_NAMES and ver_cell.lower() in {
                "version",
                "ver",
            }:
                return None, None
            if _TOOL_TOKEN_RE.match(name_cell):
                clean_ver = (
                    ver_cell.lstrip("vV")
                    if ver_cell.lower().startswith("v")
                    and len(ver_cell) > 1
                    and ver_cell[1].isdigit()
                    else ver_cell
                )
                ver_val = clean_ver or None
                return (
                    ParsedTool(
                        name=name_cell,
                        version=ver_val,
                        source="plain",
                        pinned=not is_unpinned_version(ver_val),
                        evidence=VersionEvidence.ENVIRONMENT_PIN,
                    ),
                    None,
                )
        return None, raw_line.strip()

    eq_match = _PINNED_EQ_RE.match(line)
    if eq_match:
        name, ver = eq_match.group(1), eq_match.group(2)
        return (
            ParsedTool(
                name=name,
                version=ver,
                source="plain",
                pinned=not is_unpinned_version(ver),
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    range_match = _RANGE_LINE_RE.match(line)
    if range_match:
        name, op, ver = range_match.group(1), range_match.group(2), range_match.group(3)
        return (
            ParsedTool(
                name=name,
                version=f"{op}{ver}",
                source="plain",
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    space_match = _SPACE_VER_RE.match(line)
    if space_match:
        name, ver = space_match.group(1), space_match.group(2)
        return (
            ParsedTool(
                name=name,
                version=ver,
                source="plain",
                pinned=not is_unpinned_version(ver),
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    paren_match = _PAREN_VER_RE.match(line)
    if paren_match:
        name, ver = paren_match.group(1), paren_match.group(2)
        return (
            ParsedTool(
                name=name,
                version=ver,
                source="plain",
                pinned=not is_unpinned_version(ver),
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    if _TOOL_TOKEN_RE.match(line):
        return (
            ParsedTool(
                name=line,
                version=None,
                source="plain",
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    return None, raw_line.strip()


def is_plain_tool_list(text: str) -> bool:
    """Detect whether text looks like a structured plain tool list or CSV.

    Avoids misclassifying arbitrary multi-word prose sentences as tool lists so
    unrecognised inputs still trigger ``UNSUPPORTED_FORMAT`` during auto-detect.

    Args:
        text: Raw input text.

    Returns:
        True when all non-comment lines parse cleanly as tool/CSV lines (with
        at least one versioned/CSV entry or all single-token tool lines).
    """
    non_comment = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not non_comment:
        return False

    parsed_count = 0
    for line in non_comment:
        tool, unparsed = _parse_single_tool_line(line)
        if unparsed is not None:
            return False
        if tool is not None:
            parsed_count += 1
    return parsed_count > 0


def parse_plain_tools(text: str) -> tuple[list[ParsedTool], list[str], list[str]]:
    """Parse a free-text or CSV plain tool list.

    Unrecognised non-empty lines are never dropped silently; they are returned
    in both ``unparsed_lines`` and ``warnings``.

    Args:
        text: Raw plain tool list or CSV text.

    Returns:
        Tuple of ``(normalised tools, warnings, unparsed_lines)``.
    """
    raw_tools: list[ParsedTool] = []
    warnings: list[str] = []
    unparsed_lines: list[str] = []

    for raw_line in text.splitlines():
        tool, unparsed = _parse_single_tool_line(raw_line)
        if unparsed is not None:
            unparsed_lines.append(unparsed)
            warnings.append(f"Could not understand line: {unparsed!r}.")
        elif tool is not None:
            raw_tools.append(tool)

    deduped, conflict_warnings = merge_parsed_tools(raw_tools)
    unpinned_warnings = collect_unpinned_warnings(deduped)
    return deduped, [*warnings, *conflict_warnings, *unpinned_warnings], unparsed_lines
