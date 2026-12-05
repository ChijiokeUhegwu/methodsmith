"""FastMCP server setup and MCP tool registration for methodsmith."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from methodsmith import __version__
from methodsmith.databases import detect_databases_input
from methodsmith.methods import (
    check_methods_against_inventory,
    export_inventory_report,
    generate_methods_draft,
)
from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.parsers import parse_environment_input
from methodsmith.resolvers import get_citation_entry, resolve_tool_entry

mcp = FastMCP(
    name="methodsmith",
    instructions=(
        "Read-only bioinformatics environment parser, citation resolver, and "
        "methods text drafter. Every fact carries provenance; unresolved items "
        "are reported rather than guessed."
    ),
    version=__version__,
    mask_error_details=True,
)


@mcp.tool(
    name="parse_environment",
    description=(
        "Detect the pipeline environment input type and extract a normalised "
        "list of tools and versions. Accepts raw text via 'content' or a local "
        "file path via 'path'."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def parse_environment(
    content: str | None = None,
    path: str | None = None,
    format: str | None = None,
) -> dict[str, Any]:
    """Parse a pipeline environment description into normalised tool records.

    Args:
        content: Pasted environment file content (mutually exclusive with ``path``).
        path: Local path to a readable regular environment file.
        format: Optional format hint (``conda``, ``nextflow``, ``containers``,
            or ``tools``).

    Returns:
        Structured dictionary with ``summary``, ``data``, and ``warnings`` on
        success, or ``error`` (``code``, ``message``, ``hint``) on failure.
    """
    try:
        response = parse_environment_input(
            content=content,
            path=path,
            format=format,
        )
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="An unexpected error occurred while parsing the environment.",
            hint="Verify that the input is valid text in a supported format.",
        ).to_dict()


@mcp.tool(
    name="resolve_tool",
    description=(
        "Resolve a tool or package name to a canonical record with homepage, "
        "bio.tools identifier, licence, match confidence, and provenance."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def resolve_tool(
    name: str,
    version: str | None = None,
    ecosystem: str | None = None,
) -> dict[str, Any]:
    """Resolve a bioinformatics tool name to canonical registry metadata.

    Args:
        name: Tool or package name to resolve.
        version: Optional version string from environment parsing.
        ecosystem: Optional ecosystem hint (``conda``, ``container``,
            ``nf-core``, or ``unknown``).

    Returns:
        Structured dictionary with ``summary``, ``data``, and ``warnings`` on
        success, or ``error`` (``code``, ``message``, ``hint``) on failure.
    """
    try:
        response = resolve_tool_entry(
            name=name,
            version=version,
            ecosystem=ecosystem,
        )
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.UPSTREAM_UNAVAILABLE,
            message="An unexpected error occurred while resolving the tool.",
            hint="Verify the tool name and retry later.",
        ).to_dict()


@mcp.tool(
    name="get_citation",
    description=(
        "Resolve the preferred citation and any alternate citations for a "
        "tool from verified metadata sources with provenance and confidence."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def get_citation(
    tool: str | dict[str, Any],
    style: str = "bibtex",
) -> dict[str, Any]:
    """Find and format verified citations for a resolved tool or tool name.

    Args:
        tool: Tool name string or a resolved tool record dictionary.
        style: Output format (``bibtex``, ``ris``, or ``text``).

    Returns:
        Structured dictionary with ``summary``, ``data`` (``preferred`` and
        ``alternates``), and ``warnings`` on success, or ``error`` on failure.
    """
    try:
        response = get_citation_entry(tool=tool, style=style)
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.UPSTREAM_UNAVAILABLE,
            message="An unexpected error occurred while resolving citations.",
            hint="Verify the tool identifier and retry later.",
        ).to_dict()


@mcp.tool(
    name="detect_databases",
    description=(
        "Find reference databases and their versions from explicit config "
        "fields, paths/filenames, and supplied command-output hints. Reports "
        "databases without determinable versions in unresolved[]."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def detect_databases(
    content: str | None = None,
    path: str | None = None,
    hints: str | None = None,
) -> dict[str, Any]:
    """Detect reference databases and infer versions statically.

    Args:
        content: Configuration or log text (mutually exclusive with ``path``).
        path: Local path to a readable regular file.
        hints: Optional pasted command-output snippet from database tools.

    Returns:
        Structured dictionary with ``summary``, ``data`` (``databases`` and
        ``unresolved``), and ``warnings`` on success, or ``error`` on failure.
    """
    try:
        response = detect_databases_input(
            content=content,
            path=path,
            hints=hints,
        )
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.PARSE_ERROR,
            message="An unexpected error occurred while detecting databases.",
            hint="Check input formatting and retry.",
        ).to_dict()


@mcp.tool(
    name="generate_methods",
    description=(
        "Draft a deterministic software and reference-database methods "
        "paragraph using only verified facts from the inventory."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def generate_methods(
    inventory: dict[str, Any],
    voice: str = "passive",
    length: str = "concise",
    max_words: int | None = None,
    journal_style: str | None = None,
    include_availability_placeholder: bool = False,
) -> dict[str, Any]:
    """Generate a reproducible draft methods paragraph from an inventory.

    Args:
        inventory: Verified inventory dictionary containing tools, databases,
            and citations.
        voice: Narrative voice (``passive`` or ``active``).
        length: Verbosity style (``concise``, ``detailed``, or ``thesis``).
        max_words: Optional adaptive word-count target.
        journal_style: Optional journal formatting hint.
        include_availability_placeholder: Append data/code availability
            placeholder when True.

    Returns:
        Structured dictionary with ``summary``, ``data`` (``paragraph``,
        ``citation_keys``, ``placeholders``), and ``warnings``, or ``error``.
    """
    try:
        response = generate_methods_draft(
            inventory=inventory,
            voice=voice,
            length=length,
            max_words=max_words,
            journal_style=journal_style,
            include_availability_placeholder=include_availability_placeholder,
        )
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="An unexpected error occurred while generating methods text.",
            hint="Verify the inventory structure and parameters.",
        ).to_dict()


@mcp.tool(
    name="export_report",
    description=(
        "Bundle the inventory, verified citations, methods draft, and complete "
        "gaps report in Markdown, BibTeX, or JSON format."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def export_report(
    inventory: dict[str, Any],
    format: str = "markdown",
) -> dict[str, Any]:
    """Export a bundled environment, citation, and gaps report.

    Args:
        inventory: Verified inventory dictionary.
        format: Output format (``markdown``, ``bibtex``, ``json``, or ``all``).

    Returns:
        Structured dictionary with ``summary``, ``data.files[]``, and
        ``warnings``, or ``error``.
    """
    try:
        response = export_inventory_report(inventory=inventory, format=format)
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="An unexpected error occurred while exporting the report.",
            hint="Verify the inventory structure and export format.",
        ).to_dict()


@mcp.tool(
    name="check_methods_text",
    description=(
        "Compare an existing methods paragraph against a verified inventory "
        "and report missing tools, version mismatches, uncited tools, and "
        "unrecognised mentions."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False},
)
def check_methods_text(
    text: str,
    inventory: dict[str, Any],
) -> dict[str, Any]:
    """Audit an existing methods paragraph against an environment inventory.

    Args:
        text: Draft or published methods paragraph text.
        inventory: Verified inventory dictionary.

    Returns:
        Structured dictionary with ``summary``, ``data`` (``missing_tools``,
        ``version_mismatches``, ``uncited_tools``, ``unrecognised_mentions``),
        and ``warnings``, or ``error``.
    """
    try:
        response = check_methods_against_inventory(text=text, inventory=inventory)
        return response.model_dump(mode="json")
    except MethodsmithError as exc:
        return exc.to_dict()
    except Exception:
        return MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="An unexpected error occurred while checking methods text.",
            hint="Verify the text and inventory inputs.",
        ).to_dict()


def main() -> None:
    """Start the methodsmith MCP server over stdio transport."""
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
