"""Unit and security tests for methods generation, report export, and text checking."""

from __future__ import annotations

import json
import socket
from typing import Any

import pytest

from methodsmith.methods import (
    check_methods_against_inventory,
    export_inventory_report,
    generate_methods_draft,
)
from methodsmith.models import ErrorCode, MethodsmithError


def _sample_inventory() -> dict[str, Any]:
    return {
        "tools": [
            {
                "name": "fastqc",
                "canonical_name": "FastQC",
                "version": "0.12.1",
                "pinned": True,
                "evidence": "executed-report",
                "source": "bioconda",
                "biotools_id": "fastqc",
                "confidence": "high",
                "matched_via": "conda-recipe-metadata",
            },
            {
                "name": "samtools",
                "canonical_name": "SAMtools",
                "version": "1.19.2",
                "pinned": True,
                "evidence": "environment-pin",
                "source": "bioconda",
                "biotools_id": "samtools",
                "confidence": "high",
                "matched_via": "curated-override",
            },
            {
                "name": "trim-galore",
                "version": None,
                "pinned": False,
                "evidence": "static-directive",
                "source": "conda",
                "confidence": "low",
                "matched_via": "unmatched",
                "alternatives": [{"name": "Trim Galore!"}],
            },
        ],
        "databases": [
            {
                "name": "Kraken2",
                "version": "20240112",
                "source": "content",
                "method": "path-pattern",
                "evidence": "params.kraken2_db path",
                "confidence": "medium",
            },
            {
                "name": "Bakta",
                "version": None,
                "source": "content",
                "method": "path-pattern",
                "evidence": "params.bakta_db path",
                "confidence": "low",
            },
        ],
        "citations": [
            {
                "key": "andrews2016",
                "doi": "10.7490/f1000research.1114334.1",
                "formatted": (
                    "@article{andrews2016,\n"
                    "  doi = {10.7490/f1000research.1114334.1}\n}"
                ),
                "role": "preferred",
                "provenance": {
                    "source": "bio.tools",
                    "identifier": "fastqc",
                    "url": "https://bio.tools/api/tool/fastqc?format=json",
                    "retrieved_on": "2026-12-04",
                },
                "confidence": "high",
            },
            {
                "key": "danecek2021",
                "doi": "10.1093/gigascience/giab008",
                "formatted": (
                    "@article{danecek2021,\n  doi = {10.1093/gigascience/giab008}\n}"
                ),
                "role": "preferred",
                "provenance": {
                    "source": "curated-override",
                    "identifier": "samtools",
                    "url": "package://methodsmith/data/overrides.yaml",
                    "retrieved_on": "2026-12-04",
                },
                "confidence": "high",
            },
        ],
        "unparsed_lines": ["unparsed raw line"],
        "generated_on": "2026-12-04",
    }


def test_generate_methods_uses_only_inventory_facts_and_placeholders() -> None:
    """Drafts methods deterministically using only supplied inventory facts."""
    inv = _sample_inventory()
    res = generate_methods_draft(
        inventory=inv,
        voice="passive",
        length="concise",
        include_availability_placeholder=True,
    )
    paragraph = res.data["paragraph"]
    assert "fastqc v0.12.1 [andrews2016]" in paragraph
    assert "samtools v1.19.2 [danecek2021]" in paragraph
    assert "trim-galore (version unpinned)" in paragraph
    assert "Kraken2 (version 20240112)" in paragraph
    assert "Bakta" not in paragraph
    assert "[PARAMETERS NOT SUPPLIED]" in paragraph
    assert "[DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]" in paragraph
    for ev_label in (
        "executed-report",
        "environment-pin",
        "static-directive",
        "inferred",
    ):
        assert ev_label not in paragraph
    assert res.data["citation_keys"] == ["andrews2016", "danecek2021"]
    assert res.data["placeholders"] == [
        "[PARAMETERS NOT SUPPLIED]",
        "[DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]",
    ]


def test_generate_methods_styles_and_adaptive_max_words() -> None:
    """Supports active/thesis styles and adapts density without dropping facts."""
    inv = _sample_inventory()
    inv["parameters"] = "--threads 8"

    thesis = generate_methods_draft(inventory=inv, voice="active", length="thesis")
    assert thesis.data["paragraph"].startswith("We processed the data using")
    assert "--threads 8" in thesis.data["paragraph"]
    assert thesis.data["placeholders"] == []
    assert "Software versions were recorded" in thesis.data["paragraph"]

    # Adaptive max_words steps down verbosity without altering versions or keys
    compressed = generate_methods_draft(
        inventory=inv,
        voice="active",
        length="thesis",
        max_words=10,
    )
    assert "fastqc v0.12.1 [andrews2016]" in compressed.data["paragraph"]
    assert "samtools v1.19.2 [danecek2021]" in compressed.data["paragraph"]
    assert "Kraken2 (20240112)" in compressed.data["paragraph"]
    assert any("exceeding max_words=10" in w for w in compressed.warnings)


def test_export_report_markdown_bibtex_and_json() -> None:
    """Exports Markdown, BibTeX, and JSON bundles with complete gaps report."""
    inv = _sample_inventory()

    md_res = export_inventory_report(inv, format="markdown")
    assert len(md_res.data["files"]) == 1
    md_file = md_res.data["files"][0]
    assert md_file["name"] == "methods_report.md"
    assert md_file["mime"] == "text/markdown"
    assert "## Gaps Report" in md_file["content"]
    assert "trim-galore" in md_file["content"]
    assert "Bakta" in md_file["content"]
    assert "unparsed raw line" in md_file["content"]
    assert "10.1093/gigascience/giab008" in md_file["content"]

    bib_res = export_inventory_report(inv, format="bibtex")
    bib_file = bib_res.data["files"][0]
    assert bib_file["name"] == "references.bib"
    assert "@article{andrews2016," in bib_file["content"]
    assert "@article{danecek2021," in bib_file["content"]
    assert "source=curated-override" in bib_file["content"]

    json_res = export_inventory_report(inv, format="json")
    json_file = json_res.data["files"][0]
    parsed_json = json.loads(json_file["content"])
    assert parsed_json["gaps"]["tools_without_citation"] == ["trim-galore"]
    assert parsed_json["gaps"]["databases_without_version"] == ["Bakta"]
    assert parsed_json["gaps"]["unpinned_versions"] == ["trim-galore"]
    assert parsed_json["gaps"]["versions_without_executed_evidence"] == [
        "samtools",
        "trim-galore",
    ]
    assert parsed_json["tools"][0]["evidence"] == "executed-report"
    assert parsed_json["tools"][1]["evidence"] == "environment-pin"
    assert parsed_json["tools"][2]["evidence"] == "static-directive"
    assert parsed_json["gaps"]["unparsed_lines"] == ["unparsed raw line"]
    assert len(parsed_json["gaps"]["ambiguous_matches"]) == 1
    assert "methods_draft" in parsed_json

    all_res = export_inventory_report(inv, format="all")
    assert [f["name"] for f in all_res.data["files"]] == [
        "methods_report.md",
        "references.bib",
        "inventory_report.json",
    ]


def test_check_methods_text_detects_all_discrepancies() -> None:
    """Detects missing tools, version mismatches, uncited tools, and extra mentions."""
    inv = _sample_inventory()
    # Exact generated draft passes with only unpinned/uncited trim-galore flagged
    draft = generate_methods_draft(inv)
    clean_check = check_methods_against_inventory(draft.data["paragraph"], inv)
    assert clean_check.data["missing_tools"] == []
    assert clean_check.data["version_mismatches"] == []
    assert clean_check.data["uncited_tools"] == ["trim-galore"]
    assert clean_check.data["unrecognised_mentions"] == []

    # Deliberately flawed methods paragraph
    flawed = (
        "Reads were assessed with fastqc v0.11.9 [andrews2016] and "
        "aligned using samtools and bowtie2 v2.5.1."
    )
    flawed_check = check_methods_against_inventory(flawed, inv)
    assert flawed_check.data["missing_tools"] == ["trim-galore"]
    mismatches = {m["tool"]: m for m in flawed_check.data["version_mismatches"]}
    assert mismatches["fastqc"]["expected_version"] == "0.12.1"
    assert mismatches["fastqc"]["found_version"] == "0.11.9"
    assert mismatches["fastqc"]["reason"] == "version-mismatch"
    assert mismatches["samtools"]["reason"] == "version-omitted"
    assert set(flawed_check.data["uncited_tools"]) == {"samtools", "trim-galore"}
    assert flawed_check.data["unrecognised_mentions"] == [
        {"name": "bowtie2", "version": "2.5.1"}
    ]


def test_methods_validation_errors_and_offline_safety(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rejects invalid inputs cleanly and never calls the network."""

    def _deny_socket(*args: object, **kwargs: object) -> None:
        raise AssertionError("No network calls allowed in methods module")

    monkeypatch.setattr(socket, "socket", _deny_socket)

    with pytest.raises(MethodsmithError) as bad_voice:
        generate_methods_draft(_sample_inventory(), voice="casual")
    assert bad_voice.value.code == ErrorCode.INVALID_INPUT

    with pytest.raises(MethodsmithError) as bad_len:
        generate_methods_draft(_sample_inventory(), length="abstract")
    assert bad_len.value.code == ErrorCode.INVALID_INPUT

    with pytest.raises(MethodsmithError) as bad_words:
        generate_methods_draft(_sample_inventory(), max_words=0)
    assert bad_words.value.code == ErrorCode.INVALID_INPUT

    with pytest.raises(MethodsmithError) as bad_fmt:
        export_inventory_report(_sample_inventory(), format="docx")
    assert bad_fmt.value.code == ErrorCode.INVALID_INPUT


def test_gap_report_flags_unconfirmed_executed_evidence() -> None:
    """Only pinned executed-report tools are omitted from the new gap list."""
    inv = {
        "tools": [
            {
                "name": "fastqc",
                "version": "0.12.1",
                "pinned": True,
                "evidence": "executed-report",
                "source": "nextflow",
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "pinned": True,
                "evidence": "environment-pin",
                "source": "bioconda",
            },
            {
                "name": "bwa",
                "version": "0.7.17",
                "pinned": True,
                "evidence": "static-directive",
                "source": "nextflow",
            },
            {
                "name": "fastp",
                "version": "0.23.4",
                "pinned": True,
                "evidence": "inferred",
                "source": "container",
            },
            {
                "name": "multiqc",
                "version": None,
                "pinned": False,
                "evidence": "executed-report",
                "source": "nextflow",
            },
        ],
        "databases": [],
        "citations": [],
    }
    exported = export_inventory_report(inv, format="all")
    md = exported.data["files"][0]["content"]
    parsed = json.loads(exported.data["files"][2]["content"])

    assert parsed["gaps"]["versions_without_executed_evidence"] == [
        "samtools",
        "bwa",
        "fastp",
        "multiqc",
    ]
    assert "Versions without executed evidence:" in md
    assert "executed-report" in md
    assert "inferred" in md

    with pytest.raises(MethodsmithError) as empty_text:
        check_methods_against_inventory("   ", _sample_inventory())
    assert empty_text.value.code == ErrorCode.INVALID_INPUT
