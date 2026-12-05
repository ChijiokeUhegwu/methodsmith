"""Unit tests for the on-disk metadata cache and offline settings."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from methodsmith.cache import DiskCache


def test_cache_set_get_and_expiry(tmp_path: Path) -> None:
    """Cache stores entries on disk and honours TTL expiry."""
    cache = DiskCache(cache_dir=tmp_path, ttl_seconds=60)
    stored = cache.set("biotools_tool", "samtools", {"biotoolsID": "samtools"})
    assert stored.status_code == 200

    hit = cache.get("biotools_tool", "samtools")
    assert hit is not None
    assert hit.payload == {"biotoolsID": "samtools"}

    # Force expiry by writing an aged fetched_at timestamp
    expired_cache = DiskCache(cache_dir=tmp_path, ttl_seconds=0)
    assert expired_cache.get("biotools_tool", "samtools") is None

    # Simulate entry older than 60s
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    parsed = json.loads(files[0].read_text(encoding="utf-8"))
    parsed["fetched_at"] = time.time() - 120
    files[0].write_text(json.dumps(parsed), encoding="utf-8")
    assert cache.get("biotools_tool", "samtools") is None


def test_cache_negative_404_and_corrupt_file(tmp_path: Path) -> None:
    """Cache records 404 negative results and ignores corrupt cache files."""
    cache = DiskCache(cache_dir=tmp_path, ttl_seconds=60)
    neg = cache.set("biotools_tool", "missing_tool", payload=None, status_code=404)
    assert neg.status_code == 404

    hit = cache.get("biotools_tool", "missing_tool")
    assert hit is not None
    assert hit.status_code == 404
    assert hit.payload is None

    corrupt = next(iter(tmp_path.glob("*.json")))
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert cache.get("biotools_tool", "missing_tool") is None


def test_cache_env_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Environment variables configure cache directory, TTL, and offline flag."""
    monkeypatch.setenv("METHODSMITH_CACHE_DIR", str(tmp_path / "env_cache"))
    monkeypatch.setenv("METHODSMITH_CACHE_TTL_SECONDS", "300")
    monkeypatch.setenv("METHODSMITH_OFFLINE", "1")

    cache = DiskCache()
    assert cache.cache_dir == tmp_path / "env_cache"
    assert cache.ttl_seconds == 300
    assert cache.offline is True
