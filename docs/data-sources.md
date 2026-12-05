# External data sources, licences, and terms of use

This document records the upstream registries and metadata sources queried by `methodsmith`, along with their licences, terms, and privacy constraints (`AGENTS.md` section 9, `PRD.md` section 13).

| Source | Endpoint / Origin | Licence / Terms | Data sent outbound | Notes |
|---|---|---|---|---|
| **Anaconda.org API** | `https://api.anaconda.org/package/{channel}/{tool}` | Anaconda.org public metadata API; packages carry individual open-source licences recorded in `license` | Channel and package name only | Used for package homepage, licence, and version existence checks. |
| **Bioconda recipes** | `https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/{tool}/meta.yaml` | MIT Licence (`bioconda/bioconda-recipes`) | Package name only | Parsed statically (no Jinja execution) for `extra.identifiers` (`biotools:`, `doi:`), `about.home`, and `about.license`. |
| **conda-forge feedstocks** | `https://raw.githubusercontent.com/conda-forge/{tool}-feedstock/main/recipe/meta.yaml` | BSD-3-Clause (`conda-forge`) | Package name only | Queried when ecosystem is `conda-forge` or Bioconda lookup misses. |
| **bio.tools** | `https://bio.tools/api/tool/` | CC-BY 4.0 (ELIXIR bio.tools registry metadata) | Tool name or bio.tools ID only | Used for canonical metadata, publications, and primary/alternate citation roles. |
| **nf-core/modules** | `https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/.../meta.yml` | MIT Licence (`nf-core/modules`) | Tool name only | Used for `doi`, `biotools` identifiers, homepage, and licence metadata. |
| **Upstream GitHub repositories (`CITATION.cff` / `README.md`)** | `https://raw.githubusercontent.com/{owner}/{repo}/...` | Per-repository open-source licence | Repository `owner/repo` derived from resolved homepage/dev URL only | Fetched only when sources 1–3 fail to yield a citation (`PRD.md` section 10). |
| **Crossref REST API** | `https://api.crossref.org/works/{doi}` | Public API; metadata records are public domain / CC0 facts; polite pool requested via `User-Agent` (and optional `METHODSMITH_CONTACT_EMAIL`) | DOI string only | Used to retrieve bibliographic fields for formatting DOIs into BibTeX, RIS, and plain text. Never used for discovery. |
| **Curated overrides** | Packaged `src/methodsmith/data/overrides.yaml` | MIT Licence (`methodsmith`) | None (local) | Offline-capable curated overrides with explicit source, reason, and reviewer fields. |

## Operational safeguards

1. **Privacy:** Only tool names, repository slugs derived from public package metadata, and DOIs leave the local machine. User file contents, local paths, and environment variables are never transmitted.
2. **Caching:** All external HTTP lookups are cached on disk (`src/methodsmith/cache.py`) with configurable TTL (`METHODSMITH_CACHE_TTL_SECONDS`, default 7 days) and cache directory (`METHODSMITH_CACHE_DIR`, defaulting via `platformdirs`).
3. **Offline mode:** Controlled by `METHODSMITH_OFFLINE=1` (or per-call flag where applicable). Offline mode reads only the local cache and `data/overrides.yaml`, returning `OFFLINE_CACHE_MISS` when an uncached network lookup is required.
