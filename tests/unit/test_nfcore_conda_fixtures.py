"""Tests for real external nf-core/rnaseq and nf-core/viralrecon conda fixtures."""

from __future__ import annotations

from pathlib import Path

from methodsmith.parsers import parse_environment_input

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_real_nfcore_rnaseq_fastqc_conda_env() -> None:
    """Real nf-core/rnaseq fastqc environment.yml parses to expected tool."""
    fixture = FIXTURES_DIR / "nfcore_rnaseq_modules_fastqc_env.yml"
    result = parse_environment_input(path=str(fixture))
    assert result.data["detected_format"] == "conda"
    assert len(result.data["tools"]) == 1
    tool = result.data["tools"][0]
    assert tool["name"] == "fastqc"
    assert tool["source"] == "bioconda"
    assert tool["channel"] == "bioconda"
    assert tool["pinned"] is True
    assert tool["version"] is not None


def test_parse_real_nfcore_viralrecon_fastp_conda_env() -> None:
    """Real nf-core/viralrecon fastp environment.yml parses to expected tool."""
    fixture = FIXTURES_DIR / "nfcore_viralrecon_modules_fastp_env.yml"
    result = parse_environment_input(path=str(fixture))
    assert result.data["detected_format"] == "conda"
    assert len(result.data["tools"]) == 1
    tool = result.data["tools"][0]
    assert tool["name"] == "fastp"
    assert tool["source"] == "bioconda"
    assert tool["channel"] == "bioconda"
    assert tool["pinned"] is True
    assert tool["version"] is not None
