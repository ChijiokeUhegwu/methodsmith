"""Reference database detection from configs, paths, and user-supplied hints."""

from __future__ import annotations

import re

from methodsmith.databases.registry import DatabaseSpec, load_database_registry
from methodsmith.models import (
    ConfidenceLevel,
    DatabaseRecord,
    ErrorCode,
    MethodsmithError,
    ToolResponse,
)
from methodsmith.parsers import MAX_INPUT_BYTES, resolve_input_text
from methodsmith.parsers.nextflow import _strip_groovy_comments

_NULL_LIKE = frozenset({"", "null", "none", "nil", "false", "true"})
_KV_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9_.-]+)\s*(?:=|:)\s*(?:'([^']*)'|\"([^\"]*)\"|([^\s#]+))"
)
_GENERIC_VERSION_PATTERNS = (
    re.compile(r"(?P<version>20\d{2}-\d{2}-\d{2}(?:\.\d+)?)"),
    re.compile(r"(?P<version>20\d{6})"),
    re.compile(r"(?i)(?:release[_-]?|v)(?P<version>\d+\.\d+(?:\.\d+)?)"),
)
_GENERIC_DB_KEY_RE = re.compile(r"^[a-z0-9_]+(?:_db|_database)$")
_METHOD_PRIORITY = {
    "explicit-field": 3,
    "probe": 2,
    "path-pattern": 1,
}


def _strip_hash_comments(text: str) -> str:
    """Remove ``#`` comments outside single/double quotes."""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        in_single = False
        in_double = False
        cut_idx: int | None = None
        for idx, ch in enumerate(line):
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch == "#" and not in_single and not in_double:
                cut_idx = idx
                break
        cleaned_lines.append(line[:cut_idx] if cut_idx is not None else line)
    return "\n".join(cleaned_lines)


def _extract_kv_pairs(text: str) -> list[tuple[str, str, str]]:
    """Extract ``(raw_key, normalised_key, value)`` tuples from config text."""
    stripped = _strip_hash_comments(_strip_groovy_comments(text))
    pairs: list[tuple[str, str, str]] = []
    for line in stripped.splitlines():
        match = _KV_LINE_RE.match(line)
        if not match:
            continue
        raw_key = match.group(1).strip()
        val_raw = (
            match.group(2)
            if match.group(2) is not None
            else (match.group(3) if match.group(3) is not None else match.group(4))
        )
        if val_raw is None:
            continue
        val = val_raw.strip().rstrip(",")
        if val.lower() in _NULL_LIKE:
            continue
        norm_key = raw_key.split(".")[-1].lower()
        pairs.append((raw_key, norm_key, val))
    return pairs


def _match_path_version(value: str, spec: DatabaseSpec) -> str | None:
    """Extract a version or build date from a database path using spec patterns."""
    for pat in spec.path_patterns:
        match = re.search(pat, value)
        if match:
            ver = match.group("version").strip()
            if ver:
                return ver
    for generic_pat in _GENERIC_VERSION_PATTERNS:
        match = generic_pat.search(value)
        if match:
            ver = match.group("version").strip()
            if ver:
                return ver
    return None


def _match_probe_version(
    hints: str, spec: DatabaseSpec
) -> tuple[str | None, str | None]:
    """Match tool-specific database command output in ``hints``."""
    for pat in spec.probe_patterns:
        match = re.search(pat, hints)
        if match:
            ver = match.group("version").strip()
            if ver:
                snippet = match.group(0).strip()
                return ver, snippet[:120]
    return None, None


def _record_best(
    resolved: dict[str, DatabaseRecord],
    order: list[str],
    record: DatabaseRecord,
) -> None:
    """Store the highest-priority DatabaseRecord per canonical database name."""
    key = record.name.lower()
    if key not in resolved:
        resolved[key] = record
        order.append(key)
        return
    existing = resolved[key]
    if _METHOD_PRIORITY.get(record.method, 0) > _METHOD_PRIORITY.get(
        existing.method, 0
    ):
        resolved[key] = record


def _record_unresolved(
    unresolved: dict[str, dict[str, str]],
    unresolved_order: list[str],
    name: str,
    evidence: str,
    how_to_check: str,
) -> None:
    key = name.lower()
    if key in unresolved:
        return
    unresolved[key] = {
        "name": name,
        "evidence": evidence,
        "prompt": (
            f"Could not determine version for {name} (from {evidence}). {how_to_check}"
        ),
    }
    unresolved_order.append(key)


def detect_databases_input(
    content: str | None = None,
    path: str | None = None,
    hints: str | None = None,
) -> ToolResponse:
    """Detect reference databases and versions from configs, paths, and hints.

    Implements ``FR-020``, ``FR-021``, ``FR-022``, ``FR-023``, ``FR-024``,
    ``FR-029``, ``FR-030``, ``FR-034``, ``FR-036``, and ``FR-037``.

    Args:
        content: Raw configuration, path list, or log content.
        path: Local filesystem path to a readable regular file.
        hints: Optional user-supplied tool/database version command output.

    Returns:
        ``ToolResponse`` containing ``data.databases[]``, ``data.unresolved[]``,
        ``summary``, and ``warnings[]``.

    Raises:
        MethodsmithError: With ``INVALID_INPUT``, ``INPUT_TOO_LARGE``,
            ``PATH_NOT_ALLOWED``, or ``PARSE_ERROR`` on invalid inputs.
    """
    if content is not None and path is not None:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Provide either 'content' or 'path', not both.",
            hint="Pass raw text in 'content' or a file path in 'path'.",
        )

    if hints is not None and len(hints.encode("utf-8")) > MAX_INPUT_BYTES:
        raise MethodsmithError(
            code=ErrorCode.INPUT_TOO_LARGE,
            message=f"Hints content exceeds the {MAX_INPUT_BYTES}-byte limit.",
            hint="Provide a shorter command-output snippet in 'hints'.",
        )

    text = ""
    source_label = "content"
    if content is not None or path is not None:
        text = resolve_input_text(content=content, path=path)
        source_label = "path" if path is not None else "content"
    elif hints is None or not hints.strip():
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Provide 'content', 'path', or non-empty 'hints'.",
            hint="Supply a config/log file or command output in 'hints'.",
        )

    registry = load_database_registry()
    resolved: dict[str, DatabaseRecord] = {}
    resolved_order: list[str] = []
    unresolved: dict[str, dict[str, str]] = {}
    unresolved_order: list[str] = []

    kv_pairs = _extract_kv_pairs(text) if text else []

    # 1. Explicit fields and configured path fields
    for raw_key, norm_key, val in kv_pairs:
        matched_spec = False
        for spec in registry:
            if norm_key in spec.explicit_fields:
                matched_spec = True
                _record_best(
                    resolved,
                    resolved_order,
                    DatabaseRecord(
                        name=spec.name,
                        version=val,
                        source=source_label,
                        method="explicit-field",
                        evidence=f"{raw_key} field",
                        confidence=ConfidenceLevel.HIGH,
                    ),
                )
            elif norm_key in spec.path_fields:
                matched_spec = True
                ver = _match_path_version(val, spec)
                if ver is not None:
                    _record_best(
                        resolved,
                        resolved_order,
                        DatabaseRecord(
                            name=spec.name,
                            version=ver,
                            source=source_label,
                            method="path-pattern",
                            evidence=f"{raw_key} path",
                            confidence=ConfidenceLevel.MEDIUM,
                        ),
                    )
                else:
                    _record_unresolved(
                        unresolved,
                        unresolved_order,
                        spec.name,
                        f"{raw_key} path",
                        spec.how_to_check,
                    )

        # Catch unregistered *_db / *_database fields pointing to real paths/archives
        if (
            not matched_spec
            and _GENERIC_DB_KEY_RE.match(norm_key)
            and ("/" in val or "\\" in val or "." in val)
        ):
            db_base = re.sub(r"_(?:db|database)$", "", norm_key)
            db_name = db_base.upper() if len(db_base) <= 5 else db_base.capitalize()
            ver = None
            for pat in _GENERIC_VERSION_PATTERNS:
                m = pat.search(val)
                if m:
                    ver = m.group("version").strip()
                    break
            if ver is not None:
                _record_best(
                    resolved,
                    resolved_order,
                    DatabaseRecord(
                        name=db_name,
                        version=ver,
                        source=source_label,
                        method="path-pattern",
                        evidence=f"{raw_key} path",
                        confidence=ConfidenceLevel.MEDIUM,
                    ),
                )
            else:
                _record_unresolved(
                    unresolved,
                    unresolved_order,
                    db_name,
                    f"{raw_key} path",
                    "Supply the release version or build date for this database.",
                )

    # 2. Raw path/filename lines in text not written as key=value pairs
    if text:
        cleaned_text = _strip_hash_comments(_strip_groovy_comments(text))
        for raw_line in cleaned_text.splitlines():
            line = raw_line.strip()
            if not line or _KV_LINE_RE.match(line):
                continue
            lowered_line = line.lower()
            for spec in registry:
                if any(
                    re.search(
                        rf"(?:^|[^a-z0-9]){re.escape(alias)}(?:[^a-z0-9]|$)",
                        lowered_line,
                    )
                    for alias in spec.aliases
                ):
                    ver = _match_path_version(line, spec)
                    if ver is not None:
                        _record_best(
                            resolved,
                            resolved_order,
                            DatabaseRecord(
                                name=spec.name,
                                version=ver,
                                source=source_label,
                                method="path-pattern",
                                evidence=line[:120],
                                confidence=ConfidenceLevel.MEDIUM,
                            ),
                        )
                    else:
                        _record_unresolved(
                            unresolved,
                            unresolved_order,
                            spec.name,
                            line[:120],
                            spec.how_to_check,
                        )

    # 3. User-supplied command output probes (hints)
    if hints and hints.strip():
        for spec in registry:
            ver, snippet = _match_probe_version(hints, spec)
            if ver is not None and snippet is not None:
                _record_best(
                    resolved,
                    resolved_order,
                    DatabaseRecord(
                        name=spec.name,
                        version=ver,
                        source="hints",
                        method="probe",
                        evidence=snippet,
                        confidence=ConfidenceLevel.HIGH,
                    ),
                )
            elif any(
                re.search(
                    rf"(?:^|[^a-z0-9]){re.escape(alias)}(?:[^a-z0-9]|$)", hints.lower()
                )
                for alias in spec.aliases
            ):
                _record_unresolved(
                    unresolved,
                    unresolved_order,
                    spec.name,
                    "supplied hints",
                    spec.how_to_check,
                )

    # Remove from unresolved any database resolved via higher-priority evidence
    final_unresolved = [unresolved[k] for k in unresolved_order if k not in resolved]
    final_databases = [resolved[k] for k in resolved_order]

    warnings = [
        (
            f"{item['name']} version could not be determined from "
            f"{item['evidence']}. Please supply the version."
        )
        for item in final_unresolved
    ]

    summary = _build_summary(final_databases, final_unresolved)
    return ToolResponse(
        summary=summary,
        data={
            "databases": [db.model_dump(mode="json") for db in final_databases],
            "unresolved": final_unresolved,
        },
        warnings=warnings,
    )


def _build_summary(
    databases: list[DatabaseRecord],
    unresolved: list[dict[str, str]],
) -> str:
    """Build a concise human-readable summary for ``detect_databases``."""
    db_count = len(databases)
    unres_count = len(unresolved)

    if db_count == 0 and unres_count == 0:
        return "No reference databases detected."
    if db_count == 1 and unres_count == 0:
        method = databases[0].method
        if method == "path-pattern":
            return "Found 1 database with a version inferred from the path."
        if method == "explicit-field":
            return "Found 1 database with an explicit version field."
        return "Found 1 database with a version from supplied hints."
    if unres_count == 0:
        return f"Found {db_count} databases with detected versions."
    if db_count == 0:
        word = "database" if unres_count == 1 else "databases"
        return f"Found {unres_count} unresolved {word} requiring a version."
    return (
        f"Found {db_count + unres_count} databases "
        f"({db_count} with version, {unres_count} unresolved)."
    )
