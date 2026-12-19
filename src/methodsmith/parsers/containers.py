"""Static parser for Docker and Apptainer/Singularity container image lists."""

from __future__ import annotations

import re

from methodsmith.models import ParsedTool, VersionEvidence
from methodsmith.parsers._common import (
    collect_unpinned_warnings,
    is_unpinned_version,
    merge_parsed_tools,
)

_CONTAINER_SCHEMES = ("docker://", "oras://", "library://", "shub://")
_KNOWN_REGISTRIES = (
    "quay.io/",
    "ghcr.io/",
    "docker.io/",
    "community.wave.seqera.io/",
    "gcr.io/",
    "public.ecr.aws/",
)
_BIOCONTAINERS_TAG_RE = re.compile(r"^(?P<ver>[^-]+(?:-[^-]+)?)--(?P<build>.+)$")
_SIF_NAME_RE = re.compile(
    r"^(?:.+_)?(?P<name>[A-Za-z0-9._-]+?)-(?P<ver>[0-9][A-Za-z0-9.+_-]*?)"
    r"(?:--(?P<build>[A-Za-z0-9._-]+))?\.sif$"
)
_IMAGE_REF_RE = re.compile(
    r"^[A-Za-z0-9._-]+(?::[0-9]+)?(?:/[A-Za-z0-9._-]+)*(?::[A-Za-z0-9._-]+)?(?:@sha256:[a-fA-F0-9]+)?$"
)


def parse_container_reference(
    raw_ref: str,
    source_override: str | None = None,
    evidence_override: VersionEvidence | None = None,
) -> tuple[ParsedTool | None, str | None, str | None]:
    """Parse a single Docker/Apptainer image reference into a ``ParsedTool``.

    Args:
        raw_ref: Raw container reference line or URI.
        source_override: Optional source label (for example ``nextflow`` when
            extracted from a Nextflow directive).
        evidence_override: Optional evidence level override (for example
            ``static-directive`` or ``executed-report`` from Nextflow).

    Returns:
        Tuple of ``(ParsedTool or None, optional warning, unparsed line or None)``.
    """
    cleaned = raw_ref.strip()
    if not cleaned or cleaned.startswith("#"):
        return None, None, None

    # Strip trailing inline comment if separated by whitespace
    if " #" in cleaned:
        cleaned = cleaned.split(" #", 1)[0].strip()

    # Handle Singularity/Apptainer .sif filenames
    if cleaned.endswith(".sif") and "/" not in cleaned and ":" not in cleaned:
        sif_match = _SIF_NAME_RE.match(cleaned)
        if sif_match:
            ver = sif_match.group("ver")
            build = sif_match.group("build")
            return (
                ParsedTool(
                    name=sif_match.group("name"),
                    version=ver,
                    source=source_override or "container",
                    pinned=not is_unpinned_version(ver),
                    evidence=evidence_override or VersionEvidence.INFERRED,
                    build_string=build,
                ),
                None,
                None,
            )
        base_name = cleaned[:-4]
        return (
            ParsedTool(
                name=base_name,
                version=None,
                source=source_override or "container",
                pinned=False,
                evidence=evidence_override or VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
            None,
        )

    for scheme in _CONTAINER_SCHEMES:
        if cleaned.startswith(scheme):
            cleaned = cleaned[len(scheme) :]
            break

    # Reject spaces or unsupported multi-word lines
    if any(ch.isspace() for ch in cleaned) or not _IMAGE_REF_RE.match(cleaned):
        return (
            None,
            f"Could not parse container reference: {raw_ref.strip()!r}.",
            raw_ref.strip(),
        )

    # Separate optional @sha256:... digest
    digest: str | None = None
    if "@" in cleaned:
        cleaned, digest = cleaned.split("@", 1)

    last_slash = cleaned.rfind("/")
    prefix_path = cleaned[: last_slash + 1] if last_slash != -1 else ""
    last_part = cleaned[last_slash + 1 :]

    if ":" in last_part:
        image_name, raw_tag = last_part.split(":", 1)
    else:
        image_name, raw_tag = last_part, None

    if not image_name:
        return (
            None,
            f"Could not parse container image name: {raw_ref.strip()!r}.",
            raw_ref.strip(),
        )

    lower_prefix = prefix_path.lower()
    is_biocontainers = "biocontainers/" in lower_prefix or (
        "community.wave.seqera.io/" in lower_prefix
    )

    if image_name.startswith("mulled-v2-"):
        return (
            ParsedTool(
                name=image_name,
                version=raw_tag,
                source=source_override or "container",
                pinned=False,
                evidence=evidence_override
                or (
                    VersionEvidence.INFERRED
                    if raw_tag and "--" in raw_tag
                    else VersionEvidence.ENVIRONMENT_PIN
                ),
            ),
            (
                f"Multi-tool BioContainers image '{image_name}' cannot be "
                "expanded to individual tools statically."
            ),
            None,
        )

    if raw_tag is None:
        warning: str | None = None
        if digest:
            warning = (
                f"Container '{image_name}' is pinned only by digest ({digest[:18]}...) "
                "with no version tag."
            )
        return (
            ParsedTool(
                name=image_name,
                version=None,
                source=source_override or "container",
                pinned=False,
                evidence=evidence_override or VersionEvidence.ENVIRONMENT_PIN,
            ),
            warning,
            None,
        )

    if raw_tag.lower() == "latest":
        return (
            ParsedTool(
                name=image_name,
                version="latest",
                source=source_override or "container",
                pinned=False,
                evidence=evidence_override or VersionEvidence.ENVIRONMENT_PIN,
            ),
            None,
            None,
        )

    build_string: str | None = None
    version_str = raw_tag
    bio_match = _BIOCONTAINERS_TAG_RE.match(raw_tag)
    derived_from_biocontainers = bool(
        bio_match and (is_biocontainers or "--" in raw_tag)
    )
    if bio_match and derived_from_biocontainers:
        version_str = bio_match.group("ver")
        build_string = bio_match.group("build")

    pinned = not is_unpinned_version(version_str)
    default_evidence = (
        VersionEvidence.INFERRED
        if derived_from_biocontainers
        else VersionEvidence.ENVIRONMENT_PIN
    )
    return (
        ParsedTool(
            name=image_name,
            version=version_str,
            source=source_override or "container",
            pinned=pinned,
            evidence=evidence_override or default_evidence,
            build_string=build_string,
        ),
        None,
        None,
    )


def is_container_list(text: str) -> bool:
    """Detect whether text represents a list of Docker/Apptainer container images.

    Args:
        text: Raw input text.

    Returns:
        True when non-comment lines look like container image references.
    """
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not lines:
        return False

    strong_signals = 0
    valid_refs = 0
    for line in lines:
        lowered = line.lower()
        if (
            lowered.startswith(_CONTAINER_SCHEMES)
            or any(reg in lowered for reg in _KNOWN_REGISTRIES)
            or lowered.endswith(".sif")
            or "@sha256:" in lowered
        ):
            strong_signals += 1
            valid_refs += 1
            continue
        if (
            not any(ch.isspace() for ch in line)
            and "/" in line
            and ":" in line.rsplit("/", 1)[-1]
            and _IMAGE_REF_RE.match(line)
        ):
            strong_signals += 1
            valid_refs += 1
            continue
        if (
            not any(ch.isspace() for ch in line)
            and ":" in line
            and _IMAGE_REF_RE.match(line)
        ):
            valid_refs += 1

    return strong_signals > 0 and valid_refs == len(lines)


def parse_containers(text: str) -> tuple[list[ParsedTool], list[str], list[str]]:
    """Parse a Docker/Apptainer container reference list.

    Args:
        text: Raw container list text (one reference per line).

    Returns:
        Tuple of ``(normalised tools, warnings, unparsed_lines)``.
    """
    raw_tools: list[ParsedTool] = []
    warnings: list[str] = []
    unparsed_lines: list[str] = []

    for raw_line in text.splitlines():
        tool, warning, unparsed = parse_container_reference(raw_line)
        if warning:
            warnings.append(warning)
        if unparsed:
            unparsed_lines.append(unparsed)
        if tool:
            raw_tools.append(tool)

    deduped, conflict_warnings = merge_parsed_tools(raw_tools)
    unpinned_warnings = collect_unpinned_warnings(deduped)
    return deduped, [*warnings, *conflict_warnings, *unpinned_warnings], unparsed_lines
