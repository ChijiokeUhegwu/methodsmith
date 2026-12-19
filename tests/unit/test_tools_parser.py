"""Unit tests for the plain tool list parser (free text and CSV)."""

from __future__ import annotations

import pytest

from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.parsers import parse_environment_input


def test_parse_plain_tool_list_various_notations() -> None:
    """Parses free-text tool entries with versions, ranges, and unpinned names."""
    content = """
# Analysis tools
- fastqc 0.12.1
* samtools (v1.19.2)
bwa==0.7.17
multiqc>=1.19
cutadapt=latest
trimmomatic
"""
    res = parse_environment_input(content=content)
    assert res.data["detected_format"] == "tools"
    tools = {t["name"]: t for t in res.data["tools"]}

    assert tools["fastqc"]["version"] == "0.12.1"
    assert tools["fastqc"]["pinned"] is True
    assert tools["fastqc"]["source"] == "plain"
    assert tools["fastqc"]["evidence"] == "environment-pin"
    assert tools["samtools"]["version"] == "1.19.2"
    assert tools["samtools"]["pinned"] is True
    assert tools["bwa"]["version"] == "0.7.17"
    assert tools["bwa"]["pinned"] is True
    assert tools["multiqc"]["version"] == ">=1.19"
    assert tools["multiqc"]["pinned"] is False
    assert tools["cutadapt"]["version"] == "latest"
    assert tools["cutadapt"]["pinned"] is False
    assert tools["trimmomatic"]["version"] is None
    assert tools["trimmomatic"]["pinned"] is False
    assert "unparsed_lines" not in res.data


def test_parse_csv_and_unparsed_lines_not_dropped() -> None:
    """CSV tool lists and unrecognised lines surface in unparsed_lines and warnings."""
    content = """
tool,version
fastqc,0.12.1
samtools,
this line is prose that cannot be parsed as a tool
"""
    res = parse_environment_input(content=content, format="tools")
    assert res.data["detected_format"] == "tools"
    tools = {t["name"]: t for t in res.data["tools"]}
    assert tools["fastqc"]["pinned"] is True
    assert tools["samtools"]["pinned"] is False
    assert res.data["unparsed_lines"] == [
        "this line is prose that cannot be parsed as a tool"
    ]
    assert any("Could not understand line" in w for w in res.warnings)


def test_prose_without_format_hint_raises_unsupported_format() -> None:
    """Arbitrary prose without a format hint is rejected as UNSUPPORTED_FORMAT."""
    with pytest.raises(MethodsmithError) as exc_info:
        parse_environment_input(content="random unsupported text")
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_FORMAT
