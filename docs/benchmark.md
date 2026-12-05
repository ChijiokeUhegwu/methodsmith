# Accuracy and Performance Benchmark (M6)

This document records the reproducible offline benchmark evaluating `methodsmith` across **10 real, open-source bioinformatics pipelines** from `nf-core` (`PRD.md` section 16 & section 13).

**Run date:** 2026-12-04  
**Harness:** [tests/unit/test_benchmark.py](file:///c:/Users/Chijioke%20Uhegwu/Desktop/Product%20Folder/methodsmith/tests/unit/test_benchmark.py)  
**Inputs:** [tests/fixtures/benchmark/](file:///c:/Users/Chijioke%20Uhegwu/Desktop/Product%20Folder/methodsmith/tests/fixtures/benchmark) (real `modules.json`, `CITATIONS.md`, module `environment.yml` files, and `nf-core/atacseq` `main.nf` module definitions)  
**Recorded API fixtures:** [tests/recorded/benchmark/](file:///c:/Users/Chijioke%20Uhegwu/Desktop/Product%20Folder/methodsmith/tests/recorded/benchmark) (real responses recorded on 2026-12-04 from `api.anaconda.org`, `bioconda/bioconda-recipes`, `bio.tools`, `nf-core/modules`, and `api.crossref.org`)

---

## 1. Pre-benchmark target thresholds

Set prior to running the benchmark (`PRD.md` sections 13 & 16):

| Metric | Target threshold | Measured result | Status |
|---|---|---|---|
| Tool recall (`parsed / expected`) | >= 95.0% | **100.0% (58 / 58)** | Pass |
| Version accuracy (`exact / pinned`) | 100.0% | **100.0% (58 / 58)** | Pass |
| Verified citation precision | >= 90.0% | **100.0% (37 / 37)** | Pass |
| Hallucinated citations | 0 | **0** | Pass |
| 50-tool cached resolution + citation time | <= 5.0 s | **3.479 s** | Pass |

---

## 2. Per-pipeline results

| Pipeline | Format | Parsed tools | Tool recall | Version accuracy | Citations resolved | Matches in `CITATIONS.md` | Verified source DOIs | Gaps reported |
|---|---|---|---|---|---|---|---|---|
| `nf-core/ampliseq` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 3 | 4 | 2 |
| `nf-core/atacseq` | `nextflow` | 9 | 6 / 6 | 6 / 6 | 6 | 2 | 6 | 5 |
| `nf-core/chipseq` | `conda` | 6 | 6 / 6 | 6 / 6 | 3 | 2 | 3 | 3 |
| `nf-core/fetchngs` | `conda` | 4 | 4 / 4 | 4 / 4 | 1 | 0 | 1 | 3 |
| `nf-core/mag` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 2 | 4 | 2 |
| `nf-core/methylseq` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 3 | 4 | 2 |
| `nf-core/rnaseq` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 2 | 4 | 2 |
| `nf-core/sarek` | `conda` | 6 | 6 / 6 | 6 / 6 | 3 | 2 | 3 | 3 |
| `nf-core/taxprofiler` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 3 | 4 | 2 |
| `nf-core/viralrecon` | `conda` | 6 | 6 / 6 | 6 / 6 | 4 | 4 | 4 | 2 |
| **Total** | — | **61** | **58 / 58 (100.0%)** | **58 / 58 (100.0%)** | **37** | **23** | **37 (100.0%)** | **26** |

---

## 3. Observations

1. **Zero hallucinated citations:** System utilities and library packages without academic papers (`pigz`, `curl`, `htslib`, `duckdb-cli`, `bbmap`, `sra-tools`) and multi-tool container hashes (`mulled-v2-*` in `nf-core/atacseq`) were never assigned guessed DOIs; all 26 unresolved/unpinned items were surfaced in the gaps report.
2. **Comparison against `CITATIONS.md`:** 23 of the 37 resolved preferred DOIs match verbatim inside the corresponding pipeline `CITATIONS.md`. The remaining 14 are verified DOIs from `bio.tools`, `bioconda-recipes`, or `overrides.yaml` where the pipeline's `CITATIONS.md` either lists a PubMed URL without a DOI, cites a different edition (for example `samtools` `btp352` vs curated override `giab008`), or omits secondary tools.
3. **Real-world bug caught and fixed:** Evaluating `nf-core/atacseq`'s real `main.nf` module definitions caught a Nextflow ternary parsing edge case where `workflow.containerEngine == 'singularity'` was previously misparsed as a `'singularity'` tool entry; this was fixed in [nextflow.py](file:///c:/Users/Chijioke%20Uhegwu/Desktop/Product%20Folder/methodsmith/src/methodsmith/parsers/nextflow.py) with a regression test.
4. **Caching and performance:** Adding `@lru_cache` on packaged YAML loaders and direct JSON envelope loading in [cache.py](file:///c:/Users/Chijioke%20Uhegwu/Desktop/Product%20Folder/methodsmith/src/methodsmith/cache.py) reduced 50-tool cached resolution + citation formatting to **3.479 s**.
