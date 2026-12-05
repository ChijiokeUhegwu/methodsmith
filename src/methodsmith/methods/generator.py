"""Deterministic template-based methods paragraph generator (PRD section 12)."""

from __future__ import annotations

from typing import Any

from methodsmith.methods.gaps import (
    NormalizedInventory,
    NormalizedTool,
    normalize_inventory,
)
from methodsmith.models import ErrorCode, MethodsmithError, ToolResponse

VALID_VOICES = frozenset({"passive", "active"})
VALID_LENGTHS = frozenset({"concise", "detailed", "thesis"})
_PARAM_PLACEHOLDER = "[PARAMETERS NOT SUPPLIED]"
_AVAILABILITY_PLACEHOLDER = "[DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]"


def _format_citation_marker(key: str, journal_style: str | None) -> str:
    if journal_style and journal_style.strip().lower() in {"nature", "science"}:
        return f"({key})"
    return f"[{key}]"


def _format_tool_phrase(
    norm_tool: NormalizedTool,
    journal_style: str | None,
    compact: bool = False,
) -> str:
    """Format a single tool mention with exact version and citation key."""
    t = norm_tool.record
    display_name = t.name
    if t.version:
        if t.pinned:
            ver_part = (
                f"v{t.version}" if not t.version.lower().startswith("v") else t.version
            )
        else:
            ver_part = f"({t.version}; unpinned)" if not compact else f"({t.version})"
    else:
        ver_part = "(version unpinned)" if not compact else "(unpinned)"

    bits = [display_name, ver_part]
    if norm_tool.parameters and not compact:
        bits.append(f"({norm_tool.parameters})")
    if norm_tool.citation_key:
        bits.append(_format_citation_marker(norm_tool.citation_key, journal_style))
    return " ".join(bits)


def _join_english(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _format_databases_phrase(inv: NormalizedInventory, compact: bool = False) -> str:
    versioned = [db for db in inv.databases if db.version is not None]
    if not versioned:
        return ""
    parts: list[str] = []
    for db in versioned:
        ver = db.version or ""
        if compact:
            parts.append(f"{db.name} ({ver})")
        else:
            parts.append(f"{db.name} (version {ver})")
    return _join_english(parts)


def _render_template(
    inv: NormalizedInventory,
    voice: str,
    length: str,
    journal_style: str | None,
    include_availability_placeholder: bool,
    compact_ultra: bool = False,
) -> tuple[str, list[str]]:
    """Render deterministic methods prose for a given length tier."""
    tool_phrases = [
        _format_tool_phrase(t, journal_style=journal_style, compact=compact_ultra)
        for t in inv.tools
    ]
    tools_joined = _join_english(tool_phrases)
    db_phrase = _format_databases_phrase(inv, compact=compact_ultra)

    has_any_tool_params = any(t.parameters is not None for t in inv.tools)
    has_params = inv.supplied_parameters is not None or has_any_tool_params
    placeholders: list[str] = []

    if compact_ultra:
        segments: list[str] = []
        if tools_joined:
            prefix = "Tools:" if voice == "passive" else "We used"
            segments.append(f"{prefix} {tools_joined}.")
        if db_phrase:
            segments.append(f"Databases: {db_phrase}.")
        if not has_params:
            placeholders.append(_PARAM_PLACEHOLDER)
            segments.append(_PARAM_PLACEHOLDER)
        if include_availability_placeholder:
            placeholders.append(_AVAILABILITY_PLACEHOLDER)
            segments.append(_AVAILABILITY_PLACEHOLDER)
        return " ".join(segments).strip(), placeholders

    sentences: list[str] = []
    if tools_joined:
        if voice == "active":
            lead = "We processed the data using"
        else:
            lead = "Data processing was performed using"
        if length == "concise":
            sentence = f"{lead} {tools_joined}"
            if db_phrase:
                sentence += f" against {db_phrase}"
            if inv.supplied_parameters:
                sentence += f" with parameters {inv.supplied_parameters}"
            elif not has_params:
                placeholders.append(_PARAM_PLACEHOLDER)
                sentence += f" ({_PARAM_PLACEHOLDER})"
            sentences.append(sentence + ".")
        else:
            sentences.append(f"{lead} {tools_joined}.")
            if db_phrase:
                if voice == "active":
                    db_plural = (
                        "s" if len([d for d in inv.databases if d.version]) > 1 else ""
                    )
                    sentences.append(
                        f"We queried the {db_phrase} reference database{db_plural}."
                    )
                else:
                    sentences.append(f"Reference comparisons used {db_phrase}.")
            if inv.supplied_parameters:
                if voice == "active":
                    sentences.append(
                        "We applied the following parameters: "
                        f"{inv.supplied_parameters}."
                    )
                else:
                    sentences.append(
                        "Analysis parameters were configured as: "
                        f"{inv.supplied_parameters}."
                    )
            elif not has_params:
                placeholders.append(_PARAM_PLACEHOLDER)
                sentences.append(f"Tool runtime settings: {_PARAM_PLACEHOLDER}.")

    elif db_phrase:
        if voice == "active":
            sentences.append(f"We queried the {db_phrase} reference database.")
        else:
            sentences.append(f"Reference comparisons were performed with {db_phrase}.")

    if length == "thesis" and inv.tools:
        sources = sorted({t.record.source for t in inv.tools if t.record.source})
        src_note = _join_english(sources) if sources else "documented environment"
        unpinned_count = len(inv.gaps.unpinned_versions)
        uncited_count = len(inv.gaps.tools_without_citation)
        unres_db_count = len(inv.gaps.databases_without_version)
        sentences.append(
            f"Software versions were recorded from {src_note} metadata "
            f"({len(inv.tools)} tools; {unpinned_count} unpinned, "
            f"{uncited_count} without resolved citations, and "
            f"{unres_db_count} databases without detected versions)."
        )

    if include_availability_placeholder:
        placeholders.append(_AVAILABILITY_PLACEHOLDER)
        sentences.append(_AVAILABILITY_PLACEHOLDER)

    return " ".join(sentences).strip(), placeholders


def generate_methods_draft(
    inventory: dict[str, Any],
    voice: str = "passive",
    length: str = "concise",
    max_words: int | None = None,
    journal_style: str | None = None,
    include_availability_placeholder: bool = False,
) -> ToolResponse:
    """Draft a deterministic methods paragraph from a verified inventory.

    Implements ``FR-025``, ``FR-026``, ``FR-028``, ``FR-029``, and PRD
    section 12 rules. Never invents tools, versions, parameters, or citations.
    When ``max_words`` is supplied, dynamically steps down template verbosity
    without altering or dropping verified tools, versions, databases, or
    citation keys; if the minimum factual enumeration still exceeds
    ``max_words``, all facts are retained and a warning is returned.

    Args:
        inventory: Verified inventory object containing tools, databases, and
            citations.
        voice: Narrative voice (``passive`` or ``active``).
        length: Target verbosity (``concise``, ``detailed``, or ``thesis``).
        max_words: Optional soft/adaptive word-count target.
        journal_style: Optional journal formatting hint (for example
            ``nature`` or ``bioinformatics``).
        include_availability_placeholder: Append a data/code availability
            placeholder when True.

    Returns:
        ``ToolResponse`` with ``paragraph``, ``citation_keys[]``, and
        ``placeholders[]``.

    Raises:
        MethodsmithError: With ``ErrorCode.INVALID_INPUT`` on invalid options
            or malformed inventory input.
    """
    norm_voice = voice.strip().lower()
    if norm_voice not in VALID_VOICES:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Unsupported voice '{voice}'.",
            hint="Use 'passive' or 'active'.",
        )

    norm_length = length.strip().lower()
    if norm_length not in VALID_LENGTHS:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Unsupported length style '{length}'.",
            hint="Use one of: concise, detailed, thesis.",
        )

    if max_words is not None and max_words <= 0:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="max_words must be a positive integer.",
            hint="Provide a positive word limit or omit max_words.",
        )

    inv = normalize_inventory(inventory)
    warnings: list[str] = []

    if not inv.tools and not [db for db in inv.databases if db.version is not None]:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Inventory contains no tools or versioned databases to describe.",
            hint="Parse an environment or detect databases before generating methods.",
        )

    tier_order: list[tuple[str, bool]]
    if norm_length == "thesis":
        tier_order = [
            ("thesis", False),
            ("detailed", False),
            ("concise", False),
            ("concise", True),
        ]
    elif norm_length == "detailed":
        tier_order = [("detailed", False), ("concise", False), ("concise", True)]
    else:
        tier_order = [("concise", False), ("concise", True)]

    paragraph, placeholders = _render_template(
        inv=inv,
        voice=norm_voice,
        length=tier_order[0][0],
        journal_style=journal_style,
        include_availability_placeholder=include_availability_placeholder,
        compact_ultra=tier_order[0][1],
    )

    if max_words is not None and len(paragraph.split()) > max_words:
        for tier_len, ultra in tier_order[1:]:
            candidate, cand_placeholders = _render_template(
                inv=inv,
                voice=norm_voice,
                length=tier_len,
                journal_style=journal_style,
                include_availability_placeholder=include_availability_placeholder,
                compact_ultra=ultra,
            )
            paragraph = candidate
            placeholders = cand_placeholders
            if len(paragraph.split()) <= max_words:
                break

        actual_words = len(paragraph.split())
        if actual_words > max_words:
            warnings.append(
                f"Minimum factual methods draft is {actual_words} words, exceeding "
                f"max_words={max_words}; all verified tools, versions, and citation "
                "keys were retained without truncation."
            )

    if inv.gaps.unpinned_versions:
        warnings.append(
            "Unpinned tool versions in inventory: "
            + ", ".join(inv.gaps.unpinned_versions)
            + "."
        )
    if inv.gaps.tools_without_citation:
        warnings.append(
            "Tools without resolved citations: "
            + ", ".join(inv.gaps.tools_without_citation)
            + "."
        )
    if inv.gaps.databases_without_version:
        warnings.append(
            "Databases without detected versions (omitted from methods text): "
            + ", ".join(inv.gaps.databases_without_version)
            + "."
        )

    citation_keys: list[str] = []
    for norm_tool in inv.tools:
        if norm_tool.citation_key and norm_tool.citation_key not in citation_keys:
            citation_keys.append(norm_tool.citation_key)

    word_count = len(paragraph.split())
    versioned_db_count = len([db for db in inv.databases if db.version is not None])
    summary = (
        f"Drafted a {word_count}-word methods paragraph citing "
        f"{len(citation_keys)} citation{'s' if len(citation_keys) != 1 else ''} "
        f"across {len(inv.tools)} tool{'s' if len(inv.tools) != 1 else ''} and "
        f"{versioned_db_count} database{'s' if versioned_db_count != 1 else ''}."
    )

    return ToolResponse(
        summary=summary,
        data={
            "paragraph": paragraph,
            "citation_keys": citation_keys,
            "placeholders": placeholders,
        },
        warnings=warnings,
    )
