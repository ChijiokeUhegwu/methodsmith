"""Report bundler exporting Markdown, BibTeX, and JSON artefacts."""

from __future__ import annotations

import json
from typing import Any

from methodsmith.methods.gaps import NormalizedInventory, normalize_inventory
from methodsmith.methods.generator import generate_methods_draft
from methodsmith.models import ErrorCode, Inventory, MethodsmithError, ToolResponse

VALID_EXPORT_FORMATS = frozenset({"markdown", "bibtex", "json", "all"})


def _render_markdown(inv: NormalizedInventory, methods_paragraph: str | None) -> str:
    lines: list[str] = [
        "# methodsmith Environment & Methods Report",
        "",
        f"Generated on: `{inv.generated_on.isoformat()}`",
        "",
    ]

    if methods_paragraph:
        lines.extend(
            [
                "## Draft Methods Paragraph",
                "",
                methods_paragraph,
                "",
            ]
        )

    lines.extend(
        [
            "## Tool Inventory",
            "",
        ]
    )
    if inv.tools:
        lines.extend(
            [
                "| Tool | Canonical | Version | Pinned | Evidence | Source | "
                "bio.tools ID | Confidence | Matched Via |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for item in inv.tools:
            t = item.record
            ev_label = t.evidence.value if t.evidence is not None else "-"
            lines.append(
                f"| {t.name} | {t.canonical_name or '-'} | {t.version or 'unpinned'} "
                f"| {'yes' if t.pinned else 'no'} | {ev_label} | {t.source} "
                f"| {t.biotools_id or '-'} | {t.confidence.value} | {t.matched_via} |"
            )
    else:
        lines.append("_No tools recorded._")
    lines.append("")

    lines.extend(["## Reference Databases", ""])
    if inv.databases:
        lines.extend(
            [
                "| Database | Version | Method | Evidence | Confidence |",
                "|---|---|---|---|---|",
            ]
        )
        for db in inv.databases:
            lines.append(
                f"| {db.name} | {db.version or 'unresolved'} | {db.method} "
                f"| {db.evidence} | {db.confidence.value} |"
            )
    else:
        lines.append("_No reference databases recorded._")
    lines.append("")

    lines.extend(["## Citations & Provenance", ""])
    if inv.citations:
        for cit in inv.citations:
            prov = cit.provenance
            lines.append(
                f"- **{cit.key}** (`{cit.role.value}`, "
                f"confidence: `{cit.confidence.value}`): "
                f"DOI `{cit.doi}` — source `{prov.source}` (`{prov.identifier}`), "
                f"retrieved `{prov.retrieved_on.isoformat()}` ({prov.url})"
            )
    else:
        lines.append("_No citations resolved._")
    lines.append("")

    gaps = inv.gaps
    missing_cits = ", ".join(gaps.tools_without_citation) or "None"
    missing_dbs = ", ".join(gaps.databases_without_version) or "None"
    unpinned = ", ".join(gaps.unpinned_versions) or "None"
    no_exec = ", ".join(gaps.versions_without_executed_evidence) or "None"
    lines.extend(
        [
            "## Gaps Report",
            "",
            f"- **Tools without citation:** {missing_cits}",
            f"- **Databases without version:** {missing_dbs}",
            f"- **Unpinned versions:** {unpinned}",
            f"- **Versions without executed evidence:** {no_exec}",
            f"- **Ambiguous matches:** {len(gaps.ambiguous_matches)}",
            f"- **Unparsed lines:** {len(gaps.unparsed_lines)}",
            "",
        ]
    )
    if gaps.ambiguous_matches:
        lines.append("### Ambiguous Matches")
        for match in gaps.ambiguous_matches:
            lines.append(
                f"- `{match.get('tool')}` (confidence: `{match.get('confidence')}`)"
            )
        lines.append("")
    if gaps.unparsed_lines:
        lines.append("### Unparsed Lines")
        for unparsed in gaps.unparsed_lines:
            lines.append(f"- `{unparsed}`")
        lines.append("")

    return "\n".join(lines)


def _render_bibtex_bundle(inv: NormalizedInventory) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if not inv.citations:
        warnings.append("Inventory contains no resolved citations for BibTeX export.")
        return "% No resolved citations available.\n", warnings

    blocks: list[str] = []
    seen_keys: set[str] = set()
    for cit in inv.citations:
        if cit.key in seen_keys:
            continue
        seen_keys.add(cit.key)
        prov = cit.provenance
        header = (
            f"% role={cit.role.value}; confidence={cit.confidence.value}; "
            f"source={prov.source}; identifier={prov.identifier}; "
            f"retrieved_on={prov.retrieved_on.isoformat()}"
        )
        blocks.append(f"{header}\n{cit.formatted}")

    if inv.gaps.tools_without_citation:
        warnings.append(
            "Tools omitted from BibTeX (no citation resolved): "
            + ", ".join(inv.gaps.tools_without_citation)
            + "."
        )
    return "\n\n".join(blocks) + "\n", warnings


def _render_json_bundle(
    inv: NormalizedInventory,
    methods_data: dict[str, Any] | None,
) -> str:
    inventory_model = Inventory(
        tools=[item.record for item in inv.tools],
        databases=inv.databases,
        citations=inv.citations,
        gaps=inv.gaps,
        generated_on=inv.generated_on,
    )
    bundle: dict[str, Any] = inventory_model.model_dump(mode="json")
    if methods_data is not None:
        bundle["methods_draft"] = methods_data
    return json.dumps(bundle, indent=2) + "\n"


def export_inventory_report(
    inventory: dict[str, Any],
    format: str = "markdown",
) -> ToolResponse:
    """Bundle inventory, citations, methods draft, and gaps report for export.

    Args:
        inventory: Verified inventory dictionary.
        format: Requested output format (``markdown``, ``bibtex``, ``json``, or
            ``all``).

    Returns:
        ``ToolResponse`` with ``data.files[]`` entries ``{name, mime, content}``.

    Raises:
        MethodsmithError: With ``ErrorCode.INVALID_INPUT`` for invalid
            inventory or unsupported export format.
    """
    norm_format = format.strip().lower()
    if norm_format not in VALID_EXPORT_FORMATS:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Unsupported export format '{format}'.",
            hint="Use one of: markdown, bibtex, json, all.",
        )

    inv = normalize_inventory(inventory)
    warnings: list[str] = []

    methods_data: dict[str, Any] | None = None
    if inv.tools or any(db.version is not None for db in inv.databases):
        draft = generate_methods_draft(inventory)
        methods_data = draft.data
        warnings.extend(draft.warnings)

    files: list[dict[str, str]] = []
    if norm_format in {"markdown", "all"}:
        paragraph = (
            str(methods_data["paragraph"])
            if methods_data and "paragraph" in methods_data
            else None
        )
        files.append(
            {
                "name": "methods_report.md",
                "mime": "text/markdown",
                "content": _render_markdown(inv, paragraph),
            }
        )

    if norm_format in {"bibtex", "all"}:
        bib_content, bib_warnings = _render_bibtex_bundle(inv)
        for w in bib_warnings:
            if w not in warnings:
                warnings.append(w)
        files.append(
            {
                "name": "references.bib",
                "mime": "application/x-bibtex",
                "content": bib_content,
            }
        )

    if norm_format in {"json", "all"}:
        files.append(
            {
                "name": "inventory_report.json",
                "mime": "application/json",
                "content": _render_json_bundle(inv, methods_data),
            }
        )

    file_names = ", ".join(f["name"] for f in files)
    plural = "s" if len(files) != 1 else ""
    summary = f"Exported {len(files)} report file{plural}: {file_names}."
    return ToolResponse(
        summary=summary,
        data={"files": files},
        warnings=warnings,
    )
