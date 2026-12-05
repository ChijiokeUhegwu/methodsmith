"""Unit tests for Crossref parsing and BibTeX / RIS / plain-text formatters."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from methodsmith.citations import (
    BibMetadata,
    build_citation_key,
    format_citation,
)
from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.resolvers.crossref import parse_crossref_work

RECORDED_DIR = Path(__file__).resolve().parent.parent / "recorded"


def test_crossref_recorded_samtools_formatting() -> None:
    """Formats recorded Crossref metadata into BibTeX, RIS, and plain text."""
    raw = json.loads(
        (RECORDED_DIR / "crossref_giab008.json").read_text(encoding="utf-8")
    )
    meta = parse_crossref_work(raw["message"], "10.1093/gigascience/giab008")
    key = build_citation_key(meta, fallback_name="samtools")

    assert key == "danecek2021"
    assert meta.title == "Twelve years of SAMtools and BCFtools"
    assert meta.journal == "GigaScience"
    assert meta.year == 2021
    assert meta.volume == "10"
    assert meta.issue == "2"

    bib = format_citation(meta, key, style="bibtex")
    assert "@article{danecek2021," in bib
    assert "doi = {10.1093/gigascience/giab008}" in bib
    assert "author = {Danecek, Petr and Bonfield, James K" in bib

    ris = format_citation(meta, key, style="ris")
    assert ris.startswith("TY  - JOUR\n")
    assert "AU  - Danecek, Petr" in ris
    assert "DO  - 10.1093/gigascience/giab008" in ris
    assert ris.endswith("ER  - ")

    text = format_citation(meta, key, style="text")
    assert text.startswith("[danecek2021] Danecek, Petr et al. (2021)")
    assert "https://doi.org/10.1093/gigascience/giab008" in text


def test_citation_key_unicode_and_invalid_style() -> None:
    """Normalises Unicode surnames and rejects unsupported citation styles."""
    raw = json.loads(
        (RECORDED_DIR / "crossref_btw354.json").read_text(encoding="utf-8")
    )
    meta = parse_crossref_work(raw["message"], "10.1093/bioinformatics/btw354")
    assert build_citation_key(meta) == "ewels2016"

    minimal = BibMetadata(doi="10.1234/example")
    assert build_citation_key(minimal, fallback_name="mytool").startswith("mytool")

    with pytest.raises(MethodsmithError) as exc_info:
        format_citation(meta, "ewels2016", style="apa")
    assert exc_info.value.code == ErrorCode.INVALID_INPUT
