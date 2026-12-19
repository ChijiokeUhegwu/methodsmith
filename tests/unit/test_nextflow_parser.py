"""Unit tests for the static Nextflow parser (configs, inspect, versions)."""

from __future__ import annotations

from pathlib import Path

import pytest

from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.parsers import parse_environment_input

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_real_nfcore_fastqc_main_nf() -> None:
    """Real nf-core/rnaseq fastqc/main.nf extracts Wave container version statically."""
    fixture = FIXTURES_DIR / "nfcore_rnaseq_fastqc_main.nf"
    res = parse_environment_input(path=str(fixture))
    assert res.data["detected_format"] == "nextflow"
    tools = {t["name"]: t for t in res.data["tools"]}
    assert "fastqc" in tools
    assert tools["fastqc"]["version"] == "0.13.0"
    assert tools["fastqc"]["build_string"] == "b342db7b694c9af4"
    assert tools["fastqc"]["pinned"] is True
    assert tools["fastqc"]["source"] == "nextflow"
    assert tools["fastqc"]["evidence"] == "static-directive"
    assert any("external file" in w and "environment.yml" in w for w in res.warnings)


def test_parse_real_nfcore_viralrecon_fastp_main_nf() -> None:
    """Real nf-core/viralrecon fastp/main.nf extracts Wave container version."""
    fixture = FIXTURES_DIR / "nfcore_viralrecon_fastp_main.nf"
    res = parse_environment_input(path=str(fixture))
    assert res.data["detected_format"] == "nextflow"
    tools = {t["name"]: t for t in res.data["tools"]}
    assert "fastp" in tools
    assert tools["fastp"]["version"] == "1.0.1"
    assert tools["fastp"]["build_string"] == "c8b87fe62dcc103c"
    assert tools["fastp"]["pinned"] is True


def test_parse_real_nfcore_top_level_configs_without_inline_pins() -> None:
    """Top-level nf-core configs parse statically without executing Groovy."""
    for name in ("nfcore_rnaseq_nextflow.config", "nfcore_viralrecon_nextflow.config"):
        res = parse_environment_input(path=str(FIXTURES_DIR / name))
        assert res.data["detected_format"] == "nextflow"
        assert res.data["tools"] == []
        assert any("No inline conda or container" in w for w in res.warnings)


def test_parse_multiqc_json_software_versions() -> None:
    """MultiQC JSON report_saved_raw_data.multiqc_software_versions parses cleanly."""
    payload = """
{
  "report_saved_raw_data": {
    "multiqc_software_versions": {
      "FASTQC": {"fastqc": "0.12.1"},
      "SAMTOOLS": {"samtools": "1.19.2"}
    }
  }
}
"""
    res = parse_environment_input(content=payload)
    assert res.data["detected_format"] == "nextflow"
    tools = {t["name"]: t for t in res.data["tools"]}
    assert tools["fastqc"]["version"] == "0.12.1"
    assert tools["samtools"]["version"] == "1.19.2"
    assert tools["fastqc"]["evidence"] == "executed-report"
    assert tools["samtools"]["evidence"] == "executed-report"
    assert any("MultiQC software versions" in w for w in res.warnings)


def test_invalid_nextflow_json_raises_parse_error() -> None:
    """Malformed JSON with format='nextflow' raises PARSE_ERROR."""
    with pytest.raises(MethodsmithError) as exc_info:
        parse_environment_input(content="{bad json", format="nextflow")
    assert exc_info.value.code == ErrorCode.PARSE_ERROR

    with pytest.raises(MethodsmithError) as bad_shape:
        parse_environment_input(content='{"unrelated": 1}', format="nextflow")
    assert bad_shape.value.code == ErrorCode.PARSE_ERROR


def test_nextflow_ternary_skips_singularity_condition_literal() -> None:
    """Regression test: workflow.containerEngine == 'singularity' is not a tool."""
    nf = (
        "process ATAQV_ATAQV {\n"
        "    container \"${ workflow.containerEngine == 'singularity' "
        "&& !task.ext.singularity_pull_docker_container ?\n"
        "        'https://depot.galaxyproject.org/singularity/"
        "ataqv:1.3.1--py310ha155cf9_1' :\n"
        "        'biocontainers/ataqv:1.3.1--py310ha155cf9_1' }\"\n"
        "}\n"
    )
    res = parse_environment_input(content=nf)
    names = [t["name"] for t in res.data["tools"]]
    assert names == ["ataqv"]
    assert res.data["tools"][0]["version"] == "1.3.1"
    assert res.data["tools"][0]["pinned"] is True
