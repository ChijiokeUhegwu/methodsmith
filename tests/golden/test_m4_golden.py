"""Golden tests for reference database detection including real nf-core configs."""

from __future__ import annotations

from pathlib import Path

from methodsmith.databases import detect_databases_input

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_golden_prd_kraken2_path_example() -> None:
    """Matches PRD section 9.4 path-pattern database detection behaviour."""
    res = detect_databases_input(
        content="params.kraken2_db = '/data/dbs/exampledb_20240101'"
    )
    assert res.summary == "Found 1 database with a version inferred from the path."
    assert res.data == {
        "databases": [
            {
                "name": "Kraken2",
                "version": "20240101",
                "source": "content",
                "method": "path-pattern",
                "evidence": "params.kraken2_db path",
                "confidence": "medium",
            }
        ],
        "unresolved": [],
    }
    assert res.warnings == []


def test_golden_real_nfcore_viralrecon_kraken2_unresolved() -> None:
    """Real nf-core/viralrecon config detects Kraken2 without version as unresolved."""
    res = detect_databases_input(
        path=str(FIXTURES_DIR / "nfcore_viralrecon_nextflow.config")
    )
    assert res.data["databases"] == []
    assert len(res.data["unresolved"]) == 1
    assert res.data["unresolved"][0]["name"] == "Kraken2"
    assert "kraken2_db" in res.data["unresolved"][0]["evidence"]
    assert any("Kraken2 version could not be determined" in w for w in res.warnings)
