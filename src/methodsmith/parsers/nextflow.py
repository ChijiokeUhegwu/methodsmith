"""Static parser for Nextflow configs, inspect outputs, and version reports."""

from __future__ import annotations

import json
import re
from typing import Any

import yaml

from methodsmith.models import ErrorCode, MethodsmithError, ParsedTool, VersionEvidence
from methodsmith.parsers._common import (
    collect_unpinned_warnings,
    is_unpinned_version,
    merge_parsed_tools,
)
from methodsmith.parsers.conda import parse_conda_dep_string
from methodsmith.parsers.containers import parse_container_reference

_COMMENT_BLOCK_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_QUOTED_STR_RE = re.compile(
    r"'([^'\\]*(?:\\.[^'\\]*)*)'|\"([^\"\\]*(?:\\.[^\"\\]*)*)\""
)
_CONDA_DIRECTIVE_RE = re.compile(
    r"^\s*(?:[A-Za-z0-9_.:]+\.)?conda\s*(?:=\s*|\s+(?=['\"]))(.+?)\s*$"
)
_CONTAINER_DIRECTIVE_RE = re.compile(
    r"^\s*(?:[A-Za-z0-9_.:]+\.)?container\s*(?:=\s*|\s+(?=['\"]))(.+?)\s*$"
)
_NEXTFLOW_CONFIG_MARKER_RE = re.compile(
    r"(?:^|\n)\s*(?:process\s*\{|params\s*\{|profiles\s*\{|includeConfig\b|"
    r"withName\s*:|withLabel\s*:|(?:[A-Za-z0-9_.]+\.)?container\s*(?:=|\s['\"])|"
    r"(?:[A-Za-z0-9_.]+\.)?conda\s*(?:=|\s['\"]))"
)
_VERSIONS_KEY_RE = re.compile(r"^[A-Za-z0-9_.:/-]+$")
_NON_TOOL_VERSION_KEYS = frozenset({"workflow"})


def _strip_groovy_comments(text: str) -> str:
    """Remove ``/* ... */`` and ``// ...`` comments without breaking quoted URLs."""
    no_blocks = _COMMENT_BLOCK_RE.sub("", text)
    cleaned_lines: list[str] = []
    for line in no_blocks.splitlines():
        in_single = False
        in_double = False
        escaped = False
        cut_idx: int | None = None
        for idx, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\":
                escaped = True
                continue
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif (
                ch == "/"
                and not in_single
                and not in_double
                and idx + 1 < len(line)
                and line[idx + 1] == "/"
            ):
                cut_idx = idx
                break
        cleaned_lines.append(line[:cut_idx] if cut_idx is not None else line)
    return "\n".join(cleaned_lines)


def _extract_quoted_literals(expr: str) -> list[str]:
    """Extract string literals inside a Groovy directive or GString ternary."""
    values: list[str] = []
    for match in _QUOTED_STR_RE.finditer(expr):
        val = match.group(1) if match.group(1) is not None else match.group(2)
        if val is None or not val.strip():
            continue
        cleaned = val.strip()
        if "${" in cleaned:
            # Only inspect ternary branches after '?' when present so condition
            # literals like workflow.containerEngine == 'singularity' are skipped.
            branch_text = cleaned.split("?", 1)[1] if "?" in cleaned else cleaned
            inner_singles = re.findall(r"'([^'\\]*(?:\\.[^'\\]*)*)'", branch_text)
            if inner_singles:
                values.extend(
                    item.strip()
                    for item in inner_singles
                    if item.strip()
                    and ("/" in item or ":" in item or item.strip().endswith(".sif"))
                )
                continue
        values.append(cleaned)
    return values


def _extract_nested_versions_mapping(
    mapping: dict[Any, Any],
    source_label: str,
) -> tuple[list[ParsedTool], list[str]]:
    """Extract ``{process: {tool: version}}`` mappings from versions/MultiQC YAML."""
    tools: list[ParsedTool] = []
    warnings: list[str] = []

    for proc_key, proc_val in mapping.items():
        if str(proc_key).strip().lower() in _NON_TOOL_VERSION_KEYS:
            continue
        if not isinstance(proc_val, dict):
            continue
        for tool_name, version_val in proc_val.items():
            name = str(tool_name).strip()
            if not name:
                continue
            if version_val is None:
                tools.append(
                    ParsedTool(
                        name=name,
                        version=None,
                        source=source_label,
                        pinned=False,
                        evidence=VersionEvidence.EXECUTED_REPORT,
                    )
                )
            elif isinstance(version_val, (str, int, float)):
                ver_str = str(version_val).strip()
                tools.append(
                    ParsedTool(
                        name=name,
                        version=ver_str or None,
                        source=source_label,
                        pinned=not is_unpinned_version(ver_str or None),
                        evidence=VersionEvidence.EXECUTED_REPORT,
                    )
                )
            else:
                warnings.append(
                    f"Ignored non-scalar version entry for '{name}' in {proc_key}."
                )
    return tools, warnings


def _looks_like_versions_dict(loaded: Any) -> bool:
    """Return True if a YAML dict looks like nf-core versions.yml or MultiQC YAML."""
    if not isinstance(loaded, dict) or not loaded:
        return False
    if "dependencies" in loaded or "channels" in loaded:
        return False
    if "data" in loaded and isinstance(loaded["data"], dict):
        return _looks_like_versions_dict(loaded["data"])

    scalar_pair_count = 0
    for key, val in loaded.items():
        if not isinstance(key, str) or not _VERSIONS_KEY_RE.match(key.strip()):
            return False
        if not isinstance(val, dict) or not val:
            return False
        for inner_k, inner_v in val.items():
            if not isinstance(inner_k, str) or not _VERSIONS_KEY_RE.match(
                inner_k.strip()
            ):
                return False
            if inner_v is not None and not isinstance(inner_v, (str, int, float)):
                return False
            scalar_pair_count += 1
    return scalar_pair_count > 0


def is_nextflow_input(text: str) -> bool:
    """Detect Nextflow configs, inspect JSON, nf-core versions, or MultiQC versions.

    Args:
        text: Raw input text.

    Returns:
        True if the input matches any supported Nextflow representation.
    """
    stripped = text.strip()
    if not stripped:
        return False

    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed_json: Any = json.loads(stripped)
            if isinstance(parsed_json, dict):
                if "processes" in parsed_json and isinstance(
                    parsed_json["processes"], list
                ):
                    return True
                saved = parsed_json.get("report_saved_raw_data")
                if isinstance(saved, dict) and "multiqc_software_versions" in saved:
                    return True
                if "multiqc_software_versions" in parsed_json:
                    return True
        except ValueError:
            pass

    if (
        "# id: 'software_versions'" in stripped
        or '# id: "software_versions"' in stripped
    ):
        return True

    if _NEXTFLOW_CONFIG_MARKER_RE.search(stripped):
        return True

    try:
        loaded: Any = yaml.safe_load(stripped)
    except yaml.YAMLError:
        return False
    return _looks_like_versions_dict(loaded)


def _parse_nextflow_inspect_json(
    data: dict[str, Any],
) -> tuple[list[ParsedTool], list[str]]:
    """Parse ``nextflow inspect -format json`` output."""
    tools: list[ParsedTool] = []
    warnings: list[str] = ["Parsed from nextflow inspect output."]
    processes = data.get("processes")
    if not isinstance(processes, list):
        raise MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="Invalid nextflow inspect JSON: 'processes' must be a list.",
            hint="Supply output from 'nextflow inspect -format json'.",
        )

    for proc in processes:
        if not isinstance(proc, dict):
            continue
        container = proc.get("container")
        if isinstance(container, str) and container.strip():
            tool, warn, _ = parse_container_reference(
                container.strip(),
                source_override="nextflow",
                evidence_override=VersionEvidence.EXECUTED_REPORT,
            )
            if warn:
                warnings.append(warn)
            if tool:
                tools.append(tool)
        conda_spec = proc.get("conda")
        if isinstance(conda_spec, str) and conda_spec.strip():
            for token in conda_spec.strip().split():
                if token.endswith((".yml", ".yaml")):
                    warnings.append(
                        f"Nextflow conda directive references external file "
                        f"'{token}'; parse that file directly to extract packages."
                    )
                    continue
                tool, warn = parse_conda_dep_string(token)
                if warn:
                    warnings.append(warn)
                if tool:
                    tools.append(
                        tool.model_copy(
                            update={
                                "source": "nextflow",
                                "evidence": VersionEvidence.EXECUTED_REPORT,
                            }
                        )
                    )
    return tools, warnings


def _parse_container_expression(
    expr: str,
) -> tuple[list[ParsedTool], list[str]]:
    """Extract container references from a static or ternary Nextflow expression."""
    literals = _extract_quoted_literals(expr)
    if not literals:
        raw_val = expr.strip()
        if raw_val and not raw_val.startswith("$") and raw_val != "null":
            literals = [raw_val]

    # Prefer tagged registry images over raw Singularity SHA blob HTTP URLs
    tagged = [
        lit
        for lit in literals
        if not (lit.startswith("https://") and "/blobs/sha256/" in lit)
    ]
    candidates = tagged if tagged else literals

    tools: list[ParsedTool] = []
    warnings: list[str] = []
    for candidate in candidates:
        if candidate.startswith("https://") and "/blobs/sha256/" in candidate:
            warnings.append(
                "Ignored untagged Singularity blob URL without a container version tag."
            )
            continue
        if candidate.startswith(("https://", "http://")):
            candidate = candidate.split("://", 1)[1]
        if "$" in candidate and ":" not in candidate:
            warnings.append(
                f"Skipped unresolved Nextflow container expression: {candidate!r}."
            )
            continue
        tool, warn, _ = parse_container_reference(
            candidate,
            source_override="nextflow",
            evidence_override=VersionEvidence.STATIC_DIRECTIVE,
        )
        if warn:
            warnings.append(warn)
        if tool:
            tools.append(tool)
    return tools, warnings


def _parse_conda_expression(expr: str) -> tuple[list[ParsedTool], list[str]]:
    """Extract conda dependencies from a Nextflow ``conda`` directive expression."""
    literals = _extract_quoted_literals(expr)
    if not literals:
        raw_val = expr.strip()
        if raw_val and raw_val != "null":
            literals = [raw_val]

    tools: list[ParsedTool] = []
    warnings: list[str] = []
    for lit in literals:
        if lit.endswith((".yml", ".yaml")):
            warnings.append(
                f"Nextflow conda directive references external file '{lit}'; "
                "parse that file directly to extract its packages."
            )
            continue
        if "$" in lit:
            warnings.append(f"Skipped unresolved Nextflow conda expression: {lit!r}.")
            continue
        for token in lit.split():
            tool, warn = parse_conda_dep_string(token)
            if warn:
                warnings.append(warn)
            if tool:
                tools.append(
                    tool.model_copy(
                        update={
                            "source": "nextflow",
                            "evidence": VersionEvidence.STATIC_DIRECTIVE,
                        }
                    )
                )
    return tools, warnings


def _parse_nextflow_config_static(
    text: str,
) -> tuple[list[ParsedTool], list[str]]:
    """Statically extract process ``container`` and ``conda`` directives."""
    stripped_text = _strip_groovy_comments(text)
    lines = stripped_text.splitlines()
    tools: list[ParsedTool] = []
    warnings: list[str] = []

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        conda_match = _CONDA_DIRECTIVE_RE.match(line)
        container_match = _CONTAINER_DIRECTIVE_RE.match(line)

        if conda_match or container_match:
            expr = (
                conda_match.group(1) if conda_match else container_match.group(1)  # type: ignore[union-attr]
            )
            # Accumulate multi-line quoted or braced directive expressions statically
            open_quotes = expr.count('"') % 2 == 1 or expr.count("'") % 2 == 1
            open_braces = expr.count("{") > expr.count("}")
            while (open_quotes or open_braces) and idx + 1 < len(lines):
                idx += 1
                expr += " " + lines[idx].strip()
                open_quotes = expr.count('"') % 2 == 1 or expr.count("'") % 2 == 1
                open_braces = expr.count("{") > expr.count("}")

            if conda_match:
                found, dir_warnings = _parse_conda_expression(expr)
            else:
                found, dir_warnings = _parse_container_expression(expr)
            tools.extend(found)
            warnings.extend(dir_warnings)
        idx += 1

    if not tools:
        warnings.append(
            "No inline conda or container tool directives found in Nextflow config; "
            "supply module .nf files, versions.yml, software_versions_mqc.yaml, "
            "or nextflow inspect JSON for full tool extraction."
        )
    else:
        warnings.insert(
            0,
            "Extracted tools statically from Nextflow container/conda directives.",
        )

    return tools, warnings


def parse_nextflow(text: str) -> tuple[list[ParsedTool], list[str]]:
    """Statically parse Nextflow configs, inspect JSON, versions YAML, or MultiQC YAML.

    Never executes Nextflow or Groovy. Prefers explicit versions files over
    inferred directives and records which source was used.

    Args:
        text: Raw Nextflow input text.

    Returns:
        Tuple of ``(normalised tools, warnings)``.

    Raises:
        MethodsmithError: With ``ErrorCode.PARSE_ERROR`` on invalid Nextflow JSON
            or unrecognised Nextflow structures.
    """
    stripped = text.strip()
    warnings: list[str] = []
    tools: list[ParsedTool] = []

    # 1. Explicit MultiQC / nextflow inspect JSON
    if stripped.startswith("{"):
        try:
            json_data: Any = json.loads(stripped)
        except ValueError as exc:
            raise MethodsmithError(
                code=ErrorCode.PARSE_ERROR,
                message=f"Failed to parse Nextflow JSON: {exc}",
                hint="Verify that the supplied JSON is valid.",
            ) from exc

        if isinstance(json_data, dict):
            if "processes" in json_data:
                tools, warnings = _parse_nextflow_inspect_json(json_data)
            else:
                saved = json_data.get("report_saved_raw_data")
                sw_versions = (
                    saved.get("multiqc_software_versions")
                    if isinstance(saved, dict)
                    else json_data.get("multiqc_software_versions")
                )
                if isinstance(sw_versions, dict):
                    tools, warnings = _extract_nested_versions_mapping(
                        sw_versions, source_label="nextflow"
                    )
                    warnings.insert(
                        0,
                        "Parsed explicit MultiQC software versions section.",
                    )
                else:
                    raise MethodsmithError(
                        code=ErrorCode.PARSE_ERROR,
                        message="Unrecognised Nextflow JSON structure.",
                        hint=(
                            "Provide output from 'nextflow inspect -format json' "
                            "or MultiQC JSON with multiqc_software_versions."
                        ),
                    )
            deduped, conflict_warnings = merge_parsed_tools(tools)
            unpinned_warnings = collect_unpinned_warnings(deduped)
            return deduped, [*warnings, *conflict_warnings, *unpinned_warnings]

    # 2. Explicit nf-core versions.yml or MultiQC software_versions_mqc.yaml
    if not _NEXTFLOW_CONFIG_MARKER_RE.search(stripped):
        try:
            loaded_yaml: Any = yaml.safe_load(stripped)
        except yaml.YAMLError as exc:
            raise MethodsmithError(
                code=ErrorCode.PARSE_ERROR,
                message=f"Failed to parse Nextflow YAML: {exc}",
                hint="Verify that the versions YAML is valid.",
            ) from exc

        if isinstance(loaded_yaml, dict) and _looks_like_versions_dict(loaded_yaml):
            if "data" in loaded_yaml and isinstance(loaded_yaml["data"], dict):
                tools, warnings = _extract_nested_versions_mapping(
                    loaded_yaml["data"], source_label="nextflow"
                )
                warnings.insert(0, "Parsed explicit MultiQC software_versions YAML.")
            else:
                tools, warnings = _extract_nested_versions_mapping(
                    loaded_yaml, source_label="nextflow"
                )
                warnings.insert(0, "Parsed explicit nf-core versions.yml.")

            deduped, conflict_warnings = merge_parsed_tools(tools)
            unpinned_warnings = collect_unpinned_warnings(deduped)
            return deduped, [*warnings, *conflict_warnings, *unpinned_warnings]

    # 3. Static Nextflow config / .nf directives
    tools, warnings = _parse_nextflow_config_static(text)
    deduped, conflict_warnings = merge_parsed_tools(tools)
    unpinned_warnings = collect_unpinned_warnings(deduped)
    return deduped, [*warnings, *conflict_warnings, *unpinned_warnings]
