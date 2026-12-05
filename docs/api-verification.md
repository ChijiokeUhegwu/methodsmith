# External API verification log

This document records the live verification of every external metadata API used by `methodsmith`, in accordance with `AGENTS.md` section 9 and `PRD.md` section 10.

**Verified on:** 2026-12-04  
**Client:** `httpx 0.29.0` with descriptive `User-Agent: methodsmith/0.1.0 (https://github.com/methodsmith/methodsmith)`

---

## 1. Anaconda.org & Bioconda / conda-forge metadata

- **Documentation checked:** Anaconda.org REST API (`api.anaconda.org`) and Bioconda `meta.yaml` recipe specification (`extra: identifiers:`).
- **Endpoints probed:**
  - `GET https://api.anaconda.org/package/bioconda/samtools` -> `200 OK` (`tests/recorded/anaconda_bioconda_samtools.json`)
  - `GET https://api.anaconda.org/package/bioconda/fastqc` -> `200 OK` (`tests/recorded/anaconda_bioconda_fastqc.json`)
  - `GET https://api.anaconda.org/package/conda-forge/python` -> `200 OK` (`tests/recorded/anaconda_condaforge_python.json`)
  - `GET https://api.anaconda.org/package/bioconda/nonexistent_fake_tool_xyz_999` -> `404 Not Found` (`{"error": "\"nonexistent_fake_tool_xyz_999\" could not be found"}`)
  - `GET https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/samtools/meta.yaml` -> `200 OK` (`tests/recorded/bioconda_recipe_samtools_meta.yaml`)
  - `GET https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/fastqc/meta.yaml` -> `200 OK` (`tests/recorded/bioconda_meta_fastqc.yaml`)
  - `GET https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/bwa/meta.yaml` -> `200 OK` (`tests/recorded/bioconda_meta_bwa.yaml`)
  - `GET https://raw.githubusercontent.com/bioconda/bioconda-recipes/master/recipes/nonexistent_fake_tool_xyz_999/meta.yaml` -> `404 Not Found`
- **Key findings vs PRD assumptions:**
  - `api.anaconda.org/package/{channel}/{tool}` provides `name`, `home`, `license`, `summary`, `versions`, `latest_version`, `dev_url`, `doc_url`, and `source_git_url`, **but does not expose `extra.identifiers`**.
  - `extra.identifiers` (`biotools:<id>`, `doi:<doi>`) lives in the Bioconda recipe `meta.yaml` on GitHub (`bioconda/bioconda-recipes`).
  - Bioconda `meta.yaml` files frequently contain Jinja2 syntax (`{% set name = "FastQC" %}`, `{{ name|lower }}`). Because executing Jinja templates violates read-only/untrusted-input rules, `methodsmith` parses `{% set ... = "..." %}` string assignments and `about:` / `extra: identifiers:` sections statically.
- **Unverified:**
  - `conda-forge` feedstock `meta.yaml` (`conda-forge/<tool>-feedstock`) rate-limiting and `recipe.yaml` (rattler-build v1 format) coverage were not exhaustively tested across multiple feedstocks.

## 2. bio.tools REST API

- **Documentation checked:** `bio.tools` REST API / `biotoolsSchema` specification.
- **Endpoints probed:**
  - `GET https://bio.tools/api/tool/samtools?format=json` -> `200 OK` (`tests/recorded/biotools_samtools.json`)
  - `GET https://bio.tools/api/tool/fastqc?format=json` -> `200 OK` (`tests/recorded/biotools_fastqc.json`)
  - `GET https://bio.tools/api/tool/?q=samtools&format=json` -> `200 OK` (`tests/recorded/biotools_search_samtools.json`)
  - `GET https://bio.tools/api/tool/nonexistent_fake_tool_xyz_999?format=json` -> `404 Not Found` (`{"detail":"Not found."}`)
  - `GET https://bio.tools/api/tool/?q=nonexistent_fake_tool_xyz_999&format=json` -> `200 OK` (`{"count": 0, "next": null, "previous": null, "list": []}`, `tests/recorded/biotools_search_not_found.json`)
- **Key findings vs PRD assumptions:**
  - Exact lookup returns `name`, `homepage`, `biotoolsID`, `license`, and `publication[]` (each item containing `doi`, `pmid`, `pmcid`, `type`, `version`, `note`).
  - A single tool can list **multiple** publications with `"type": ["Primary"]` (observed for `samtools`: `10.1093/bioinformatics/btp352` and `10.1093/gigascience/giab008`) or publications with `"type": ["Other"]` (observed for `fastqc`: `10.7490/f1000research.1114334.1`).
  - Search (`?q=...`) uses fuzzy matching; callers must filter/score results against exact `biotoolsID` or `name` to avoid false-positive matches.
- **Unverified:**
  - Pagination behaviour when `?q=` returns more than one page of candidate matches.

## 3. nf-core module metadata

- **Documentation checked:** nf-core modules `meta.yml` specification (`tools:` block with `doi`, `licence`, `homepage`, `identifier: biotools:...`).
- **Endpoints probed:**
  - `GET https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/fastqc/meta.yml` -> `200 OK` (`tests/recorded/nfcore_fastqc_meta.yml`)
  - `GET https://raw.githubusercontent.com/nf-core/modules/master/modules/nf-core/samtools/sort/meta.yml` -> `200 OK` (`tests/recorded/nfcore_samtools_sort_meta.yml`)
  - `GET https://api.github.com/repos/nf-core/modules/contents/modules/nf-core/samtools` -> `200 OK` (returned subcommand directory listing `['addreplacerg', 'ampliconclip', ...]`)
- **Key findings vs PRD assumptions:**
  - Single-command tools live at `modules/nf-core/<tool>/meta.yml`, while suite tools (such as `samtools`) live under subcommand directories `modules/nf-core/<tool>/<subcommand>/meta.yml`.
  - `meta.yml` is clean YAML and provides `tools[].<name>.doi`, `identifier` (`biotools:...`), `homepage`, `licence`, and often an inline `publication` dict.
- **Unverified:**
  - GitHub unauthenticated API rate-limit (60 req/hr) behaviour for directory listing fallback when subcommand discovery is needed.

## 4. Repository citation files (`CITATION.cff`)

- **Documentation checked:** Citation File Format (CFF) `1.2.0` specification (`doi`, `identifiers`, `preferred-citation`).
- **Endpoints probed:**
  - `GET https://raw.githubusercontent.com/MultiQC/MultiQC/main/CITATION.cff` -> `200 OK` (`tests/recorded/multiqc_citation.cff`)
- **Key findings:**
  - `CITATION.cff` parses cleanly with `yaml.safe_load`.
  - `preferred-citation` holds the preferred paper metadata (including `doi`, `title`, `authors`, `journal`, `volume`, `issue`, `year`, `start`, `end`) when distinct from the software release DOI.
- **Unverified:**
  - Extraction of citations from unstructured `README.md` citation sections (handled conservatively with DOI regex extraction only when `CITATION.cff` is absent).

## 5. Crossref REST API

- **Documentation checked:** Crossref REST API documentation (`/works/{doi}`, polite pool via `mailto` / `User-Agent`).
- **Endpoints probed:**
  - `GET https://api.crossref.org/works/10.1093/gigascience/giab008` -> `200 OK` (`tests/recorded/crossref_giab008.json`)
  - `GET https://api.crossref.org/works/10.1093/gigascience/giab008/transform/application/x-bibtex` -> `200 OK` (`tests/recorded/crossref_giab008.bib`)
  - `GET https://api.crossref.org/works/10.1093/bioinformatics/btw354` -> `200 OK` (`tests/recorded/crossref_btw354.json`)
  - `GET https://api.crossref.org/works/10.1093/bioinformatics/btp352` -> `200 OK` (`tests/recorded/crossref_btp352.json`)
  - `GET https://api.crossref.org/works/10.9999/nonexistent-doi-xyz` -> `404 Not Found` (`Resource not found.`)
  - `GET https://api.crossref.org/works/10.48550/arXiv.1303.3997` -> `404 Not Found` (`Resource not found.`)
- **Key findings vs PRD assumptions:**
  - `/works/{doi}` JSON provides structured `DOI`, `title[]`, `author[]`, `container-title[]`, `published-print`/`published-online`/`issued`, `volume`, `issue`, `page`/`article-number`, `URL`, and `type`, allowing deterministic formatting into BibTeX, RIS, and plain text from one cached call.
  - DataCite DOIs (such as `10.48550/arXiv.*` or Zenodo `10.5281/zenodo.*`) return `404` on Crossref. Resolvers must retain the DOI and emit a partial formatted citation with a warning rather than discarding valid DataCite DOIs.
- **Unverified:**
  - `429 Too Many Requests` backoff under sustained polite-pool load (backoff logic is implemented and tested via recorded/mocked responses).
