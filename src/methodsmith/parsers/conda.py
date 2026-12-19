"""Static parser for conda environments (environment.yml, env export, list --export)."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

import yaml

from methodsmith.models import ErrorCode, MethodsmithError, ParsedTool, VersionEvidence
from methodsmith.parsers._common import (
    collect_unpinned_warnings,
    merge_parsed_tools,
)
from methodsmith.parsers._common import (
    is_unpinned_version as _is_unpinned_spec,
)

_CONDA_EXPORT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_DEP_NAME_RE = re.compile(r"^([A-Za-z0-9._-]+)\s*(.*)$")
_PIP_NAME_RE = re.compile(r"^([A-Za-z0-9._-]+)(?:\[[^\]]+\])?\s*(.*)$")
_CONDA_ARCHIVE_RE = re.compile(
    r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<build>[^-]+)\.(?:conda|tar\.bz2)$"
)
_RANGE_CHARS = frozenset({"<", ">", "!", "~", ",", "|", "*"})
_CONDA_EXPORT_HEADER_MARKERS = (
    "# This file may be used to create an environment",
    "# platform:",
)


def _extract_channel(spec: str) -> tuple[str | None, str, str]:
    """Split an optional ``channel::package`` prefix from a conda dependency spec.

    Args:
        spec: Raw conda dependency string.

    Returns:
        Tuple of ``(channel, source, remaining_spec)``.
    """
    if "::" not in spec:
        return None, "conda", spec
    channel_raw, remainder = spec.split("::", 1)
    channel = channel_raw.strip()
    base_channel = channel.split("/", 1)[0].lower()
    source = base_channel if base_channel in {"bioconda", "conda-forge"} else "conda"
    return (channel or None), source, remainder.strip()


def _parse_conda_dep_string(raw_spec: str) -> tuple[ParsedTool | None, str | None]:
    """Parse a single conda dependency string from environment YAML.

    Args:
        raw_spec: Dependency specification string.

    Returns:
        Tuple of ``(ParsedTool or None, optional warning)``.
    """
    spec = raw_spec.strip()
    if not spec:
        return None, None

    channel, source, pkg_spec = _extract_channel(spec)
    if not pkg_spec:
        return None, f"Could not parse empty conda dependency entry: {raw_spec!r}."

    match = _DEP_NAME_RE.match(pkg_spec)
    if not match:
        return None, f"Could not parse conda dependency entry: {raw_spec!r}."

    name = match.group(1)
    rest = match.group(2).strip()

    if not rest:
        return (
            ParsedTool(
                name=name,
                version=None,
                source=source,
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
                build_string=None,
                channel=channel,
            ),
            None,
        )

    # Reject or treat bracket matchspec expressions conservatively as unpinned
    if rest.startswith("["):
        return (
            ParsedTool(
                name=name,
                version=rest,
                source=source,
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
                build_string=None,
                channel=channel,
            ),
            None,
        )

    if rest.startswith("=="):
        val = rest[2:].strip()
        return _split_conda_ver_build(name, val, source, channel, raw_spec)

    if rest.startswith("="):
        val = rest[1:].strip()
        return _split_conda_ver_build(name, val, source, channel, raw_spec)

    if rest[0] in {"<", ">", "!", "~"}:
        return (
            ParsedTool(
                name=name,
                version=rest,
                source=source,
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
                build_string=None,
                channel=channel,
            ),
            None,
        )

    # Space-separated matchspec: e.g. "samtools 1.19.2" or "samtools 1.19.2 build"
    parts = rest.split()
    if len(parts) == 1 and not _is_unpinned_spec(parts[0]):
        return (
            ParsedTool(
                name=name,
                version=parts[0],
                source=source,
                pinned=True,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
                build_string=None,
                channel=channel,
            ),
            None,
        )
    if (
        len(parts) == 2
        and not _is_unpinned_spec(parts[0])
        and not any(ch in _RANGE_CHARS for ch in parts[1])
    ):
        return (
            ParsedTool(
                name=name,
                version=parts[0],
                source=source,
                pinned=True,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
                build_string=parts[1],
                channel=channel,
            ),
            None,
        )

    return (
        ParsedTool(
            name=name,
            version=rest,
            source=source,
            pinned=False,
            evidence=VersionEvidence.ENVIRONMENT_PIN,
            build_string=None,
            channel=channel,
        ),
        None,
    )


def _split_conda_ver_build(
    name: str,
    val: str,
    source: str,
    channel: str | None,
    raw_spec: str,
) -> tuple[ParsedTool | None, str | None]:
    """Split a conda ``version[=build]`` suffix after ``=`` or ``==``."""
    if not val:
        return None, f"Could not parse version in conda dependency: {raw_spec!r}."

    parts = [part.strip() for part in val.split("=")]
    ver_part = parts[0]
    build_part = parts[1] if len(parts) > 1 and parts[1] else None

    if len(parts) > 2:
        return None, f"Could not parse conda dependency entry: {raw_spec!r}."

    pinned = not _is_unpinned_spec(ver_part)
    return (
        ParsedTool(
            name=name,
            version=ver_part if ver_part else None,
            source=source,
            pinned=pinned,
            evidence=VersionEvidence.ENVIRONMENT_PIN,
            build_string=build_part,
            channel=channel,
        ),
        None,
    )


def _parse_pip_dep_string(raw_spec: str) -> tuple[ParsedTool | None, str | None]:
    """Parse a single pip requirement string inside a conda ``pip:`` block.

    Args:
        raw_spec: Pip dependency specification string.

    Returns:
        Tuple of ``(ParsedTool or None, optional warning)``.
    """
    # Drop environment markers after ';' without evaluating them.
    spec = raw_spec.split(";", 1)[0].strip()
    if not spec:
        return None, None

    if spec.startswith("-"):
        return None, f"Skipped pip option line in conda environment: {spec!r}."

    # Handle PEP 508 direct URL references: "pkg @ https://..."
    if " @ " in spec:
        name_part, _ = spec.split(" @ ", 1)
        clean_name = name_part.split("[", 1)[0].strip()
        if clean_name:
            return (
                ParsedTool(
                    name=clean_name,
                    version=None,
                    source="pip",
                    pinned=False,
                    evidence=VersionEvidence.ENVIRONMENT_PIN,
                ),
                None,
            )

    # Handle VCS URLs with #egg=name
    if "#egg=" in spec:
        egg_name = spec.split("#egg=", 1)[1].split("&", 1)[0].strip()
        if egg_name:
            return (
                ParsedTool(
                    name=egg_name,
                    version=None,
                    source="pip",
                    pinned=False,
                    evidence=VersionEvidence.ENVIRONMENT_PIN,
                ),
                None,
            )

    match = _PIP_NAME_RE.match(spec)
    if not match:
        return None, f"Could not parse pip dependency entry: {raw_spec!r}."

    name = match.group(1)
    rest = match.group(2).strip()
    if not rest:
        return (
            ParsedTool(
                name=name,
                version=None,
                source="pip",
                pinned=False,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    if rest.startswith("==="):
        ver = rest[3:].strip()
        pinned = not _is_unpinned_spec(ver)
        return (
            ParsedTool(
                name=name,
                version=ver if pinned else rest,
                source="pip",
                pinned=pinned,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    if rest.startswith("=="):
        ver = rest[2:].strip()
        pinned = not _is_unpinned_spec(ver)
        return (
            ParsedTool(
                name=name,
                version=ver if pinned else rest,
                source="pip",
                pinned=pinned,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
        )

    return (
        ParsedTool(
            name=name,
            version=rest,
            source="pip",
            pinned=False,
            evidence=VersionEvidence.ENVIRONMENT_PIN,
        ),
        None,
    )


def _parse_explicit_url(line: str) -> tuple[ParsedTool | None, str | None]:
    """Parse a package URL line from ``conda list --explicit`` output."""
    # Explicit URLs may end with #md5hash
    url_no_frag = line.split("#", 1)[0].strip()
    parsed = urlparse(url_no_frag)
    path_parts = PurePosixPath(parsed.path).parts
    if not path_parts:
        return None, f"Could not parse explicit conda URL: {line!r}."

    filename = path_parts[-1]
    match = _CONDA_ARCHIVE_RE.match(filename)
    if not match:
        return None, f"Could not parse explicit conda package filename: {filename!r}."

    name = match.group("name")
    version = match.group("version")
    build = match.group("build")

    channel: str | None = None
    source = "conda"
    for part in path_parts[:-1]:
        lowered = part.lower()
        if lowered in {"bioconda", "conda-forge"}:
            channel = lowered
            source = lowered
            break

    return (
        ParsedTool(
            name=name,
            version=version,
            source=source,
            pinned=not _is_unpinned_spec(version),
            evidence=VersionEvidence.ENVIRONMENT_PIN,
            build_string=build,
            channel=channel,
        ),
        None,
    )


def parse_conda_dep_string(raw_spec: str) -> tuple[ParsedTool | None, str | None]:
    """Parse a single conda dependency specification string.

    Args:
        raw_spec: Dependency specification string (for example
            ``bioconda::samtools=1.19.2``).

    Returns:
        Tuple of ``(ParsedTool or None, optional warning)``.
    """
    return _parse_conda_dep_string(raw_spec)


def is_conda_export(text: str) -> bool:
    """Detect whether text matches ``conda list --export`` or ``@EXPLICIT`` format.

    Args:
        text: Raw input text.

    Returns:
        True if the text looks like a conda export listing.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False

    has_header = any(
        line.startswith(marker)
        for line in lines
        for marker in _CONDA_EXPORT_HEADER_MARKERS
    )
    if "@EXPLICIT" in lines:
        return True

    non_comment = [line for line in lines if not line.startswith("#")]
    if not non_comment:
        return False

    if has_header:
        return any("=" in line for line in non_comment)

    # Without a header, require every non-comment line to look like name=version=build
    for line in non_comment:
        parts = line.split("=")
        if len(parts) != 3:
            return False
        if not all(parts) or not _CONDA_EXPORT_NAME_RE.match(parts[0]):
            return False
        if any(ch.isspace() for ch in line):
            return False
    return True


def is_conda_yaml(text: str) -> bool:
    """Detect whether text is a conda ``environment.yml`` or ``conda env export`` YAML.

    Args:
        text: Raw input text.

    Returns:
        True if the text parses safely as a conda environment YAML mapping.
    """
    try:
        loaded: Any = yaml.safe_load(text)
    except yaml.YAMLError:
        return False

    if not isinstance(loaded, dict):
        return False

    if "dependencies" in loaded and isinstance(loaded["dependencies"], list):
        return True

    return "channels" in loaded and isinstance(loaded["channels"], list)


def parse_conda_export(text: str) -> tuple[list[ParsedTool], list[str]]:
    """Parse ``conda list --export`` or ``conda list --explicit`` output.

    Args:
        text: Raw text from ``conda list --export`` or ``--explicit``.

    Returns:
        Tuple of ``(list of ParsedTool, list of warnings)``.

    Raises:
        MethodsmithError: If no parseable package entries are found or the
            content is invalid.
    """
    raw_tools: list[ParsedTool] = []
    warnings: list[str] = []
    explicit_mode = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "@EXPLICIT":
            explicit_mode = True
            continue

        if explicit_mode:
            tool, warning = _parse_explicit_url(line)
            if warning:
                warnings.append(warning)
            if tool:
                raw_tools.append(tool)
            continue

        parts = line.split("=")
        if len(parts) == 3:
            name, version, build = (p.strip() for p in parts)
            if not name or not _CONDA_EXPORT_NAME_RE.match(name):
                warnings.append(f"Could not parse conda export line: {line!r}.")
                continue
            source = "pip" if build == "pypi_0" else "conda"
            raw_tools.append(
                ParsedTool(
                    name=name,
                    version=version or None,
                    source=source,
                    pinned=not _is_unpinned_spec(version or None),
                    evidence=VersionEvidence.ENVIRONMENT_PIN,
                    build_string=build or None,
                )
            )
        elif len(parts) == 2:
            name, version = (p.strip() for p in parts)
            if not name or not _CONDA_EXPORT_NAME_RE.match(name):
                warnings.append(f"Could not parse conda export line: {line!r}.")
                continue
            raw_tools.append(
                ParsedTool(
                    name=name,
                    version=version or None,
                    source="conda",
                    pinned=not _is_unpinned_spec(version or None),
                    evidence=VersionEvidence.ENVIRONMENT_PIN,
                )
            )
        else:
            warnings.append(f"Could not parse conda export line: {line!r}.")

    deduped, conflict_warnings = merge_parsed_tools(raw_tools)
    unpinned_warnings = collect_unpinned_warnings(deduped)
    return deduped, [*warnings, *conflict_warnings, *unpinned_warnings]


def parse_conda_yaml(text: str) -> tuple[list[ParsedTool], list[str]]:
    """Parse a conda ``environment.yml`` or ``conda env export`` YAML document.

    Args:
        text: Raw YAML content.

    Returns:
        Tuple of ``(list of ParsedTool, list of warnings)``.

    Raises:
        MethodsmithError: With ``ErrorCode.PARSE_ERROR`` when the YAML cannot be
            safely parsed or does not conform to a conda environment structure.
    """
    try:
        loaded: Any = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError) as exc:
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message=f"Failed to parse conda YAML: {exc}",
            hint="Verify that the input is valid YAML.",
        ) from exc

    if not isinstance(loaded, dict):
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="Conda YAML must be a mapping with a 'dependencies' list.",
            hint="Supply a valid conda environment.yml or conda env export file.",
        )

    if "dependencies" not in loaded:
        if "channels" in loaded or "name" in loaded:
            return [], ["No 'dependencies' section found in conda environment YAML."]
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="Conda YAML is missing a 'dependencies' section.",
            hint="Ensure the file is a conda environment.yml or conda env export.",
        )

    deps = loaded["dependencies"]
    if deps is None:
        return [], ["Conda 'dependencies' section is empty."]
    if not isinstance(deps, list):
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="Invalid conda YAML: 'dependencies' must be a list.",
            hint="Format 'dependencies' as a YAML list of package specifications.",
        )

    raw_tools: list[ParsedTool] = []
    warnings: list[str] = []

    for item in deps:
        if isinstance(item, str):
            tool, warning = _parse_conda_dep_string(item)
            if warning:
                warnings.append(warning)
            if tool:
                raw_tools.append(tool)
        elif isinstance(item, dict):
            if "pip" in item:
                pip_deps = item["pip"]
                if not isinstance(pip_deps, list):
                    warnings.append(
                        "Ignored malformed 'pip' section in conda dependencies."
                    )
                    continue
                for pip_item in pip_deps:
                    if not isinstance(pip_item, str):
                        warnings.append(
                            f"Ignored non-string pip dependency entry: {pip_item!r}."
                        )
                        continue
                    tool, warning = _parse_pip_dep_string(pip_item)
                    if warning:
                        warnings.append(warning)
                    if tool:
                        raw_tools.append(tool)
            else:
                keys = list(item.keys())
                warnings.append(
                    f"Ignored unsupported mapping entry in dependencies: {keys!r}."
                )
        else:
            warnings.append(f"Ignored unsupported dependency entry: {item!r}.")

    deduped, conflict_warnings = merge_parsed_tools(raw_tools)
    unpinned_warnings = collect_unpinned_warnings(deduped)
    return deduped, [*warnings, *conflict_warnings, *unpinned_warnings]


def parse_conda(text: str) -> tuple[list[ParsedTool], list[str]]:
    """Parse any supported conda environment representation.

    Supports ``environment.yml``, ``conda env export`` YAML, and
    ``conda list --export`` / ``conda list --explicit`` text.

    Args:
        text: Raw conda environment text.

    Returns:
        Tuple of ``(normalised list of ParsedTool, list of warnings)``.

    Raises:
        MethodsmithError: With ``ErrorCode.PARSE_ERROR`` if the content cannot
            be parsed as a conda environment.
    """
    if is_conda_export(text):
        return parse_conda_export(text)
    return parse_conda_yaml(text)
