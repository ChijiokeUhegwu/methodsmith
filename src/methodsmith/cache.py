"""On-disk metadata cache with configurable location, expiry, and offline mode."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir
from pydantic import BaseModel

DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days


def is_offline_env() -> bool:
    """Return True if ``METHODSMITH_OFFLINE`` enables offline-only mode."""
    raw = os.environ.get("METHODSMITH_OFFLINE", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def default_cache_dir() -> Path:
    """Return the configured cache directory, defaulting to the OS cache dir."""
    env_dir = os.environ.get("METHODSMITH_CACHE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(user_cache_dir("methodsmith"))


def default_ttl_seconds() -> int:
    """Return the configured cache TTL in seconds."""
    raw = os.environ.get("METHODSMITH_CACHE_TTL_SECONDS", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed >= 0:
                return parsed
        except ValueError:
            pass
    return DEFAULT_TTL_SECONDS


class CacheEntry(BaseModel):
    """Cached HTTP lookup payload with retrieval timestamp and status code.

    Attributes:
        namespace: Logical source namespace (for example ``biotools`` or ``crossref``).
        key: Normalised identifier key within the namespace.
        fetched_at: Unix epoch timestamp when the entry was stored.
        retrieved_on: UTC calendar date when the entry was retrieved.
        status_code: Upstream HTTP status code recorded (for example 200 or 404).
        payload: Deserialised JSON/text payload, or None for negative caches.
    """

    namespace: str
    key: str
    fetched_at: float
    retrieved_on: date
    status_code: int = 200
    payload: Any = None


class DiskCache:
    """On-disk JSON cache with TTL expiry for external metadata lookups.

    Args:
        cache_dir: Directory where cache entries are stored. Defaults to
            ``METHODSMITH_CACHE_DIR`` or the platform user cache directory.
        ttl_seconds: Maximum entry age in seconds before expiry. Defaults to
            ``METHODSMITH_CACHE_TTL_SECONDS`` or 7 days.
        offline: If True, callers should treat cache misses as offline misses.
    """

    def __init__(
        self,
        cache_dir: Path | None = None,
        ttl_seconds: int | None = None,
        offline: bool | None = None,
    ) -> None:
        self.cache_dir = cache_dir if cache_dir is not None else default_cache_dir()
        self.ttl_seconds = (
            ttl_seconds if ttl_seconds is not None else default_ttl_seconds()
        )
        self.offline = offline if offline is not None else is_offline_env()

    def _entry_path(self, namespace: str, key: str) -> Path:
        digest = hashlib.sha256(f"{namespace}:{key}".encode()).hexdigest()
        safe_ns = "".join(
            ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in namespace
        )
        return self.cache_dir / f"{safe_ns}_{digest}.json"

    def get(self, namespace: str, key: str) -> CacheEntry | None:
        """Retrieve a non-expired cache entry, or None if missing or expired.

        Args:
            namespace: Source namespace name.
            key: Lookup key within the namespace.

        Returns:
            Matching ``CacheEntry`` when present and valid, else ``None``.
        """
        path = self._entry_path(namespace, key)
        if not path.is_file():
            return None

        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                return None
            entry = CacheEntry.model_construct(
                namespace=str(data["namespace"]),
                key=str(data["key"]),
                fetched_at=float(data["fetched_at"]),
                retrieved_on=date.fromisoformat(str(data["retrieved_on"])),
                status_code=int(data.get("status_code", 200)),
                payload=data.get("payload"),
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

        if self.ttl_seconds == 0 or (time.time() - entry.fetched_at) > self.ttl_seconds:
            return None

        return entry

    def set(
        self,
        namespace: str,
        key: str,
        payload: Any,
        status_code: int = 200,
    ) -> CacheEntry:
        """Store an upstream lookup result on disk.

        Args:
            namespace: Source namespace name.
            key: Lookup key within the namespace.
            payload: Serialisable payload from the upstream response.
            status_code: HTTP status code returned by the upstream service.

        Returns:
            The persisted ``CacheEntry``.
        """
        now = time.time()
        retrieved = datetime.fromtimestamp(now, tz=UTC).date()
        entry = CacheEntry(
            namespace=namespace,
            key=key,
            fetched_at=now,
            retrieved_on=retrieved,
            status_code=status_code,
            payload=payload,
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._entry_path(namespace, key)
        path.write_text(
            json.dumps(entry.model_dump(mode="json"), separators=(",", ":")),
            encoding="utf-8",
        )
        return entry
