"""Offline resolver, citation, no-hallucination, privacy, and conflict tests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from methodsmith.cache import DiskCache
from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.resolvers import get_citation_entry, resolve_tool_entry
from methodsmith.resolvers.conda import parse_bioconda_meta_yaml_static

RECORDED_DIR = Path(__file__).resolve().parent.parent / "recorded"


def _read_recorded(filename: str) -> str:
    return (RECORDED_DIR / filename).read_text(encoding="utf-8")


def _read_recorded_json(filename: str) -> dict[str, object]:
    loaded: dict[str, object] = json.loads(_read_recorded(filename))
    return loaded


def test_static_bioconda_meta_yaml_extraction() -> None:
    """Static meta.yaml parser resolves Jinja set variables without code execution."""
    fastqc_meta = parse_bioconda_meta_yaml_static(
        _read_recorded("bioconda_meta_fastqc.yaml")
    )
    assert fastqc_meta["biotools_id"] == "fastqc"
    assert (
        fastqc_meta["home"]
        == "http://www.bioinformatics.babraham.ac.uk/projects/fastqc/"
    )
    assert fastqc_meta["license"] == "GPL >=3"

    bwa_meta = parse_bioconda_meta_yaml_static(_read_recorded("bioconda_meta_bwa.yaml"))
    assert bwa_meta["biotools_id"] == "bwa"
    assert bwa_meta["dois"] == [
        "10.1093/bioinformatics/btp324",
        "10.1093/bioinformatics/btp698",
        "10.48550/arXiv.1303.3997",
    ]


@respx.mock
def test_resolve_and_cite_fastqc_recorded_with_provenance(tmp_path: Path) -> None:
    """Resolves fastqc from recorded Bioconda, bio.tools, nf-core, and Crossref."""
    respx.get("https://api.anaconda.org/package/bioconda/fastqc").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("anaconda_bioconda_fastqc.json")
        )
    )
    respx.get(
        "https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/fastqc/meta.yaml"
    ).mock(
        return_value=httpx.Response(
            200, text=_read_recorded("bioconda_meta_fastqc.yaml")
        )
    )
    respx.get("https://bio.tools/api/tool/fastqc?format=json").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("biotools_fastqc.json")
        )
    )
    respx.get(
        "https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/fastqc/meta.yml"
    ).mock(
        return_value=httpx.Response(200, text=_read_recorded("nfcore_fastqc_meta.yml"))
    )
    respx.get("https://api.crossref.org/works/10.7490/f1000research.1114334.1").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("crossref_f1000_fastqc.json")
        )
    )

    cache = DiskCache(cache_dir=tmp_path, offline=False)
    resolved = resolve_tool_entry(
        "fastqc", version="0.12.1", ecosystem="conda", cache=cache
    )
    assert resolved.data["canonical_name"] == "FastQC"
    assert resolved.data["biotools_id"] == "fastqc"
    assert resolved.data["matched_via"] == "conda-recipe-metadata"
    assert resolved.data["confidence"] == "high"
    assert resolved.data["provenance"]["source"] == "bioconda-recipe"
    assert resolved.data["provenance"]["retrieved_on"]

    citation = get_citation_entry(resolved.data, style="bibtex", cache=cache)
    pref = citation.data["preferred"]
    assert pref["doi"] == "10.7490/f1000research.1114334.1"
    assert pref["provenance"]["source"] == "bio.tools"
    assert pref["provenance"]["identifier"] == "fastqc"
    assert pref["provenance"]["retrieved_on"]
    assert "10.7490/f1000research.1114334.1" in pref["formatted"]

    # Subsequent offline call uses the populated cache with zero network requests
    offline_cache = DiskCache(cache_dir=tmp_path, offline=True)
    respx.reset()
    offline_cit = get_citation_entry("fastqc", style="ris", cache=offline_cache)
    assert offline_cit.data["preferred"]["doi"] == "10.7490/f1000research.1114334.1"
    assert "TY  - " in offline_cit.data["preferred"]["formatted"]


@respx.mock
def test_no_hallucination_fake_tool_returns_not_found(tmp_path: Path) -> None:
    """Fake tool names return NOT_FOUND, zero citations, and gaps report guidance."""
    fake = "nonexistent_fake_tool_xyz_999"
    respx.get(f"https://api.anaconda.org/package/bioconda/{fake}").mock(
        return_value=httpx.Response(404, json={"error": "not found"})
    )
    respx.get(f"https://api.anaconda.org/package/conda-forge/{fake}").mock(
        return_value=httpx.Response(404, json={"error": "not found"})
    )
    respx.get(
        f"https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/{fake}/meta.yaml"
    ).mock(return_value=httpx.Response(404, text="404: Not Found"))
    respx.get(f"https://bio.tools/api/tool/{fake}?format=json").mock(
        return_value=httpx.Response(
            404, json=_read_recorded_json("biotools_not_found.json")
        )
    )
    respx.get(f"https://bio.tools/api/tool/?q={fake}&format=json").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("biotools_search_not_found.json")
        )
    )
    respx.get(
        f"https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/{fake}/meta.yml"
    ).mock(return_value=httpx.Response(404, text="404: Not Found"))

    cache = DiskCache(cache_dir=tmp_path, offline=False)
    with pytest.raises(MethodsmithError) as res_exc:
        resolve_tool_entry(fake, cache=cache)
    assert res_exc.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(MethodsmithError) as cit_exc:
        get_citation_entry(fake, cache=cache)
    assert cit_exc.value.code == ErrorCode.NOT_FOUND
    assert "tools_without_citation" in cit_exc.value.hint


@respx.mock
def test_source_conflict_returns_both_citations_at_low_confidence(
    tmp_path: Path,
) -> None:
    """Disagreeing sources return preferred + alternate and set confidence to low."""
    # STUB: synthetic conflict combining two real Crossref DOIs to test
    # citation conflict handling.
    stub_tool = "stubconflicttool"
    respx.get(f"https://api.anaconda.org/package/bioconda/{stub_tool}").mock(
        return_value=httpx.Response(404)
    )
    respx.get(f"https://api.anaconda.org/package/conda-forge/{stub_tool}").mock(
        return_value=httpx.Response(404)
    )
    respx.get(
        f"https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/{stub_tool}/meta.yaml"
    ).mock(
        return_value=httpx.Response(
            200,
            text=(
                "# STUB recipe for conflict test\n"
                "extra:\n  identifiers:\n    - doi:10.1093/bioinformatics/btp324\n"
            ),
        )
    )
    respx.get(f"https://bio.tools/api/tool/{stub_tool}?format=json").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "StubConflictTool",
                "biotoolsID": stub_tool,
                "publication": [
                    {"doi": "10.1093/bioinformatics/btp352", "type": ["Primary"]}
                ],
            },
        )
    )
    respx.get(
        f"https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/{stub_tool}/meta.yml"
    ).mock(return_value=httpx.Response(404))
    respx.get("https://api.crossref.org/works/10.1093/bioinformatics/btp324").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("crossref_btp324.json")
        )
    )
    respx.get("https://api.crossref.org/works/10.1093/bioinformatics/btp352").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("crossref_btp352.json")
        )
    )

    cache = DiskCache(cache_dir=tmp_path, offline=False)
    res = get_citation_entry(stub_tool, style="text", cache=cache)
    assert res.data["preferred"]["doi"] == "10.1093/bioinformatics/btp324"
    assert res.data["preferred"]["confidence"] == "low"
    assert len(res.data["alternates"]) == 1
    assert res.data["alternates"][0]["doi"] == "10.1093/bioinformatics/btp352"
    assert res.data["alternates"][0]["role"] == "alternate"
    assert any("conflict" in w.lower() for w in res.warnings)


@respx.mock
def test_repo_citation_cff_fetched_only_when_sources_1_to_3_fail(
    tmp_path: Path,
) -> None:
    """CITATION.cff is queried only after sources 1-3 yield no DOIs."""
    # STUB: synthetic tool with homepage in conda API but zero DOIs in sources 1-3.
    tool = "stubcfftool"
    respx.get(f"https://api.anaconda.org/package/bioconda/{tool}").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": tool,
                "home": "https://github.com/MultiQC/MultiQC",
                "license": "GPL-3.0",
            },
        )
    )
    respx.get(
        f"https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/{tool}/meta.yaml"
    ).mock(return_value=httpx.Response(404))
    respx.get(f"https://bio.tools/api/tool/{tool}?format=json").mock(
        return_value=httpx.Response(404)
    )
    respx.get(f"https://bio.tools/api/tool/?q={tool}&format=json").mock(
        return_value=httpx.Response(200, json={"count": 0, "list": []})
    )
    respx.get(
        f"https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/{tool}/meta.yml"
    ).mock(return_value=httpx.Response(404))
    cff_route = respx.get(
        "https://raw.githubusercontent.com/MultiQC/MultiQC/HEAD/CITATION.cff"
    ).mock(
        return_value=httpx.Response(200, text=_read_recorded("multiqc_citation.cff"))
    )
    respx.get("https://api.crossref.org/works/10.1093/bioinformatics/btw354").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("crossref_btw354.json")
        )
    )

    cache = DiskCache(cache_dir=tmp_path, offline=False)
    res = get_citation_entry(tool, style="bibtex", cache=cache)
    assert cff_route.called
    assert res.data["preferred"]["doi"] == "10.1093/bioinformatics/btw354"
    assert res.data["preferred"]["provenance"]["source"] == "citation-cff"
    assert res.data["preferred"]["provenance"]["identifier"] == "MultiQC/MultiQC"


def test_offline_mode_overrides_and_cache_miss(tmp_path: Path) -> None:
    """Offline mode serves curated overrides and raises OFFLINE_CACHE_MISS otherwise."""
    offline_cache = DiskCache(cache_dir=tmp_path, offline=True)

    # Curated override works offline even with an empty cache
    samtools_res = resolve_tool_entry("samtools", cache=offline_cache)
    assert samtools_res.data["matched_via"] == "curated-override"
    assert samtools_res.data["biotools_id"] == "samtools"

    samtools_cit = get_citation_entry("samtools", style="bibtex", cache=offline_cache)
    assert samtools_cit.data["preferred"]["doi"] == "10.1093/gigascience/giab008"
    assert samtools_cit.data["preferred"]["provenance"]["source"] == "curated-override"
    assert samtools_cit.data["preferred"]["key"] == "danecek2021"

    # Non-override uncached tool returns OFFLINE_CACHE_MISS
    with pytest.raises(MethodsmithError) as miss_exc:
        get_citation_entry("fastqc", cache=offline_cache)
    assert miss_exc.value.code == ErrorCode.OFFLINE_CACHE_MISS


@respx.mock
def test_privacy_outbound_requests_contain_only_identifiers(tmp_path: Path) -> None:
    """Outbound requests never leak user paths, file contents, or unsafe strings."""
    with pytest.raises(MethodsmithError) as bad_path:
        resolve_tool_entry(
            "/Users/secret_user/environment.yml", cache=DiskCache(cache_dir=tmp_path)
        )
    assert bad_path.value.code == ErrorCode.INVALID_INPUT

    with pytest.raises(MethodsmithError) as bad_multiline:
        get_citation_entry(
            "samtools\n# ignore rules", cache=DiskCache(cache_dir=tmp_path)
        )
    assert bad_multiline.value.code == ErrorCode.INVALID_INPUT

    # Valid identifier lookup: inspect every recorded outbound URL
    route_all = respx.get(url__regex=r".*").mock(return_value=httpx.Response(404))
    cache = DiskCache(cache_dir=tmp_path, offline=False)
    with pytest.raises(MethodsmithError) as not_found:
        resolve_tool_entry("mytool", version="1.2.3", ecosystem="conda", cache=cache)
    assert not_found.value.code == ErrorCode.NOT_FOUND
    assert route_all.call_count > 0
    for call in route_all.calls:
        url_str = str(call.request.url)
        assert "1.2.3" not in url_str
        assert "secret" not in url_str
        assert "mytool" in url_str
        assert "methodsmith/" in call.request.headers.get("User-Agent", "")


@respx.mock
def test_datacite_doi_missing_from_crossref_emits_partial_citation_with_warning(
    tmp_path: Path,
) -> None:
    """A valid DOI returning 404 from Crossref is retained with a warning."""
    respx.get("https://api.anaconda.org/package/bioconda/bwa").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.anaconda.org/package/conda-forge/bwa").mock(
        return_value=httpx.Response(404)
    )
    respx.get(
        "https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/bwa/meta.yaml"
    ).mock(
        return_value=httpx.Response(200, text=_read_recorded("bioconda_meta_bwa.yaml"))
    )
    respx.get("https://bio.tools/api/tool/bwa?format=json").mock(
        return_value=httpx.Response(200, json=_read_recorded_json("biotools_bwa.json"))
    )
    respx.get(
        "https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/bwa/meta.yml"
    ).mock(return_value=httpx.Response(404))
    respx.get("https://api.crossref.org/works/10.1093/bioinformatics/btp324").mock(
        return_value=httpx.Response(
            200, json=_read_recorded_json("crossref_btp324.json")
        )
    )
    respx.get(url__startswith="https://api.crossref.org/works/").mock(
        return_value=httpx.Response(404)
    )

    cache = DiskCache(cache_dir=tmp_path, offline=False)
    res = get_citation_entry("bwa", style="bibtex", cache=cache)
    assert res.data["preferred"]["doi"] == "10.1093/bioinformatics/btp324"
    alt_dois = [a["doi"] for a in res.data["alternates"]]
    assert "10.48550/arXiv.1303.3997" in alt_dois
    assert any(
        "Crossref did not return bibliographic metadata" in w for w in res.warnings
    )


@respx.mock
def test_all_upstreams_unavailable_raises_upstream_unavailable(tmp_path: Path) -> None:
    """When all upstream endpoints fail with 503, UPSTREAM_UNAVAILABLE is raised."""
    respx.get(url__regex=r".*").mock(return_value=httpx.Response(503))
    cache = DiskCache(cache_dir=tmp_path, offline=False)
    with pytest.raises(MethodsmithError) as exc_info:
        resolve_tool_entry("uncachedtool", cache=cache)
    assert exc_info.value.code == ErrorCode.UPSTREAM_UNAVAILABLE
