# Contributing to methodsmith

Thank you for helping improve `methodsmith`. Every fact returned by `methodsmith` must be traceable to a real metadata source—never guessed or generated from model memory.

## Extending curated citation overrides (`src/methodsmith/data/overrides.yaml`)

When a popular tool has multiple competing DOIs or an ambiguous upstream record, you may propose an override in [src/methodsmith/data/overrides.yaml](src/methodsmith/data/overrides.yaml).

Every entry **must** include:

- `tool`: Lowercase tool/package name (for example `samtools`).
- `doi`: Verified DOI string (no `https://doi.org/` prefix).
- `reason`: Clear explanation for why this paper is the preferred citation.
- `reviewer`: Maintainer or contributor handle.
- `source`: Authoritative URL backing the claim (for example Crossref, `CITATION.cff`, or `bio.tools`).
- `reviewed_on`: ISO date (`YYYY-MM-DD`) of verification.

Optional `citation:` fields (`title`, `authors`, `journal`, `year`, `volume`, `issue`, `pages`, `url`) must be copied verbatim from Crossref or the publisher record so offline mode remains accurate.

## Extending the reference database registry (`src/methodsmith/data/databases.yaml`)

New database entries in [src/methodsmith/data/databases.yaml](src/methodsmith/data/databases.yaml) **must** include:

- `name`: Canonical display name.
- `category`: One of `amr`, `taxonomy`, `annotation`, or `reference`.
- `aliases`: Short identifiers used in configs or filenames.
- `explicit_fields` / `path_fields`: Known parameter names.
- `path_patterns` / `probe_patterns`: Regular expressions with a named `(?P<version>...)` capture group.
- `how_to_check`: Short instruction shown when a version cannot be detected automatically.

## Development checks

Run all offline checks before opening a pull request:

```bash
uv run pytest
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests
```
