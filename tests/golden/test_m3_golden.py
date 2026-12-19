"""Golden tests for Nextflow, container list, and plain tool list parsers."""

from __future__ import annotations

from pathlib import Path

from methodsmith.parsers import parse_environment_input

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_golden_nfcore_versions_yml() -> None:
    """Known nf-core versions.yml yields exact normalised tools."""
    res = parse_environment_input(path=str(FIXTURES_DIR / "nf_versions.yml"))
    assert res.summary == "Parsed 5 tools from a Nextflow environment."
    assert res.data == {
        "detected_format": "nextflow",
        "tools": [
            {
                "name": "fastqc",
                "version": "0.12.1",
                "source": "nextflow",
                "pinned": True,
                "evidence": "executed-report",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "cutadapt",
                "version": "4.6",
                "source": "nextflow",
                "pinned": True,
                "evidence": "executed-report",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "trimgalore",
                "version": "0.6.10",
                "source": "nextflow",
                "pinned": True,
                "evidence": "executed-report",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "star",
                "version": "2.7.11b",
                "source": "nextflow",
                "pinned": True,
                "evidence": "executed-report",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "source": "nextflow",
                "pinned": True,
                "evidence": "executed-report",
                "build_string": None,
                "channel": None,
            },
        ],
    }
    assert res.warnings == ["Parsed explicit nf-core versions.yml."]


def test_golden_multiqc_software_versions_and_inspect() -> None:
    """MultiQC software_versions_mqc.yaml and nextflow inspect JSON parse cleanly."""
    mqc_res = parse_environment_input(
        path=str(FIXTURES_DIR / "nf_software_versions_mqc.yaml")
    )
    assert mqc_res.data["detected_format"] == "nextflow"
    assert [(t["name"], t["version"], t["pinned"]) for t in mqc_res.data["tools"]] == [
        ("fastqc", "0.12.1", True),
        ("multiqc", "1.21", True),
        ("samtools", "1.19.2", True),
    ]
    assert all(t["evidence"] == "executed-report" for t in mqc_res.data["tools"])

    inspect_res = parse_environment_input(path=str(FIXTURES_DIR / "nf_inspect.json"))
    assert inspect_res.data["detected_format"] == "nextflow"
    assert [
        (t["name"], t["version"], t["pinned"]) for t in inspect_res.data["tools"]
    ] == [
        ("fastqc", "0.12.1", True),
        ("samtools", "1.19.2", True),
        ("ubuntu", "latest", False),
    ]
    assert all(t["evidence"] == "executed-report" for t in inspect_res.data["tools"])


def test_golden_nextflow_config() -> None:
    """Known nextflow_pipeline.config yields expected tools and unpinned warning."""
    res = parse_environment_input(path=str(FIXTURES_DIR / "nextflow_pipeline.config"))
    assert res.summary == "Parsed 4 tools from a Nextflow environment. 1 is unpinned."
    assert [(t["name"], t["version"], t["pinned"]) for t in res.data["tools"]] == [
        ("fastqc", "0.12.1", True),
        ("bwa", "0.7.17", True),
        ("samtools", "1.19.2", True),
        ("fastp", None, False),
    ]
    assert all(t["evidence"] == "static-directive" for t in res.data["tools"])
    assert any("fastp has no version specified." in w for w in res.warnings)


def test_golden_containers_list() -> None:
    """Known containers_list.txt deduplicates fastqc and flags unpinned containers."""
    res = parse_environment_input(path=str(FIXTURES_DIR / "containers_list.txt"))
    assert res.summary == "Parsed 6 tools from a container list. 2 are unpinned."
    assert res.data == {
        "detected_format": "containers",
        "tools": [
            {
                "name": "fastqc",
                "version": "0.12.1",
                "source": "container",
                "pinned": True,
                "evidence": "inferred",
                "build_string": "hdfd78af_0",
                "channel": None,
            },
            {
                "name": "samtools",
                "version": "1.19.2",
                "source": "container",
                "pinned": True,
                "evidence": "inferred",
                "build_string": "h50ea8bc_1",
                "channel": None,
            },
            {
                "name": "fastp",
                "version": "1.0.1",
                "source": "container",
                "pinned": True,
                "evidence": "inferred",
                "build_string": "c8b87fe62dcc103c",
                "channel": None,
            },
            {
                "name": "multiqc",
                "version": "v1.21",
                "source": "container",
                "pinned": True,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "ubuntu",
                "version": "latest",
                "source": "container",
                "pinned": False,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
            {
                "name": "bwa",
                "version": None,
                "source": "container",
                "pinned": False,
                "evidence": "environment-pin",
                "build_string": None,
                "channel": None,
            },
        ],
    }


def test_golden_plain_tools_csv_and_text() -> None:
    """Known plain_tools.csv and plain_tools.txt parse and surface unparsed lines."""
    csv_res = parse_environment_input(
        path=str(FIXTURES_DIR / "plain_tools.csv"), format="tools"
    )
    assert [(t["name"], t["version"], t["pinned"]) for t in csv_res.data["tools"]] == [
        ("fastqc", "0.12.1", True),
        ("samtools", "1.19.2", True),
        ("bwa", None, False),
        ("multiqc", "latest", False),
    ]
    assert csv_res.data["unparsed_lines"] == [
        "This is not a valid CSV line with extra prose"
    ]
    assert all(t["evidence"] == "environment-pin" for t in csv_res.data["tools"])

    txt_res = parse_environment_input(
        path=str(FIXTURES_DIR / "plain_tools.txt"), format="tools"
    )
    assert [(t["name"], t["version"], t["pinned"]) for t in txt_res.data["tools"]] == [
        ("fastqc", "0.12.1", True),
        ("samtools", "1.19.2", True),
        ("bwa", ">=0.7.17", False),
        ("trimmomatic", None, False),
    ]
    assert all(t["evidence"] == "environment-pin" for t in txt_res.data["tools"])
    assert txt_res.data["unparsed_lines"] == [
        "Please remember to run QC before alignment!"
    ]
