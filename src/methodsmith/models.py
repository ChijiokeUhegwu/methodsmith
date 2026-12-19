"""Pydantic data models and structured error types for methodsmith."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConfidenceLevel(StrEnum):
    """Confidence level attached to a resolved tool, database, or citation."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class CitationRole(StrEnum):
    """Role of a citation within a tool's citation list."""

    PREFERRED = "preferred"
    ALTERNATE = "alternate"


class VersionEvidence(StrEnum):
    """Evidence level describing how a tool version was established."""

    EXECUTED_REPORT = "executed-report"
    ENVIRONMENT_PIN = "environment-pin"
    STATIC_DIRECTIVE = "static-directive"
    INFERRED = "inferred"


class ErrorCode(StrEnum):
    """Standard error codes returned by MCP tools."""

    INVALID_INPUT = "INVALID_INPUT"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    PARSE_ERROR = "PARSE_ERROR"
    NOT_FOUND = "NOT_FOUND"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    OFFLINE_CACHE_MISS = "OFFLINE_CACHE_MISS"
    INPUT_TOO_LARGE = "INPUT_TOO_LARGE"
    PATH_NOT_ALLOWED = "PATH_NOT_ALLOWED"


class ErrorDetail(BaseModel):
    """Detailed structured error payload returned to MCP clients.

    Attributes:
        code: Machine-readable error code.
        message: Clear description of what failed.
        hint: Actionable guidance for resolving the error.
    """

    model_config = ConfigDict(frozen=True)

    code: ErrorCode
    message: str
    hint: str


class ErrorResponse(BaseModel):
    """Top-level error envelope returned by MCP tools on failure.

    Attributes:
        error: Structured error detail.
    """

    model_config = ConfigDict(frozen=True)

    error: ErrorDetail


class MethodsmithError(Exception):
    """Domain exception carrying a structured error payload.

    Args:
        code: Machine-readable error code.
        message: Clear explanation of the failure.
        hint: Suggested corrective action.
    """

    def __init__(self, code: ErrorCode, message: str, hint: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def to_response(self) -> ErrorResponse:
        """Convert this exception into a serialisable ErrorResponse model.

        Returns:
            An ErrorResponse wrapping the error code, message, and hint.
        """
        return ErrorResponse(
            error=ErrorDetail(
                code=self.code,
                message=self.message,
                hint=self.hint,
            )
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialise this exception as a JSON-compatible dictionary.

        Returns:
            Dictionary matching the standard error shape.
        """
        return self.to_response().model_dump(mode="json")


class ParsedTool(BaseModel):
    """Normalised tool entry emitted by environment parsers.

    Attributes:
        name: Package or tool name as found in the input.
        version: Version specification as found, or None when absent.
        source: Origin ecosystem or channel (for example ``conda``,
            ``bioconda``, ``conda-forge``, or ``pip``).
        pinned: Whether the version is pinned to an exact release.
        evidence: How the version was established (``executed-report``,
            ``environment-pin``, ``static-directive``, or ``inferred``).
        build_string: Conda build string if present in the input.
        channel: Conda channel prefix if explicitly specified.
    """

    name: str
    version: str | None = None
    source: str
    pinned: bool
    evidence: VersionEvidence = VersionEvidence.ENVIRONMENT_PIN
    build_string: str | None = None
    channel: str | None = None


class ParseEnvironmentData(BaseModel):
    """Structured ``data`` payload returned by ``parse_environment``.

    Attributes:
        detected_format: Identified input format (for example ``conda``,
            ``nextflow``, ``containers``, or ``tools``).
        tools: Normalised list of parsed tool entries.
        unparsed_lines: Input lines that could not be understood, if any.
    """

    detected_format: str
    tools: list[ParsedTool] = Field(default_factory=list)
    unparsed_lines: list[str] = Field(default_factory=list)


class ToolResponse(BaseModel):
    """Standard MCP tool success envelope.

    Attributes:
        summary: Human-readable overview of the tool result.
        data: Structured payload specific to the tool.
        warnings: Non-fatal issues, unpinned flags, or conflict notices.
    """

    summary: str
    data: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


class ToolRecord(BaseModel):
    """Canonical resolved tool record.

    Attributes:
        name: Tool name as found in the input.
        canonical_name: Canonical tool name after resolution, or None.
        version: Exact version string as found, or None.
        pinned: False when missing, ranged, or marked as ``latest``.
        evidence: How the version was established, if known from parsing.
        source: Origin ecosystem (``conda``, ``conda-forge``, ``bioconda``,
            ``container``, ``nextflow``, ``plain``, or ``pip``).
        homepage: Upstream homepage URL, if resolved.
        biotools_id: bio.tools identifier, if resolved.
        licence: Software licence identifier, if known.
        confidence: Confidence level of the resolution match.
        matched_via: Resolver source used to establish the match.
        alternatives: Candidate alternative matches when ambiguous.
    """

    name: str
    canonical_name: str | None = None
    version: str | None = None
    pinned: bool = False
    evidence: VersionEvidence | None = None
    source: str
    homepage: str | None = None
    biotools_id: str | None = None
    licence: str | None = None
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    matched_via: str = "unmatched"
    alternatives: list[dict[str, Any]] = Field(default_factory=list)


class DatabaseRecord(BaseModel):
    """Detected reference database record.

    Attributes:
        name: Canonical or detected database name.
        version: Version string or build date, or None if undetermined.
        source: Source file or configuration where the database appeared.
        method: Detection method (``explicit-field``, ``path-pattern``,
            ``probe``, or ``user-supplied``).
        evidence: Supporting snippet or field from the input.
        confidence: Confidence level for the detected version.
    """

    name: str
    version: str | None = None
    source: str | None = None
    method: str
    evidence: str
    confidence: ConfidenceLevel


class ProvenanceRecord(BaseModel):
    """Provenance metadata required on every citation.

    Attributes:
        source: Registry or metadata source name.
        identifier: Identifier queried in that source.
        url: API endpoint or URL queried.
        retrieved_on: ISO date when the record was retrieved.
    """

    source: str
    identifier: str
    url: str
    retrieved_on: date


class CitationRecord(BaseModel):
    """Resolved citation record.

    Attributes:
        key: Citation key used in generated methods text.
        doi: Digital Object Identifier.
        formatted: Formatted citation string in the requested style.
        role: Whether this is the preferred or an alternate citation.
        provenance: Source, identifier, URL, and retrieval date.
        confidence: Confidence level (low when sources disagree).
    """

    key: str
    doi: str
    formatted: str
    role: CitationRole = CitationRole.PREFERRED
    provenance: ProvenanceRecord
    confidence: ConfidenceLevel


class GapReport(BaseModel):
    """Unresolved items and reproducibility gaps.

    Attributes:
        tools_without_citation: Tools for which no citation could be resolved.
        databases_without_version: Databases detected without a version.
        ambiguous_matches: Tools with multiple candidate matches.
        unpinned_versions: Tools with missing, ranged, or ``latest`` versions.
        versions_without_executed_evidence: Tools whose version is not
            confirmed by an executed report.
        unparsed_lines: Input lines that could not be understood.
    """

    tools_without_citation: list[str] = Field(default_factory=list)
    databases_without_version: list[str] = Field(default_factory=list)
    ambiguous_matches: list[dict[str, Any]] = Field(default_factory=list)
    unpinned_versions: list[str] = Field(default_factory=list)
    versions_without_executed_evidence: list[str] = Field(default_factory=list)
    unparsed_lines: list[str] = Field(default_factory=list)


class Inventory(BaseModel):
    """Complete environment inventory bundle.

    Attributes:
        tools: Normalised and/or resolved tool records.
        databases: Detected reference database records.
        citations: Resolved citation records.
        gaps: Gaps report summarising unresolved or unpinned items.
        generated_on: ISO date when the inventory was generated.
    """

    tools: list[ToolRecord] = Field(default_factory=list)
    databases: list[DatabaseRecord] = Field(default_factory=list)
    citations: list[CitationRecord] = Field(default_factory=list)
    gaps: GapReport = Field(default_factory=GapReport)
    generated_on: date
