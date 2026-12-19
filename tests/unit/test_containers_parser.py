"""Unit tests for the container image list parser."""

from __future__ import annotations

from methodsmith.parsers import parse_environment_input


def test_parse_docker_apptainer_biocontainers_and_digests() -> None:
    """Extracts image names, BioContainers tags, and flags latest/missing tags."""
    content = """
# Pipeline containers
quay.io/biocontainers/samtools:1.19.2--h50ea8bc_1
docker://localhost:5000/org/bwa:0.7.17
ghcr.io/org/fastp:latest
quay.io/biocontainers/fastqc
library://user/collection/bcftools@sha256:abcdef0123456789
quay.io/biocontainers/mulled-v2-abc123:1.0--0
"""
    res = parse_environment_input(content=content)
    assert res.data["detected_format"] == "containers"
    tools = {t["name"]: t for t in res.data["tools"]}

    assert tools["samtools"]["version"] == "1.19.2"
    assert tools["samtools"]["build_string"] == "h50ea8bc_1"
    assert tools["samtools"]["pinned"] is True
    assert tools["samtools"]["source"] == "container"
    assert tools["samtools"]["evidence"] == "inferred"

    assert tools["bwa"]["version"] == "0.7.17"
    assert tools["bwa"]["pinned"] is True
    assert tools["bwa"]["evidence"] == "environment-pin"

    assert tools["fastp"]["version"] == "latest"
    assert tools["fastp"]["pinned"] is False

    assert tools["fastqc"]["version"] is None
    assert tools["fastqc"]["pinned"] is False

    assert tools["bcftools"]["version"] is None
    assert tools["bcftools"]["pinned"] is False
    assert any("pinned only by digest" in w for w in res.warnings)

    assert tools["mulled-v2-abc123"]["pinned"] is False
    assert any("Multi-tool BioContainers image" in w for w in res.warnings)


def test_container_hint_surfaces_unparsed_lines() -> None:
    """Unrecognised lines in container mode appear in unparsed_lines and warnings."""
    content = """
quay.io/biocontainers/samtools:1.19.2--h50ea8bc_1
not a valid container image line
"""
    res = parse_environment_input(content=content, format="containers")
    assert len(res.data["tools"]) == 1
    assert res.data["unparsed_lines"] == ["not a valid container image line"]
    assert any("Could not parse container reference" in w for w in res.warnings)
