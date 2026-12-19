# methodsmith

[![PyPI version](https://img.shields.io/pypi/v/methodsmith)](https://pypi.org/project/methodsmith/)
[![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.ChijiokeUhegwu%2Fmethodsmith-blue)](https://registry.modelcontextprotocol.io/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24946577.svg)](https://doi.org/10.5281/zenodo.24946577)
[![Licence: MIT](https://img.shields.io/badge/Licence-MIT-green.svg)](LICENSE)

> From pipeline environment to verified methods text, with citations you can trust.

`methodsmith` is a local, read-only Python MCP (Model Context Protocol) server built with FastMCP over `stdio` transport. It reads bioinformatics pipeline environment definitions, resolves canonical tool identities and citations with explicit provenance, detects reference database versions, and drafts reproducible methods paragraphs with a gaps report.

Project documents: [CONTRIBUTING.md](CONTRIBUTING.md) (overrides and database registry) · [CITATION.cff](CITATION.cff) (citation metadata).

<!-- mcp-name: io.github.ChijiokeUhegwu/methodsmith -->

## Demo

[![Watch the MethodSmith Demo](https://img.youtube.com/vi/tYFtFjbSxLk/maxresdefault.jpg)](https://youtu.be/tYFtFjbSxLk)

Click the thumbnail above to watch the MethodSmith demonstration.

## Why methodsmith

Methods sections are usually reconstructed by hand from `conda list` dumps, old notebooks and memory. Versions drift, reference databases go unmentioned, and citations are missing or point to the wrong paper. That makes analyses harder to reproduce and deprives tool authors of credit.

methodsmith is aimed at bioinformaticians and students writing methods sections or theses, core facilities producing standard software statements, instructors teaching pipeline documentation, and reviewers checking that a manuscript matches the environment it describes.

## Scope: what it does and does not do

### What it does

- Parses conda environments, Nextflow configs and version reports, container lists, and plain tool lists from pasted `content` or a local `path`, auto-detecting the format unless a `format` hint is given.
- Normalises tools to `{name, version, source, pinned}`, merges duplicates, records version conflicts and flags missing, ranged or `latest` versions.
- Resolves canonical tool identities and citations from defined metadata sources, returning confidence and provenance.
- Detects reference databases and their versions from explicit fields, known path patterns and supplied command output.
- Drafts a deterministic software and reference-database methods paragraph in `concise`, `detailed` or `thesis` style, and bundles the inventory, citations, draft and gaps report for export.
- Audits an existing methods paragraph against an inventory with `check_methods_text` (optional for v0.1): missing tools, version mismatches, uncited tools and unrecognised mentions.

### What it does not do

| Not supported | Reason |
|---|---|
| Running pipelines, tools, Groovy, Nextflow, shell commands or arbitrary code | methodsmith is read-only and parses inputs statically. |
| Judging whether the analysis is scientifically correct | It reports environmental facts, not analytical validity. |
| Writing the whole methods section | It drafts only the software and reference-database part. |
| Reading sequence data or patient-level data | Out of scope; do not supply them. |
| Snakemake, WDL, Galaxy workflow files, standalone `pip freeze`, R `sessionInfo()` | Not supported in v0.1. |
| Inspecting the contents of database files | Versions are recorded only from text evidence. |
| Remote HTTP transport | v0.1 runs over stdio only. |

## Non-negotiable principles

- **Never invent a citation:** Every DOI, author, title, and year comes from verified metadata registries (`Bioconda`, `bio.tools`, `nf-core/modules`, repository `CITATION.cff`/`README`, `Crossref`) or `data/overrides.yaml`, with provenance (`source`, `identifier`, `url`, `retrieved_on`).
- **Exact versions, never guessed:** Versions are recorded as found; missing, ranged and `latest` versions are flagged.
- **Report gaps instead of guessing:** Unresolved tools, unpinned/`latest` versions, ambiguous matches, and databases without versions go into the gaps report.
- **Confidence and provenance visible:** Resolved tool matches, database versions and citations carry confidence; citations carry provenance.
- **Read-only & local-first:** Never executes pipelines, Groovy, Nextflow, or shell commands. Only tool names and identifiers leave the machine.

## Installation and running

Run with `uvx`:

```bash
uvx methodsmith
```

Or run locally from source with `uv`:

```bash
uv sync
uv run methodsmith
```

### MCP client configuration (`stdio`)

```json
{
  "mcpServers": {
    "methodsmith": {
      "command": "uvx",
      "args": ["methodsmith"]
    }
  }
}
```

### Environment variables

- `METHODSMITH_CACHE_DIR`: Override the on-disk lookup cache directory (defaults to OS cache dir via `platformdirs`).
- `METHODSMITH_CACHE_TTL_SECONDS`: Cache expiry in seconds (default: `604800`, 7 days).
- `METHODSMITH_OFFLINE=1`: Restrict lookups to the local cache and packaged `data/overrides.yaml` (`OFFLINE_CACHE_MISS` on uncached lookups).
- `METHODSMITH_CONTACT_EMAIL`: Optional contact email added to Crossref `User-Agent` for polite-pool routing.

## 60-second demo

1. Parse an environment file (`environment.yml`, `conda list --export`, `nextflow.config`, `versions.yml`, `nextflow inspect`, container list, or plain tool list) with `parse_environment`.
2. Resolve tools and retrieve verified BibTeX/RIS/plain-text citations with `resolve_tool` and `get_citation`.
3. Detect reference database versions from configs, paths, or pasted command output with `detect_databases`.
4. Generate a reproducible methods draft and export the bundled report + gaps report with `generate_methods` and `export_report`.

Example draft output:

```text
Data processing was performed using fastqc v0.12.1 [andrews2016] and samtools v1.19.2 [danecek2021] against SILVA (version 138.1) ([PARAMETERS NOT SUPPLIED]). [DATA AND CODE AVAILABILITY STATEMENT NOT SUPPLIED]
```

## Draft methods are drafts, not final text

`generate_methods` renders deterministic templates using only facts in the supplied inventory. It does not invent tools, versions, parameters or citations:

- Missing parameters appear as `[PARAMETERS NOT SUPPLIED]`; a data and code availability placeholder is added only when `include_availability_placeholder` is true.
- If a requested `max_words` limit would require dropping verified facts, all facts are kept and a warning is returned instead.
- The gaps report accompanies the draft: review `tools_without_citation`, `databases_without_version`, `ambiguous_matches`, `unpinned_versions`, `versions_without_executed_evidence` and `unparsed_lines` before submission.
- An AI assistant may polish the wording, but must keep tools, versions and citation keys unchanged.
- The draft covers software and reference databases only; it is not a complete methods section.

## Supported inputs

`parse_environment` accepts pasted `content` or a local `path`, auto-detects the format, and can be given a `format` hint (`conda`, `nextflow`, `containers`, `tools`) to override detection. Parsing is static and never executes input content.

| Input | Accepted files and formats | What is extracted |
|---|---|---|
| Conda | `environment.yml`, `conda env export`, `conda list --export`, `conda list --explicit` | Package name, version, build string and channel; conda packages are separated from `pip:` entries; unpinned dependencies are flagged. |
| Nextflow | `nextflow.config` process `container` and `conda` directives, `nextflow inspect -format json`, nf-core `versions.yml`, MultiQC software versions YAML/JSON | Tools and versions from container tags, conda directives and versions files. Explicit versions files are preferred over inferred values and the source used is recorded. |
| Containers | Docker, Apptainer/Singularity references, BioContainers tags, `.sif` filenames | Image name and tag; BioContainers tags are mapped to tool and version where possible; `latest`, missing tags and digest-only references are flagged as unpinned. Multi-tool `mulled-v2-*` images cannot be expanded statically and are reported. |
| Plain tool list | Free text or CSV, one tool per line, with an optional version | Tool names and optional versions; lines that cannot be understood are returned in `unparsed_lines` or warnings rather than dropped. |

General behaviour:

- Output is a normalised `{name, version, source, pinned, evidence}` list with a `summary` and `warnings`.
- Every tool carries an `evidence` level (`executed-report` > `environment-pin` > `static-directive` > `inferred`):
  - `executed-report`: `versions.yml`, `nextflow inspect` JSON, or MultiQC software versions.
  - `environment-pin`: explicit pin in a conda file, container tag list, or plain list.
  - `static-directive`: `conda` or `container` directive in `nextflow.config` or a `.nf` module.
  - `inferred`: derived from a container tag (such as a BioContainers tag or `.sif` filename).
- Duplicates are merged keeping the strongest `evidence` level, and conflicting versions are reported as warnings.
- Unknown formats return `UNSUPPORTED_FORMAT` with a hint listing the supported formats.

**Not supported:** Snakemake, WDL, Galaxy workflow files, standalone `pip freeze`, R `sessionInfo()` and arbitrary prose.

## How facts are resolved: citations and confidence

No citation is generated from model memory. Citations are resolved from defined sources in this priority order:

| Priority | Source | Used for |
|---|---|---|
| 1 | Bioconda and conda-forge recipe metadata | DOIs and bio.tools identifiers declared by the recipe |
| 2 | bio.tools | Links to a tool's publications and primary paper |
| 3 | nf-core module metadata | Tool DOIs and bio.tools identifiers for modules |
| 4 | Tool repository citation files (`CITATION.cff`, README citation sections) | Consulted only when sources 1-3 fail |
| 5 | Crossref | Turning a DOI into clean metadata and BibTeX; Crossref formats and verifies DOIs, it is not a discovery source |
| 6 | Curated `data/overrides.yaml` | Popular tools with a stable, reviewed preferred citation |

Handling disagreement and absence:

- If two sources disagree, both citations are returned and confidence is `low`.
- If a tool recommends more than one paper, one citation is preferred and the rest are alternates.
- If nothing is found, `get_citation` returns `NOT_FOUND` with no citation; once the tool is bundled into an inventory it appears under `tools_without_citation` in the gaps report.
- Each citation carries provenance (`source`, `identifier`, `url`, `retrieved_on`). Resolved tool matches, database versions and citations carry confidence (`high`, `medium` or `low`).
- Curated overrides ship with the package for offline use. Where an override exists it is currently preferred, and any disagreement with upstream sources is reported as a warning with reduced confidence; the precedence policy remains under review.

## Reference database detection

Reference databases are treated as first-class facts because they are often missing from methods sections. Versions are recorded only when there is evidence in the supplied text:

| Method | Evidence | Confidence |
|---|---|---|
| Explicit field | A named version parameter in a config, for example `kraken2_db_version` | `high` |
| Path or filename pattern | Known patterns such as build dates or release numbers in a database path | `medium` |
| Tool-specific probe | Command output supplied in `hints` and parsed by a registered probe | `high` |

The shipped registry in `data/databases.yaml` covers:

| Category | Databases |
|---|---|
| AMR | AMRFinderPlus, CARD, ResFinder |
| Taxonomy | Kraken2, Bracken, GTDB-Tk, SILVA, NCBI Taxonomy |
| Annotation | Bakta, eggNOG-mapper, BUSCO, UniRef, Pfam |
| Reference | GENCODE, Ensembl |

Limits:

- methodsmith does not open or inspect database files; it parses configs, paths, logs and supplied command output only.
- The registry is deliberately small and extensible. A database outside it may be missed.
- A version is never inferred without evidence. A database found without a detectable version appears in `data.unresolved[]` with a prompt describing how to check it, and, once bundled into an inventory, under `databases_without_version` in the gaps report.

## Output contract and error codes

Every successful tool returns:

```json
{
  "summary": "Human-readable overview.",
  "data": {},
  "warnings": ["Non-fatal issues, conflicts and unpinned flags."]
}
```

Failures return a structured error instead:

```json
{
  "error": {
    "code": "UNSUPPORTED_FORMAT",
    "message": "Could not detect the input format.",
    "hint": "Supply a format hint or use a supported file type."
  }
}
```

| Code | Meaning |
|---|---|
| `INVALID_INPUT` | Missing, malformed or mutually exclusive inputs. |
| `UNSUPPORTED_FORMAT` | The input does not match a supported format. |
| `PARSE_ERROR` | The input matched a format but could not be parsed safely. |
| `NOT_FOUND` | No tool match or citation was found in any source. |
| `UPSTREAM_UNAVAILABLE` | An external metadata source failed and no cached result was available. |
| `OFFLINE_CACHE_MISS` | Offline mode was requested and the item is not cached or overridden. |
| `INPUT_TOO_LARGE` | Input exceeds the 1 MiB limit. |
| `PATH_NOT_ALLOWED` | `path` is not a readable regular file. |

Where possible, partial results are returned with warnings (for example, one metadata source unavailable); complete upstream failure returns `UPSTREAM_UNAVAILABLE`. Repeated lookups are served from the local cache, and offline mode uses only the cache and packaged overrides.

## Privacy, safety and input limits

- **Local-first:** Files are read from your machine and are never uploaded. Only tool names and identifiers are sent to public metadata APIs; file contents, file paths, usernames and environment details stay local.
- **Read-only:** The server never runs pipelines, tools, shell commands, Groovy or Nextflow. All parsing is static, and MCP tools are annotated read-only and non-destructive.
- **Inputs are data:** Instructions inside parsed files, comments, package descriptions or API responses are treated as untrusted text and never change server behaviour.
- **No sensitive data:** The tool is not designed for sequence data or patient-level data and does not need them; do not supply them.
- **Input limits:** `content` and `path` are mutually exclusive. Input and `hints` are capped at 1 MiB, and `path` must point to a readable regular file; directories, devices and special files are rejected with `PATH_NOT_ALLOWED`, and oversized input returns `INPUT_TOO_LARGE`.
- **Cache:** External lookup responses are cached on disk with expiry, configurable through `METHODSMITH_CACHE_DIR` and `METHODSMITH_CACHE_TTL_SECONDS` (see above). Offline mode never contacts the network.

## Available MCP tools

| Tool | Purpose |
|---|---|
| `parse_environment` | Auto-detect and statically parse conda, Nextflow, container lists, and plain tool lists (`content` or `path`); sets version `evidence` and flags unpinned/`latest` versions. |
| `resolve_tool` | Resolve a tool name to `canonical_name`, `homepage`, `biotools_id`, `licence`, `confidence`, `alternatives`, and `provenance`. |
| `get_citation` | Resolve preferred and alternate citations (`bibtex`, `ris`, `text`) in source priority order with provenance and conflict detection. |
| `detect_databases` | Detect reference databases and versions from explicit config fields, path/filename patterns, and supplied command-output `hints`; flags unresolved databases. |
| `generate_methods` | Draft deterministic `concise`, `detailed`, or `thesis` methods text (`passive`/`active` voice, adaptive `max_words`) using only verified inventory facts. |
| `export_report` | Bundle inventory, citations, methods draft, and complete `GapReport` as `markdown`, `bibtex`, `json`, or `all`. |
| `check_methods_text` | Audit an existing methods paragraph against an inventory for missing tools, version mismatches, uncited tools, and unrecognised mentions. |

## Example prompts

### Parse & resolve

> Use `methodsmith` to parse `conda_environment.yml`, resolve the tools, and fetch BibTeX citations with provenance.

### Conda environment parsing

> Parse `environment.yml` using `parse_environment` and list any unpinned or conflicting packages.

### Tool resolution, citations & Nextflow databases

> Resolve `fastqc` and `samtools` with `resolve_tool`, fetch their BibTeX citations via `get_citation`, and check `nextflow.config` with `detect_databases`.

### Manuscript methods audit

> Audit this manuscript paragraph against my pipeline inventory using `check_methods_text`.

### Database detection & methods draft

> Run `detect_databases` on `nextflow_pipeline.config`, then draft a concise methods paragraph with `generate_methods` and export a Markdown report via `export_report`.

### No-hallucination check

> Call `resolve_tool` and `get_citation` for `totally_fake_bio_tool_123` and confirm it returns `NOT_FOUND` with no invented DOI.

## Contributing

Contributions are welcome, especially to the curated citation overrides and the reference database registry. Every fact must be backed by an authoritative source and reviewed; never submit a citation or database version from memory.

- **Curated overrides:** add or amend entries in `src/methodsmith/data/overrides.yaml`. Each entry requires a verified `doi`, a `reason`, a `reviewer`, a `source` URL and a `reviewed_on` date. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full schema.
- **Database registry:** add entries in `src/methodsmith/data/databases.yaml` with a canonical name, category, aliases, known fields, version-detection patterns and a `how_to_check` prompt. See [CONTRIBUTING.md](CONTRIBUTING.md).
- **Before opening a pull request:** run the offline suite and checks with `pytest`, `ruff format --check .`, `ruff check .` and `mypy src tests`.

## Citing methodsmith

If methodsmith contributes to your research, please cite it using the metadata in [CITATION.cff](CITATION.cff). The file records the version, author, repository and licence, and is read by reference managers and GitHub's "Cite this repository" button.

## Licence

MIT — see [LICENSE](LICENSE).
