"""Inventory normalisation and GapReport assembly for methods generation and export."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from methodsmith.models import (
    CitationRecord,
    CitationRole,
    ConfidenceLevel,
    DatabaseRecord,
    ErrorCode,
    GapReport,
    MethodsmithError,
    ProvenanceRecord,
    ToolRecord,
    VersionEvidence,
)


class NormalizedTool(BaseModel):
    """Tool entry enriched with optional linked citation key and supplied parameters."""

    record: ToolRecord
    citation_key: str | None = None
    parameters: str | None = None


class NormalizedInventory(BaseModel):
    """Validated and normalised inventory ready for generation, export, and checking."""

    tools: list[NormalizedTool] = Field(default_factory=list)
    databases: list[DatabaseRecord] = Field(default_factory=list)
    citations: list[CitationRecord] = Field(default_factory=list)
    gaps: GapReport = Field(default_factory=GapReport)
    generated_on: date
    supplied_parameters: str | None = None


def _coerce_tool_record(raw: Any) -> NormalizedTool:
    if not isinstance(raw, dict):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Each item in inventory.tools must be an object.",
            hint="Supply tool dictionaries from parse_environment or resolve_tool.",
        )

    name = raw.get("name") or raw.get("canonical_name")
    if not isinstance(name, str) or not name.strip():
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Tool entry in inventory.tools is missing a valid 'name'.",
            hint="Ensure every tool object contains a non-empty 'name' field.",
        )

    raw_conf = str(raw.get("confidence", "medium")).strip().lower()
    if raw_conf not in {"high", "medium", "low"}:
        raw_conf = "medium"

    version_val = raw.get("version")
    version_str = str(version_val).strip() if version_val is not None else None
    if version_str == "":
        version_str = None

    pinned = bool(raw.get("pinned", version_str is not None))
    raw_evidence = raw.get("evidence")
    evidence: VersionEvidence | None = None
    if isinstance(raw_evidence, str) and raw_evidence.strip():
        try:
            evidence = VersionEvidence(raw_evidence.strip().lower())
        except ValueError:
            evidence = None

    record = ToolRecord(
        name=name.strip(),
        canonical_name=(
            str(raw["canonical_name"]).strip()
            if isinstance(raw.get("canonical_name"), str)
            and raw["canonical_name"].strip()
            else None
        ),
        version=version_str,
        pinned=pinned,
        evidence=evidence,
        source=str(raw.get("source") or "unknown").strip(),
        homepage=(
            str(raw["homepage"]).strip()
            if isinstance(raw.get("homepage"), str) and raw["homepage"].strip()
            else None
        ),
        biotools_id=(
            str(raw["biotools_id"]).strip()
            if isinstance(raw.get("biotools_id"), str) and raw["biotools_id"].strip()
            else None
        ),
        licence=(
            str(raw["licence"]).strip()
            if isinstance(raw.get("licence"), str) and raw["licence"].strip()
            else None
        ),
        confidence=ConfidenceLevel(raw_conf),
        matched_via=str(raw.get("matched_via") or "parsed").strip(),
        alternatives=(
            list(raw["alternatives"])
            if isinstance(raw.get("alternatives"), list)
            else []
        ),
    )

    citation_key = (
        str(raw["citation_key"]).strip()
        if isinstance(raw.get("citation_key"), str) and raw["citation_key"].strip()
        else None
    )
    params_raw = raw.get("parameters")
    parameters = (
        str(params_raw).strip()
        if isinstance(params_raw, str) and params_raw.strip()
        else None
    )
    return NormalizedTool(
        record=record,
        citation_key=citation_key,
        parameters=parameters,
    )


def _coerce_database_record(raw: Any) -> DatabaseRecord:
    if not isinstance(raw, dict):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Each item in inventory.databases must be an object.",
            hint="Supply database records from detect_databases.",
        )

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Database entry in inventory.databases is missing 'name'.",
            hint="Ensure every database entry has a non-empty 'name'.",
        )

    raw_conf = str(raw.get("confidence", "medium")).strip().lower()
    if raw_conf not in {"high", "medium", "low"}:
        raw_conf = "medium"

    ver_raw = raw.get("version")
    version = str(ver_raw).strip() if ver_raw is not None else None
    if version == "":
        version = None

    return DatabaseRecord(
        name=name.strip(),
        version=version,
        source=(
            str(raw["source"]).strip()
            if isinstance(raw.get("source"), str) and raw["source"].strip()
            else None
        ),
        method=str(raw.get("method") or "explicit-field").strip(),
        evidence=str(raw.get("evidence") or "supplied in inventory").strip(),
        confidence=ConfidenceLevel(raw_conf),
    )


def _coerce_citation_record(
    raw: Any,
    fallback_role: CitationRole = CitationRole.PREFERRED,
) -> tuple[CitationRecord, str | None]:
    if not isinstance(raw, dict):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Each item in inventory.citations must be an object.",
            hint="Supply citation records produced by get_citation.",
        )

    tool_hint = (
        str(raw["tool"]).strip()
        if isinstance(raw.get("tool"), str) and raw["tool"].strip()
        else None
    )

    try:
        prov_raw = raw.get("provenance") or {}
        if not isinstance(prov_raw, dict):
            raise ValueError("provenance must be an object")
        retrieved_raw = prov_raw.get("retrieved_on")
        retrieved_date = (
            date.fromisoformat(str(retrieved_raw))
            if retrieved_raw is not None
            else datetime.now(tz=UTC).date()
        )
        provenance = ProvenanceRecord(
            source=str(prov_raw.get("source") or "supplied"),
            identifier=str(
                prov_raw.get("identifier") or tool_hint or raw.get("key") or "unknown"
            ),
            url=str(prov_raw.get("url") or f"https://doi.org/{raw.get('doi', '')}"),
            retrieved_on=retrieved_date,
        )

        raw_role = str(raw.get("role") or fallback_role.value).strip().lower()
        role = (
            CitationRole.ALTERNATE
            if raw_role == "alternate"
            else CitationRole.PREFERRED
        )
        raw_conf = str(raw.get("confidence") or "high").strip().lower()
        if raw_conf not in {"high", "medium", "low"}:
            raw_conf = "medium"

        key = str(raw.get("key") or "").strip()
        doi = str(raw.get("doi") or "").strip()
        formatted = str(raw.get("formatted") or "").strip()
        if not key or not doi:
            raise ValueError("citation record requires 'key' and 'doi'")
        if not formatted:
            formatted = f"@misc{{{key},\n  doi = {{{doi}}}\n}}"

        record = CitationRecord(
            key=key,
            doi=doi,
            formatted=formatted,
            role=role,
            provenance=provenance,
            confidence=ConfidenceLevel(raw_conf),
        )
    except (ValidationError, ValueError) as exc:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Invalid citation record in inventory: {exc}",
            hint="Supply citation objects containing 'key', 'doi', and 'provenance'.",
        ) from exc

    return record, tool_hint


def _link_citations_to_tools(
    tools: list[NormalizedTool],
    citations_with_hints: list[tuple[CitationRecord, str | None]],
) -> None:
    """Attach preferred citation keys to matching tools deterministically."""
    preferred_by_ident: dict[str, str] = {}
    for citation, tool_hint in citations_with_hints:
        if citation.role != CitationRole.PREFERRED:
            continue
        if tool_hint:
            preferred_by_ident.setdefault(tool_hint.lower(), citation.key)
        prov_ident = citation.provenance.identifier.strip().lower()
        if prov_ident:
            preferred_by_ident.setdefault(prov_ident, citation.key)

    for tool in tools:
        if tool.citation_key is not None:
            continue
        candidates = [tool.record.name.lower()]
        if tool.record.canonical_name:
            candidates.append(tool.record.canonical_name.lower())
        if tool.record.biotools_id:
            candidates.append(tool.record.biotools_id.lower())
        for cand in candidates:
            if cand in preferred_by_ident:
                tool.citation_key = preferred_by_ident[cand]
                break


def build_gap_report(
    tools: list[NormalizedTool],
    databases: list[DatabaseRecord],
    citations: list[CitationRecord],
    existing_gaps: dict[str, Any] | None = None,
    unresolved_databases: list[Any] | None = None,
    extra_unparsed_lines: list[Any] | None = None,
) -> GapReport:
    """Build a complete ``GapReport`` from normalised inventory records.

    Covers tools without citations, databases without versions, ambiguous
    matches, unpinned versions, and unparsed lines.

    Args:
        tools: Normalised tools list.
        databases: Normalised databases list.
        citations: Normalised citations list.
        existing_gaps: Optional pre-existing gaps dictionary to merge.
        unresolved_databases: Optional ``unresolved[]`` entries from
            ``detect_databases``.
        extra_unparsed_lines: Optional unparsed lines from ``parse_environment``.

    Returns:
        Deduplicated ``GapReport`` preserving deterministic order.
    """
    gaps_dict = existing_gaps if isinstance(existing_gaps, dict) else {}

    tools_without_citation: list[str] = []
    unpinned_versions: list[str] = []
    versions_without_executed_evidence: list[str] = []
    ambiguous_matches: list[dict[str, Any]] = []
    databases_without_version: list[str] = []
    unparsed_lines: list[str] = []

    def _add_unique_str(target: list[str], value: str) -> None:
        clean = value.strip()
        if clean and clean not in target:
            target.append(clean)

    for item in gaps_dict.get("tools_without_citation", []):
        if isinstance(item, str):
            _add_unique_str(tools_without_citation, item)
    for item in gaps_dict.get("unpinned_versions", []):
        if isinstance(item, str):
            _add_unique_str(unpinned_versions, item)
    for item in gaps_dict.get("versions_without_executed_evidence", []):
        if isinstance(item, str):
            _add_unique_str(versions_without_executed_evidence, item)
    for item in gaps_dict.get("databases_without_version", []):
        if isinstance(item, str):
            _add_unique_str(databases_without_version, item)
    for item in gaps_dict.get("ambiguous_matches", []):
        if isinstance(item, dict):
            ambiguous_matches.append(item)
    for item in gaps_dict.get("unparsed_lines", []):
        if isinstance(item, str):
            _add_unique_str(unparsed_lines, item)
    for item in extra_unparsed_lines or []:
        if isinstance(item, str):
            _add_unique_str(unparsed_lines, item)

    low_conf_citation_keys = {
        c.key for c in citations if c.confidence == ConfidenceLevel.LOW
    }
    seen_ambiguous_tools = {
        str(a.get("tool", "")).lower() for a in ambiguous_matches if isinstance(a, dict)
    }

    for norm_tool in tools:
        t = norm_tool.record
        if norm_tool.citation_key is None:
            _add_unique_str(tools_without_citation, t.name)
        if not t.pinned:
            _add_unique_str(unpinned_versions, t.name)
        if t.evidence != VersionEvidence.EXECUTED_REPORT or not t.pinned:
            _add_unique_str(versions_without_executed_evidence, t.name)
        is_ambiguous = (
            t.confidence == ConfidenceLevel.LOW
            or bool(t.alternatives)
            or (norm_tool.citation_key in low_conf_citation_keys)
        )
        if is_ambiguous and t.name.lower() not in seen_ambiguous_tools:
            ambiguous_matches.append(
                {
                    "tool": t.name,
                    "confidence": t.confidence.value,
                    "candidates": t.alternatives,
                }
            )
            seen_ambiguous_tools.add(t.name.lower())

    for db in databases:
        if db.version is None:
            _add_unique_str(databases_without_version, db.name)
    for item in unresolved_databases or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            _add_unique_str(databases_without_version, item["name"])
        elif isinstance(item, str):
            _add_unique_str(databases_without_version, item)

    return GapReport(
        tools_without_citation=tools_without_citation,
        databases_without_version=databases_without_version,
        ambiguous_matches=ambiguous_matches,
        unpinned_versions=unpinned_versions,
        versions_without_executed_evidence=versions_without_executed_evidence,
        unparsed_lines=unparsed_lines,
    )


def normalize_inventory(raw_inventory: Any) -> NormalizedInventory:
    """Validate and normalise a raw inventory dictionary from MCP callers.

    Accepts ``Inventory`` structures as well as bundles
    containing ``unresolved`` databases or ``get_citation`` shapes.

    Args:
        raw_inventory: Raw inventory dictionary supplied to an M5 tool.

    Returns:
        Validated ``NormalizedInventory`` with linked citation keys and a
        complete ``GapReport``.

    Raises:
        MethodsmithError: With ``ErrorCode.INVALID_INPUT`` if the inventory is
            not a valid dictionary or contains malformed records.
    """
    if not isinstance(raw_inventory, dict):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Inventory must be a JSON object.",
            hint=(
                "Pass an inventory object containing 'tools', 'databases', "
                "and 'citations'."
            ),
        )

    if (
        "tools" not in raw_inventory
        and "databases" not in raw_inventory
        and "citations" not in raw_inventory
    ):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=(
                "Inventory must contain at least one of 'tools', 'databases', "
                "or 'citations'."
            ),
            hint=(
                "Provide a structured inventory built from earlier "
                "methodsmith tool outputs."
            ),
        )

    raw_tools = raw_inventory.get("tools", [])
    if not isinstance(raw_tools, list):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Inventory 'tools' must be a list.",
            hint="Provide a list of tool objects.",
        )
    tools = [_coerce_tool_record(t) for t in raw_tools]

    raw_dbs = raw_inventory.get("databases", [])
    if not isinstance(raw_dbs, list):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Inventory 'databases' must be a list.",
            hint="Provide a list of database objects.",
        )
    databases = [_coerce_database_record(d) for d in raw_dbs]

    raw_cits = raw_inventory.get("citations", [])
    if not isinstance(raw_cits, list):
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Inventory 'citations' must be a list.",
            hint="Provide a list of citation objects.",
        )

    citations_with_hints: list[tuple[CitationRecord, str | None]] = []
    for item in raw_cits:
        if isinstance(item, dict) and "preferred" in item:
            tool_label = (
                str(item["tool"]).strip()
                if isinstance(item.get("tool"), str) and item["tool"].strip()
                else None
            )
            pref = item.get("preferred")
            if isinstance(pref, dict):
                rec, hint = _coerce_citation_record(pref, CitationRole.PREFERRED)
                citations_with_hints.append((rec, hint or tool_label))
            for alt in item.get("alternates") or []:
                if isinstance(alt, dict):
                    rec, hint = _coerce_citation_record(alt, CitationRole.ALTERNATE)
                    citations_with_hints.append((rec, hint or tool_label))
        else:
            citations_with_hints.append(_coerce_citation_record(item))

    _link_citations_to_tools(tools, citations_with_hints)
    citations = [rec for rec, _ in citations_with_hints]

    gen_raw = raw_inventory.get("generated_on")
    if gen_raw is not None:
        try:
            generated_on = date.fromisoformat(str(gen_raw))
        except ValueError as exc:
            raise MethodsmithError(
                code=ErrorCode.INVALID_INPUT,
                message=f"Invalid 'generated_on' date: {gen_raw!r}.",
                hint="Use ISO-8601 YYYY-MM-DD format.",
            ) from exc
    else:
        generated_on = datetime.now(tz=UTC).date()

    unresolved_raw = raw_inventory.get("unresolved")
    unresolved_list = unresolved_raw if isinstance(unresolved_raw, list) else None
    unparsed_raw = raw_inventory.get("unparsed_lines")
    unparsed_list = unparsed_raw if isinstance(unparsed_raw, list) else None

    gaps = build_gap_report(
        tools=tools,
        databases=databases,
        citations=citations,
        existing_gaps=raw_inventory.get("gaps"),
        unresolved_databases=unresolved_list,
        extra_unparsed_lines=unparsed_list,
    )

    params_raw = raw_inventory.get("parameters")
    supplied_parameters = (
        str(params_raw).strip()
        if isinstance(params_raw, str) and params_raw.strip()
        else None
    )

    return NormalizedInventory(
        tools=tools,
        databases=databases,
        citations=citations,
        gaps=gaps,
        generated_on=generated_on,
        supplied_parameters=supplied_parameters,
    )
