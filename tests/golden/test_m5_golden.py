"""Golden tests for methods drafting, report export, and methods text checking."""

from __future__ import annotations

from typing import Any

from methodsmith.methods import (
    check_methods_against_inventory,
    export_inventory_report,
    generate_methods_draft,
)


def _golden_inventory() -> dict[str, Any]:
    return {
        "tools": [
            {
                "name": "fastqc",
                "version": "0.12.1",
                "pinned": True,
                "source": "bioconda",
                "biotools_id": "fastqc",
                "confidence": "high",
                "matched_via": "conda-recipe-metadata",
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "pinned": True,
                "source": "bioconda",
                "biotools_id": "samtools",
                "confidence": "high",
                "matched_via": "curated-override",
            },
        ],
        "databases": [
            {
                "name": "SILVA",
                "version": "138.1",
                "source": "content",
                "method": "explicit-field",
                "evidence": "params.silva_version field",
                "confidence": "high",
            }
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
        "generated_on": "2026-12-04",
    }


def test_golden_generate_methods_and_roundtrip_check() -> None:
    """Generated methods text is deterministic and passes check_methods_text cleanly."""
    inv = _golden_inventory()
    draft = generate_methods_draft(
        inventory=inv,
        voice="passive",
        length="concise",
        include_availability_placeholder=True,
    )
    assert draft.data == {
        "paragraph": (
            "Data processing was performed using fastqc v0.12.1 [andrews2016] "
            "and samtools v1.19.2 [danecek2021] against SILVA (version 138.1) "
            "([PARAMETERS NOT SUPPLIED]). "
            "[DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]"
        ),
        "citation_keys": ["andrews2016", "danecek2021"],
        "placeholders": [
            "[PARAMETERS NOT SUPPLIED]",
            "[DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]",
        ],
    }

    check = check_methods_against_inventory(draft.data["paragraph"], inv)
    assert check.data == {
        "missing_tools": [],
        "version_mismatches": [],
        "uncited_tools": [],
        "unrecognised_mentions": [],
    }


def test_golden_export_markdown_determinism() -> None:
    """Repeated export_report calls produce byte-identical Markdown output."""
    inv = _golden_inventory()
    first = export_inventory_report(inv, format="markdown")
    second = export_inventory_report(inv, format="markdown")
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
