"""Unit tests for Pydantic models and error envelopes."""

from __future__ import annotations

from datetime import date

from methodsmith.models import (
    CitationRecord,
    CitationRole,
    ConfidenceLevel,
    DatabaseRecord,
    ErrorCode,
    ErrorResponse,
    GapReport,
    Inventory,
    MethodsmithError,
    ParsedTool,
    ParseEnvironmentData,
    ProvenanceRecord,
    ToolRecord,
    ToolResponse,
    VersionEvidence,
)


def test_methodsmith_error_envelope_shape() -> None:
    """MethodsmithError serialises to the standard error envelope."""
    err = MethodsmithError(
        code=ErrorCode.UNSUPPORTED_FORMAT,
        message="Could not detect the input format.",
        hint="Supply a format hint or use a supported file type.",
    )
    payload = err.to_dict()
    assert payload == {
        "error": {
            "code": "UNSUPPORTED_FORMAT",
            "message": "Could not detect the input format.",
            "hint": "Supply a format hint or use a supported file type.",
        }
    }
    validated = ErrorResponse.model_validate(payload)
    assert validated.error.code == ErrorCode.UNSUPPORTED_FORMAT


def test_parse_environment_response_models() -> None:
    """ToolResponse and ParseEnvironmentData preserve required fields."""
    tool = ParsedTool(
        name="samtools",
        version="1.19.2",
        source="bioconda",
        pinned=True,
        evidence=VersionEvidence.ENVIRONMENT_PIN,
        build_string="h50ea8bc_1",
        channel="bioconda",
    )
    data = ParseEnvironmentData(detected_format="conda", tools=[tool])
    response = ToolResponse(
        summary="Parsed 1 tool from a conda environment.",
        data=data.model_dump(mode="json"),
        warnings=[],
    )
    dumped = response.model_dump(mode="json")
    assert dumped["summary"] == "Parsed 1 tool from a conda environment."
    assert dumped["data"]["detected_format"] == "conda"
    assert dumped["data"]["tools"][0]["pinned"] is True
    assert dumped["data"]["tools"][0]["evidence"] == "environment-pin"
    assert dumped["warnings"] == []


def test_inventory_models() -> None:
    """Inventory models instantiate with expected defaults and enums."""
    today = date(2026, 12, 4)
    tool = ToolRecord(
        name="samtools",
        canonical_name="samtools",
        version="1.19.2",
        pinned=True,
        source="bioconda",
        confidence=ConfidenceLevel.HIGH,
        matched_via="bioconda",
    )
    db = DatabaseRecord(
        name="SILVA",
        version="138.1",
        source="config",
        method="explicit-field",
        evidence="params.silva_version = '138.1'",
        confidence=ConfidenceLevel.HIGH,
    )
    citation = CitationRecord(
        key="danecek2021",
        doi="10.1093/gigascience/giab008",
        formatted="@article{danecek2021, ...}",
        role=CitationRole.PREFERRED,
        provenance=ProvenanceRecord(
            source="bio.tools",
            identifier="samtools",
            url="https://bio.tools/api/tool/samtools?format=json",
            retrieved_on=today,
        ),
        confidence=ConfidenceLevel.HIGH,
    )
    gaps = GapReport(
        unpinned_versions=["trim-galore"],
        versions_without_executed_evidence=["samtools"],
    )
    inventory = Inventory(
        tools=[tool],
        databases=[db],
        citations=[citation],
        gaps=gaps,
        generated_on=today,
    )
    assert inventory.tools[0].confidence == ConfidenceLevel.HIGH
    assert inventory.citations[0].provenance.retrieved_on == today
    assert inventory.gaps.unpinned_versions == ["trim-galore"]
    assert inventory.gaps.versions_without_executed_evidence == ["samtools"]
