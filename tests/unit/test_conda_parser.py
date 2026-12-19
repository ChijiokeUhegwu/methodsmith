"""Unit tests for the conda parser and input validation."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

from methodsmith.models import ErrorCode, MethodsmithError, ParsedTool, VersionEvidence
from methodsmith.parsers import (
    MAX_INPUT_BYTES,
    parse_environment_input,
    resolve_input_text,
)
from methodsmith.parsers._common import merge_parsed_tools


def test_parse_environment_yml_conda_and_pip() -> None:
    """Parses conda dependencies, channel prefixes, and pip subsection."""
    content = """
name: test-env
channels:
  - conda-forge
  - bioconda
dependencies:
  - python=3.11.6
  - bioconda::samtools=1.19.2=h50ea8bc_1
  - conda-forge::zlib==1.2.13
  - multiqc>=1.19
  - bwa
  - fastqc=latest
  - trimmomatic=0.39.*
  - pip:
      - cutadapt==4.6
      - pysam>=0.22
      - tool-from-url @ https://example.org/tool.whl
      - -r extra-requirements.txt
"""
    res = parse_environment_input(content=content)
    assert res.data["detected_format"] == "conda"
    tools = {tool["name"]: tool for tool in res.data["tools"]}

    assert tools["python"] == {
        "name": "python",
        "version": "3.11.6",
        "source": "conda",
        "pinned": True,
        "evidence": "environment-pin",
        "build_string": None,
        "channel": None,
    }
    assert tools["samtools"] == {
        "name": "samtools",
        "version": "1.19.2",
        "source": "bioconda",
        "pinned": True,
        "evidence": "environment-pin",
        "build_string": "h50ea8bc_1",
        "channel": "bioconda",
    }
    assert tools["zlib"] == {
        "name": "zlib",
        "version": "1.2.13",
        "source": "conda-forge",
        "pinned": True,
        "evidence": "environment-pin",
        "build_string": None,
        "channel": "conda-forge",
    }
    assert tools["multiqc"]["pinned"] is False
    assert tools["multiqc"]["version"] == ">=1.19"
    assert tools["bwa"]["pinned"] is False
    assert tools["bwa"]["version"] is None
    assert tools["fastqc"]["pinned"] is False
    assert tools["fastqc"]["version"] == "latest"
    assert tools["trimmomatic"]["pinned"] is False
    assert tools["cutadapt"] == {
        "name": "cutadapt",
        "version": "4.6",
        "source": "pip",
        "pinned": True,
        "evidence": "environment-pin",
        "build_string": None,
        "channel": None,
    }
    assert tools["pysam"]["source"] == "pip"
    assert tools["pysam"]["pinned"] is False
    assert tools["tool-from-url"]["source"] == "pip"
    assert tools["tool-from-url"]["pinned"] is False
    assert "6 are unpinned" in res.summary
    assert any("bwa has no version specified." in w for w in res.warnings)
    assert any("fastqc uses unpinned version 'latest'." in w for w in res.warnings)
    assert any("Skipped pip option line" in w for w in res.warnings)


def test_parse_conda_list_export_and_explicit() -> None:
    """Parses conda list --export and @EXPLICIT outputs accurately."""
    export_text = """
# This file may be used to create an environment using:
# $ conda create --name <env> --file <this file>
# platform: linux-64
samtools=1.19.2=h50ea8bc_1
multiqc=1.21=pypi_0
"""
    res = parse_environment_input(content=export_text)
    tools = {t["name"]: t for t in res.data["tools"]}
    assert tools["samtools"]["source"] == "conda"
    assert tools["samtools"]["build_string"] == "h50ea8bc_1"
    assert tools["samtools"]["pinned"] is True
    assert tools["multiqc"]["source"] == "pip"
    assert tools["multiqc"]["build_string"] == "pypi_0"
    assert tools["multiqc"]["pinned"] is True

    explicit_text = """
# This file may be used to create an environment using:
# $ conda create --name <env> --file <this file>
# platform: linux-64
@EXPLICIT
https://conda.anaconda.org/bioconda/linux-64/fastqc-0.12.1-hdfd78af_0.tar.bz2#abc123
https://conda.anaconda.org/conda-forge/linux-64/python-3.11.6-hab00c5b_0_cpython.conda
"""
    explicit_res = parse_environment_input(content=explicit_text)
    exp_tools = {t["name"]: t for t in explicit_res.data["tools"]}
    assert exp_tools["fastqc"]["source"] == "bioconda"
    assert exp_tools["fastqc"]["version"] == "0.12.1"
    assert exp_tools["fastqc"]["build_string"] == "hdfd78af_0"
    assert exp_tools["python"]["source"] == "conda-forge"
    assert exp_tools["python"]["version"] == "3.11.6"


def test_duplicate_merging_and_version_conflict() -> None:
    """Identical duplicates merge cleanly; differing versions warn of conflict."""
    content = """
dependencies:
  - samtools=1.19.2
  - bioconda::samtools=1.19.2=h50ea8bc_1
  - bwa=0.7.16
  - bwa=0.7.17
  - fastp
  - fastp=0.23.4
"""
    res = parse_environment_input(content=content)
    tools = {t["name"]: t for t in res.data["tools"]}
    assert len(res.data["tools"]) == 3
    assert tools["samtools"]["source"] == "bioconda"
    assert tools["samtools"]["build_string"] == "h50ea8bc_1"
    assert tools["bwa"]["version"] == "0.7.16"
    assert tools["fastp"]["version"] == "0.23.4"
    assert tools["fastp"]["pinned"] is True
    assert any("conflicting versions" in w and "bwa" in w for w in res.warnings)
    assert any("unpinned and pinned" in w and "fastp" in w for w in res.warnings)


def test_format_detection_and_hint_errors() -> None:
    """Unknown formats raise UNSUPPORTED_FORMAT with a supported-formats hint."""
    with pytest.raises(MethodsmithError) as exc_info:
        parse_environment_input(content='rule all:\n    input: "out.txt"\n')
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_FORMAT
    assert "Supported formats" in exc_info.value.hint

    with pytest.raises(MethodsmithError) as hint_exc:
        parse_environment_input(content="fastqc=0.12.1", format="wdl")
    assert hint_exc.value.code == ErrorCode.UNSUPPORTED_FORMAT

    with pytest.raises(MethodsmithError) as unknown_exc:
        parse_environment_input(content="fastqc=0.12.1", format="snakemake")
    assert unknown_exc.value.code == ErrorCode.UNSUPPORTED_FORMAT


def test_malformed_yaml_raises_parse_error() -> None:
    """Broken YAML or non-list dependencies returns PARSE_ERROR."""
    with pytest.raises(MethodsmithError) as exc_info:
        parse_environment_input(content="dependencies: [unclosed", format="conda")
    assert exc_info.value.code == ErrorCode.PARSE_ERROR

    with pytest.raises(MethodsmithError) as bad_deps:
        parse_environment_input(
            content="dependencies:\n  fastqc: 0.12.1\n", format="conda"
        )
    assert bad_deps.value.code == ErrorCode.PARSE_ERROR


def test_input_validation_errors(tmp_path: Path) -> None:
    """Enforces content-or-path exclusivity, emptiness, size limit, and file checks."""
    with pytest.raises(MethodsmithError) as neither:
        parse_environment_input()
    assert neither.value.code == ErrorCode.INVALID_INPUT

    file_path = tmp_path / "env.yml"
    file_path.write_text("dependencies:\n  - samtools=1.19\n", encoding="utf-8")

    with pytest.raises(MethodsmithError) as both:
        parse_environment_input(
            content="dependencies:\n  - bwa=0.7.17\n", path=str(file_path)
        )
    assert both.value.code == ErrorCode.INVALID_INPUT

    with pytest.raises(MethodsmithError) as empty:
        parse_environment_input(content="   \n  ")
    assert empty.value.code == ErrorCode.INVALID_INPUT

    oversized = "a" * (MAX_INPUT_BYTES + 1)
    with pytest.raises(MethodsmithError) as too_large:
        parse_environment_input(content=oversized)
    assert too_large.value.code == ErrorCode.INPUT_TOO_LARGE


def test_path_restrictions(tmp_path: Path) -> None:
    """Rejects directories, missing files, oversized files, and special files."""
    with pytest.raises(MethodsmithError) as dir_exc:
        parse_environment_input(path=str(tmp_path))
    assert dir_exc.value.code == ErrorCode.PATH_NOT_ALLOWED

    missing = tmp_path / "does_not_exist.yml"
    with pytest.raises(MethodsmithError) as missing_exc:
        parse_environment_input(path=str(missing))
    assert missing_exc.value.code == ErrorCode.PATH_NOT_ALLOWED

    with pytest.raises(MethodsmithError) as null_exc:
        parse_environment_input(path="bad\x00path.yml")
    assert null_exc.value.code == ErrorCode.PATH_NOT_ALLOWED

    big_file = tmp_path / "big.yml"
    big_file.write_text("dependencies:\n  - samtools=1.19\n", encoding="utf-8")
    with pytest.raises(MethodsmithError) as big_exc:
        resolve_input_text(path=str(big_file), max_bytes=10)
    assert big_exc.value.code == ErrorCode.INPUT_TOO_LARGE

    binary_file = tmp_path / "binary.yml"
    binary_file.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(MethodsmithError) as bin_exc:
        parse_environment_input(path=str(binary_file))
    assert bin_exc.value.code == ErrorCode.PARSE_ERROR

    fake_fifo_stat = os.stat_result((stat.S_IFIFO | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    with (
        patch("methodsmith.parsers.os.stat", return_value=fake_fifo_stat),
        pytest.raises(MethodsmithError) as fifo_exc,
    ):
        resolve_input_text(path=str(big_file))
    assert fifo_exc.value.code == ErrorCode.PATH_NOT_ALLOWED


def test_merge_evidence_precedence_and_version_conflict() -> None:
    """Merging keeps strongest evidence and warns on conflicting versions."""
    merged_same, warn_same = merge_parsed_tools(
        [
            ParsedTool(
                name="fastqc",
                version="0.12.1",
                source="container",
                pinned=True,
                evidence=VersionEvidence.INFERRED,
            ),
            ParsedTool(
                name="fastqc",
                version="0.12.1",
                source="nextflow",
                pinned=True,
                evidence=VersionEvidence.STATIC_DIRECTIVE,
            ),
            ParsedTool(
                name="fastqc",
                version="0.12.1",
                source="bioconda",
                pinned=True,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            ParsedTool(
                name="fastqc",
                version="0.12.1",
                source="nextflow",
                pinned=True,
                evidence=VersionEvidence.EXECUTED_REPORT,
            ),
        ]
    )
    assert warn_same == []
    assert merged_same[0].evidence == VersionEvidence.EXECUTED_REPORT

    # Conflicting versions warn and prefer stronger evidence
    merged_diff, warn_diff = merge_parsed_tools(
        [
            ParsedTool(
                name="samtools",
                version="1.19.0",
                source="nextflow",
                pinned=True,
                evidence=VersionEvidence.STATIC_DIRECTIVE,
            ),
            ParsedTool(
                name="samtools",
                version="1.19.2",
                source="nextflow",
                pinned=True,
                evidence=VersionEvidence.EXECUTED_REPORT,
            ),
            ParsedTool(
                name="bwa",
                version="0.7.17",
                source="bioconda",
                pinned=True,
                evidence=VersionEvidence.ENVIRONMENT_PIN,
            ),
            ParsedTool(
                name="bwa",
                version="0.7.16",
                source="container",
                pinned=True,
                evidence=VersionEvidence.INFERRED,
            ),
        ]
    )
    by_name = {t.name: t for t in merged_diff}
    assert by_name["samtools"].version == "1.19.2"
    assert by_name["samtools"].evidence == VersionEvidence.EXECUTED_REPORT
    assert by_name["bwa"].version == "0.7.17"
    assert by_name["bwa"].evidence == VersionEvidence.ENVIRONMENT_PIN
    assert any("samtools" in w and "conflicting versions" in w for w in warn_diff)
    assert any("bwa" in w and "conflicting versions" in w for w in warn_diff)
