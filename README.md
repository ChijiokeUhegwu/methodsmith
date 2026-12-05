# methodsmith

> From pipeline environment to verified methods text, with citations you can trust.

`methodsmith` is a local, read-only Python MCP (Model Context Protocol) server built with FastMCP over `stdio` transport. It reads bioinformatics pipeline environment definitions, resolves canonical tool identities and citations with explicit provenance, detects reference database versions, and drafts reproducible methods paragraphs with a gaps report.

## Non-negotiable principles

- **Never invent a citation:** Every DOI, author, title, and year comes from verified metadata registries (`Bioconda`, `bio.tools`, `nf-core/modules`, repository `CITATION.cff`/`README`, `Crossref`) or `data/overrides.yaml`, with provenance (`source`, `identifier`, `url`, `retrieved_on`).
- **Report gaps instead of guessing:** Unresolved tools, unpinned/`latest` versions, ambiguous matches, and databases without versions go into the gaps report.
- **Read-only & local-first:** Never executes pipelines, Groovy, Nextflow, or shell commands. Only tool names and identifiers leave the machine.

## Installation and running

Run with `uvx` (zero-install once published to PyPI):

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

## Available MCP tools

| Tool | Purpose |
|---|---|
| `parse_environment` | Auto-detect and statically parse conda, Nextflow, container lists, and plain tool lists (`content` or `path`); flags unpinned/`latest` versions. |
| `resolve_tool` | Resolve a tool name to `canonical_name`, `homepage`, `biotools_id`, `licence`, `confidence`, `alternatives`, and `provenance`. |
| `get_citation` | Resolve preferred and alternate citations (`bibtex`, `ris`, `text`) in PRD section 10 priority order with provenance and conflict detection. |
| `detect_databases` | Detect reference databases and versions from explicit config fields, path/filename patterns, and supplied command-output `hints`; flags unresolved databases. |
| `generate_methods` | Draft deterministic `concise`, `detailed`, or `thesis` methods text (`passive`/`active` voice, adaptive `max_words`) using only verified inventory facts. |
| `export_report` | Bundle inventory, citations, methods draft, and complete `GapReport` as `markdown`, `bibtex`, `json`, or `all`. |
| `check_methods_text` | Audit an existing methods paragraph against an inventory for missing tools, version mismatches, uncited tools, and unrecognised mentions. |

## Example prompts

### Conda environment parsing

> Parse `environment.yml` using `parse_environment` and list any unpinned or conflicting packages.

### Tool resolution, citations & Nextflow databases

> Resolve `fastqc` and `samtools` with `resolve_tool`, fetch their BibTeX citations via `get_citation`, and check `nextflow.config` with `detect_databases`.

### Methods generation & report export

> Draft a concise passive-voice methods paragraph from this inventory using `generate_methods` and export a Markdown report with the gaps report via `export_report`.

### Manuscript methods audit

> Audit this manuscript paragraph against my pipeline inventory using `check_methods_text`.

### Parse & resolve

> Use `methodsmith` to parse `conda_environment.yml`, resolve the tools, and fetch BibTeX citations with provenance.

### Database detection & methods draft

> Run `detect_databases` on `nextflow_pipeline.config`, then draft a concise methods paragraph with `generate_methods` and export a Markdown report via `export_report`.

### No-hallucination check

> Call `resolve_tool` and `get_citation` for `totally_fake_bio_tool_123` and confirm it returns `NOT_FOUND` with no invented DOI.

## Licence

MIT — see [LICENSE](LICENSE).
