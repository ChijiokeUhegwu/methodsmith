"""Live API verification tests (excluded from the default offline test run)."""

from __future__ import annotations

from pathlib import Path

import pytest

from methodsmith.cache import DiskCache
from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.resolvers import get_citation_entry, resolve_tool_entry


@pytest.mark.live
def test_live_resolve_fastqc_and_get_citation(tmp_path: Path) -> None:
    """Live lookup of fastqc resolves canonical metadata and provenance."""
    cache = DiskCache(cache_dir=tmp_path, offline=False)
    resolved = resolve_tool_entry("fastqc", ecosystem="conda", cache=cache)
    assert resolved.data["biotools_id"] == "fastqc"
    assert resolved.data["provenance"]["source"] in {"bioconda-recipe", "bio.tools"}

    citation = get_citation_entry(resolved.data, style="bibtex", cache=cache)
    assert citation.data["preferred"]["doi"]
    assert citation.data["preferred"]["provenance"]["retrieved_on"]


@pytest.mark.live
def test_live_fake_tool_returns_not_found(tmp_path: Path) -> None:
    """Live lookup of a fake tool returns NOT_FOUND with no citation."""
    cache = DiskCache(cache_dir=tmp_path, offline=False)
    with pytest.raises(MethodsmithError) as exc_info:
        resolve_tool_entry("nonexistent_fake_tool_xyz_999", cache=cache)
    assert exc_info.value.code == ErrorCode.NOT_FOUND
