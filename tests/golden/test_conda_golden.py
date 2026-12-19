"""Golden tests comparing conda parser output against known real fixtures."""

from __future__ import annotations

from pathlib import Path

from methodsmith.parsers import parse_environment_input

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_golden_conda_environment_yml() -> None:
    """Known environment.yml fixture yields exact expected normalised tools."""
    fixture = FIXTURES_DIR / "conda_environment.yml"
    result = parse_environment_input(path=str(fixture))

    assert result.summary == "Parsed 9 tools from a conda environment. 3 are unpinned."
    assert result.data == {
        "detected_format": "conda",
        "tools": [
            {
                "name": "python",
                "version": "3.11.6",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "fastqc",
                "version": "0.12.1",
                "source": "bioconda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": "bioconda",
            },
            {
                "name": "star",
                "version": "2.7.11b",
                "source": "bioconda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": "bioconda",
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "subread",
                "version": "2.0.6",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "multiqc",
                "version": ">=1.19",
                "source": "conda",
                "pinned": False,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "trim-galore",
                "version": None,
                "source": "conda",
                "pinned": False,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "cutadapt",
                "version": "4.6",
                "source": "pip",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "rseqc",
                "version": ">=5.0",
                "source": "pip",
                "pinned": False,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
        ],
    }
    assert result.warnings == [
        "multiqc has an unpinned version constraint (>=1.19).",
        "trim-galore has no version specified.",
        "rseqc has an unpinned version constraint (>=5.0).",
    ]


def test_golden_conda_env_export() -> None:
    """Known conda env export fixture yields build strings and pip section."""
    fixture = FIXTURES_DIR / "conda_env_export.yml"
    result = parse_environment_input(path=str(fixture))

    assert result.summary == "Parsed 7 tools from a conda environment."
    assert result.data == {
        "detected_format": "conda",
        "tools": [
            {
                "name": "_libgcc_mutex",
                "version": "0.1",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "conda_forge",
                "channel": None,
            },
            {
                "name": "bwa",
                "version": "0.7.17",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "he4a0461_11",
                "channel": None,
            },
            {
                "name": "fastp",
                "version": "0.23.4",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "hadf994f_3",
                "channel": None,
            },
            {
                "name": "python",
                "version": "3.11.8",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "hab00c5b_0_cpython",
                "channel": None,
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "h50ea8bc_1",
                "channel": None,
            },
            {
                "name": "pip",
                "version": "24.0",
                "source": "conda",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": "pyhd8ed1ab_0",
                "channel": None,
            },
            {
                "name": "multiqc",
                "version": "1.21",
                "source": "pip",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
        ],
    }
    assert result.warnings == []


def test_golden_conda_list_export_and_determinism() -> None:
    """Known conda list --export fixture parses identically via path and content."""
    fixture = FIXTURES_DIR / "conda_list_export.txt"
    text = fixture.read_text(encoding="utf-8")

    from_path = parse_environment_input(path=str(fixture))
    from_content = parse_environment_input(content=text)

    assert from_path.model_dump(mode="json") == from_content.model_dump(mode="json")
    assert from_path.summary == "Parsed 5 tools from a conda environment."
    assert from_path.data["detected_format"] == "conda"
    assert [t["name"] for t in from_path.data["tools"]] == [
        "bcftools",
        "bwa",
        "minimap2",
        "python",
        "multiqc",
    ]
    assert from_path.data["tools"][-1]["source"] == "pip"
    assert from_path.data["tools"][-1]["build_string"] == "pypi_0"
