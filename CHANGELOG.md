# Changelog

All notable changes to `methodsmith` are documented in this file.

## [0.1.1] - 2026-12-19

### Added

- **Version evidence provenance (`evidence`):** Every parsed tool entry (`ParsedTool`, `ToolRecord`) now carries an `evidence` field (`executed-report`, `environment-pin`, `static-directive`, or `inferred`) while keeping `pinned` unchanged for backward compatibility.
- **Evidence-aware duplicate merging:** Duplicate tool merges preserve the strongest evidence in order (`executed-report > environment-pin > static-directive > inferred`) and warn when sources disagree on version.
- **Gaps report & exports:** Added `versions_without_executed_evidence` to `GapReport` for tools whose versions are not confirmed by an `executed-report`, surfaced `evidence` in `parse_environment` outputs, exported JSON inventories, and Markdown reports (leaving generated methods prose unchanged).
- **MCP Registry & documentation updates:** Added `"title": "methodsmith"` to `server.json`, added PyPI, MCP Registry, and MIT licence badges plus output-contract documentation in `README.md`, and documented the `evidence` and `versions_without_executed_evidence` schema additions in `PRD.md`.

## [0.1.0] - 2026-12-04

### Added

- **M1 (Scaffold & conda parser):** FastMCP stdio server, Pydantic data model (`models.py`), `parse_environment` for conda `environment.yml`, `conda env export`, `conda list --export`, and `@EXPLICIT`, unpinned version flagging, input size limits, regular-file path checks, and injection/static-safety tests.
- **M2 (Resolvers & citations):** On-disk cache (`cache.py`), offline mode (`METHODSMITH_OFFLINE`), curated `overrides.yaml`, resolvers for Bioconda/Anaconda, `bio.tools`, `nf-core/modules`, `CITATION.cff`/`README`, and Crossref, deterministic BibTeX/RIS/plain-text formatters, `resolve_tool`, `get_citation`, recorded fixtures, and live API verification docs.
- **M3 (Nextflow, containers & plain tool lists):** Static Nextflow parser (`nextflow.config`, `.nf`, `nextflow inspect`, `versions.yml`, MultiQC `software_versions_mqc.yaml` and JSON), Docker/Apptainer/BioContainers parser, and plain tool list / CSV parser with `unparsed_lines` reporting.
- **M4 (Database detection):** Extensible `databases.yaml` registry (15 AMR, taxonomy, annotation, and reference databases), explicit-field, path-pattern, and command-output hint probes, `detect_databases`, and unresolved database prompts.
- **M5 (Methods generation, export & checking):** `generate_methods` (deterministic `concise`/`detailed`/`thesis` templates, adaptive `max_words`, parameter/availability placeholders), `export_report` (`markdown`, `bibtex`, `json`, `all`), complete `GapReport` builder, and `check_methods_text`.
- **M6 (Benchmark & release readiness):** 10-pipeline offline accuracy benchmark (`docs/benchmark.md`), `CITATION.cff`, `CONTRIBUTING.md`, CI and trusted-publishing workflows, and local wheel/sdist build verification.
