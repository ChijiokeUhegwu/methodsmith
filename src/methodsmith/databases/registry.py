"""Loader and validation models for the known database registry."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from typing import Any

import yaml
from pydantic import BaseModel, Field


class DatabaseSpec(BaseModel):
    """Registry definition for a known bioinformatics reference database.

    Attributes:
        name: Canonical display name of the database.
        category: Domain category (``amr``, ``taxonomy``, ``annotation``, or
            ``reference``).
        aliases: Known short names or identifiers appearing in configs/paths.
        explicit_fields: Config parameter keys that directly hold a version.
        path_fields: Config parameter keys that hold database file/dir paths.
        path_patterns: Regex patterns containing a ``version`` capture group for
            extracting versions from paths or filenames.
        probe_patterns: Regex patterns containing a ``version`` capture group for
            parsing user-supplied command outputs (``hints``).
        how_to_check: Guidance shown when a database version cannot be inferred.
    """

    name: str
    category: str
    aliases: list[str] = Field(default_factory=list)
    explicit_fields: list[str] = Field(default_factory=list)
    path_fields: list[str] = Field(default_factory=list)
    path_patterns: list[str] = Field(default_factory=list)
    probe_patterns: list[str] = Field(default_factory=list)
    how_to_check: str = "Supply the database release version or build date."


@lru_cache(maxsize=1)
def load_database_registry() -> list[DatabaseSpec]:
    """Load and validate known database definitions from ``data/databases.yaml``.

    Returns:
        Ordered list of ``DatabaseSpec`` entries.
    """
    resource = files("methodsmith.data").joinpath("databases.yaml")
    raw_text = resource.read_text(encoding="utf-8")
    loaded: Any = yaml.safe_load(raw_text)
    if not isinstance(loaded, dict):
        return []
    raw_list = loaded.get("databases")
    if not isinstance(raw_list, list):
        return []

    specs: list[DatabaseSpec] = []
    for item in raw_list:
        if isinstance(item, dict):
            specs.append(DatabaseSpec.model_validate(item))
    return specs
