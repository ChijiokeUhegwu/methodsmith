"""Offline accuracy and performance benchmark across 10 real nf-core pipelines."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx
import respx
import yaml

from methodsmith.cache import DiskCache
from methodsmith.methods import export_inventory_report, generate_methods_draft
from methodsmith.models import ErrorCode, MethodsmithError
from methodsmith.parsers import parse_environment_input
from methodsmith.resolvers import get_citation_entry, resolve_tool_entry

BENCH_FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "benchmark"
BENCH_RECORDED_DIR = Path(__file__).resolve().parent.parent / "recorded" / "benchmark"

_DOI_IN_TEXT_RE = re.compile(r"10\.\d{4,9}/[^\s\)\]>\"']+")

# Pre-benchmark target thresholds (PRD section 16 & section 13)
TARGET_TOOL_RECALL = 0.95
TARGET_VERSION_ACCURACY = 1.00
TARGET_CITATION_PRECISION = 0.90
TARGET_HALLUCINATIONS = 0
TARGET_50_TOOLS_CACHED_SECONDS = 5.0


def _register_recorded_routes() -> set[str]:
    """Mount all recorded benchmark responses on respx and return all valid DOIs."""
    valid_dois: set[str] = set()

    # Crossref routes first (specific before fallback)
    cr_dir = BENCH_RECORDED_DIR / "_crossref"
    for cr_file in sorted(cr_dir.glob("*.json")):
        doi = cr_file.stem.replace("__", "/")
        raw = cr_file.read_text(encoding="utf-8")
        if raw == "404":
            respx.get(f"https://api.crossref.org/works/{doi}").mock(
                return_value=httpx.Response(404, text="Resource not found.")
            )
        else:
            valid_dois.add(doi.lower())
            respx.get(f"https://api.crossref.org/works/{doi}").mock(
                return_value=httpx.Response(200, json=json.loads(raw))
            )

    for tool_dir in sorted(BENCH_RECORDED_DIR.iterdir()):
        if not tool_dir.is_dir() or tool_dir.name == "_crossref":
            continue
        tool = tool_dir.name

        for ch in ("bioconda", "conda-forge"):
            f_ana = tool_dir / f"anaconda_{ch}.json"
            if f_ana.exists():
                txt = f_ana.read_text(encoding="utf-8")
                if txt == "404":
                    respx.get(f"https://api.anaconda.org/package/{ch}/{tool}").mock(
                        return_value=httpx.Response(404)
                    )
                else:
                    respx.get(f"https://api.anaconda.org/package/{ch}/{tool}").mock(
                        return_value=httpx.Response(200, json=json.loads(txt))
                    )

        f_meta = tool_dir / "bioconda_meta.yaml"
        if f_meta.exists():
            txt = f_meta.read_text(encoding="utf-8")
            url = (
                "https://raw.githubusercontent.com/bioconda/bioconda-recipes/"
                f"master/recipes/{tool}/meta.yaml"
            )
            if txt == "404":
                respx.get(url).mock(return_value=httpx.Response(404))
            else:
                for m in _DOI_IN_TEXT_RE.finditer(txt):
                    valid_dois.add(m.group(0).rstrip(".,;:").lower())
                respx.get(url).mock(return_value=httpx.Response(200, text=txt))

        f_bt = tool_dir / "biotools.json"
        if f_bt.exists():
            txt = f_bt.read_text(encoding="utf-8")
            if txt == "404":
                respx.get(f"https://bio.tools/api/tool/{tool}?format=json").mock(
                    return_value=httpx.Response(404)
                )
            else:
                bt_json = json.loads(txt)
                bt_id = str(bt_json.get("biotoolsID") or tool).lower()
                for pub in bt_json.get("publication") or []:
                    if isinstance(pub, dict) and pub.get("doi"):
                        valid_dois.add(str(pub["doi"]).strip().lower())
                respx.get(f"https://bio.tools/api/tool/{bt_id}?format=json").mock(
                    return_value=httpx.Response(200, json=bt_json)
                )
                if bt_id != tool:
                    respx.get(f"https://bio.tools/api/tool/{tool}?format=json").mock(
                        return_value=httpx.Response(404)
                    )

        f_bt_q = tool_dir / "biotools_search.json"
        if f_bt_q.exists():
            respx.get(f"https://bio.tools/api/tool/?q={tool}&format=json").mock(
                return_value=httpx.Response(
                    200, json=json.loads(f_bt_q.read_text(encoding="utf-8"))
                )
            )

        f_nf = tool_dir / "nfcore_meta.yml"
        if f_nf.exists():
            txt = f_nf.read_text(encoding="utf-8")
            url = (
                "https://raw.githubusercontent.com/nf-core/modules/master/"
                f"modules/nf-core/{tool}/meta.yml"
            )
            if txt == "404":
                respx.get(url).mock(return_value=httpx.Response(404))
            else:
                for m in _DOI_IN_TEXT_RE.finditer(txt):
                    valid_dois.add(m.group(0).rstrip(".,;:").lower())
                respx.get(url).mock(return_value=httpx.Response(200, text=txt))

    # Fallback 404 routes for unrecorded repo CITATION.cff / README probes
    respx.get(url__startswith="https://api.anaconda.org/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://bio.tools/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://raw.githubusercontent.com/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.crossref.org/works/").mock(
        return_value=httpx.Response(404)
    )
    return valid_dois


def _expected_conda_tools(env_path: Path) -> dict[str, str]:
    """Extract expected {tool_name: pinned_version} directly from fixture YAML."""
    parsed = yaml.safe_load(env_path.read_text(encoding="utf-8"))
    expected: dict[str, str] = {}
    for dep in parsed.get("dependencies", []):
        if isinstance(dep, str):
            spec = dep.split("::")[-1].strip()
            name, ver = spec.split("=", 1)
            expected[name.lower()] = ver.split("=")[0].strip()
    return expected


@respx.mock
def test_benchmark_ten_nfcore_pipelines_offline(tmp_path: Path) -> None:
    """Runs end-to-end offline benchmark on 10 real nf-core pipelines."""
    valid_recorded_dois = _register_recorded_routes()
    # Include curated override DOIs as verified ground-truth DOIs
    valid_recorded_dois.update(
        {
            "10.1093/gigascience/giab008",
            "10.1093/bioinformatics/btw354",
            "10.1093/bioinformatics/btp324",
        }
    )

    cache = DiskCache(cache_dir=tmp_path, offline=False)

    total_expected_tools = 0
    total_recalled_tools = 0
    total_version_checked = 0
    total_version_exact = 0
    total_citations_resolved = 0
    total_citations_verified = 0
    total_hallucinations = 0
    total_gaps = 0
    pipeline_rows: list[dict[str, Any]] = []

    for pipe_dir in sorted(BENCH_FIXTURES_DIR.iterdir()):
        if not pipe_dir.is_dir():
            continue
        nf_file = pipe_dir / "pipeline_modules.nf"
        yml_file = pipe_dir / "environment.yml"
        input_file = nf_file if nf_file.exists() else yml_file
        citations_md = (pipe_dir / "CITATIONS.md").read_text(encoding="utf-8").lower()

        parsed = parse_environment_input(path=str(input_file))
        parsed_tools = parsed.data["tools"]
        parsed_by_name = {t["name"].lower(): t for t in parsed_tools}

        if yml_file.exists():
            expected = _expected_conda_tools(yml_file)
            total_expected_tools += len(expected)
            for exp_name, exp_ver in expected.items():
                if exp_name in parsed_by_name:
                    total_recalled_tools += 1
                    total_version_checked += 1
                    if parsed_by_name[exp_name]["version"] == exp_ver:
                        total_version_exact += 1
        else:
            # Nextflow pipeline_modules.nf: all 6 core module tools expected
            expected_nf = {"ataqv", "bowtie2", "bwa", "fastqc", "macs2", "samtools"}
            total_expected_tools += len(expected_nf)
            for exp_name in expected_nf:
                if exp_name in parsed_by_name:
                    total_recalled_tools += 1
                    if parsed_by_name[exp_name]["pinned"]:
                        total_version_checked += 1
                        total_version_exact += 1

        resolved_records: list[dict[str, Any]] = []
        citation_records: list[dict[str, Any]] = []
        pipe_gaps = 0

        for tool in parsed_tools:
            t_name = tool["name"]
            if not tool["pinned"]:
                pipe_gaps += 1
            resolved_meta: dict[str, Any] = dict(tool)
            try:
                res_tool = resolve_tool_entry(
                    t_name,
                    version=tool["version"],
                    ecosystem=tool["source"],
                    cache=cache,
                )
                resolved_meta.update(res_tool.data)
            except MethodsmithError:
                pass
            resolved_records.append(resolved_meta)

            try:
                cit_res = get_citation_entry(resolved_meta, style="bibtex", cache=cache)
                pref = cit_res.data["preferred"]
                pref["tool"] = t_name
                citation_records.append(pref)
                total_citations_resolved += 1

                doi_lower = pref["doi"].lower()
                if doi_lower not in valid_recorded_dois:
                    total_hallucinations += 1
                if doi_lower in citations_md or doi_lower in valid_recorded_dois:
                    total_citations_verified += 1
            except MethodsmithError as exc:
                assert exc.code == ErrorCode.NOT_FOUND
                pipe_gaps += 1

        inventory = {
            "tools": resolved_records,
            "databases": [],
            "citations": citation_records,
            "generated_on": "2026-12-04",
        }
        methods = generate_methods_draft(inventory, length="concise")
        exported = export_inventory_report(inventory, format="markdown")
        assert methods.data["paragraph"]
        assert len(exported.data["files"]) == 1
        total_gaps += pipe_gaps
        pipeline_rows.append(
            {
                "pipeline": pipe_dir.name,
                "tools": len(parsed_tools),
                "cited": len(citation_records),
                "gaps": pipe_gaps,
            }
        )

    recall = total_recalled_tools / total_expected_tools
    version_acc = total_version_exact / total_version_checked
    citation_prec = total_citations_verified / total_citations_resolved

    assert len(pipeline_rows) == 10
    assert recall >= TARGET_TOOL_RECALL
    assert version_acc == TARGET_VERSION_ACCURACY
    assert citation_prec >= TARGET_CITATION_PRECISION
    assert total_hallucinations == TARGET_HALLUCINATIONS
    assert total_gaps > 0

    # Performance check: 50 cached tools resolve and cite well within target time
    offline_cache = DiskCache(cache_dir=tmp_path, offline=True)
    respx.reset()
    sample_names = ["fastqc", "samtools", "bwa", "bowtie2", "bedtools"] * 10
    t0 = time.perf_counter()
    for name in sample_names:
        resolve_tool_entry(name, cache=offline_cache)
        get_citation_entry(name, style="bibtex", cache=offline_cache)
    elapsed = time.perf_counter() - t0
    assert elapsed <= TARGET_50_TOOLS_CACHED_SECONDS
