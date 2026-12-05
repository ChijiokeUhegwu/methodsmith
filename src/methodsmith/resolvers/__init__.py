"""Tool and citation resolution orchestrators across verified metadata sources."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from methodsmith.cache import DiskCache
from methodsmith.citations.formatters import (
    VALID_CITATION_STYLES,
    BibMetadata,
    build_citation_key,
    format_citation,
)
from methodsmith.models import (
    CitationRecord,
    CitationRole,
    ConfidenceLevel,
    ErrorCode,
    MethodsmithError,
    ProvenanceRecord,
    ToolResponse,
)
from methodsmith.resolvers._http import (
    CachedHttpClient,
    OfflineMissError,
    UpstreamUnavailableError,
    validate_doi,
    validate_tool_identifier,
)
from methodsmith.resolvers.biotools import BioToolsResult, resolve_biotools
from methodsmith.resolvers.conda import CondaMetadataResult, resolve_conda_metadata
from methodsmith.resolvers.crossref import resolve_crossref_doi
from methodsmith.resolvers.nfcore import NfCoreResult, resolve_nfcore
from methodsmith.resolvers.overrides import OverrideEntry, get_override
from methodsmith.resolvers.repo import RepoCitationResult, resolve_repo_citation

VALID_ECOSYSTEMS = frozenset(
    {"conda", "conda-forge", "bioconda", "container", "nf-core", "unknown"}
)


class _CitationCandidate:
    """Internal DOI candidate with provenance and optional inline metadata."""

    def __init__(
        self,
        doi: str,
        source: str,
        identifier: str,
        url: str,
        retrieved_on: date,
        is_primary: bool,
        inline_meta: BibMetadata | None = None,
    ) -> None:
        self.doi = doi
        self.source = source
        self.identifier = identifier
        self.url = url
        self.retrieved_on = retrieved_on
        self.is_primary = is_primary
        self.inline_meta = inline_meta


def _safe_validate_tool_name(raw_name: str) -> str:
    try:
        return validate_tool_identifier(raw_name)
    except ValueError as exc:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Invalid tool identifier: {raw_name!r}.",
            hint="Provide a valid package or tool name without paths or spaces.",
        ) from exc


def resolve_tool_entry(
    name: str,
    version: str | None = None,
    ecosystem: str | None = None,
    cache: DiskCache | None = None,
    client: httpx.Client | None = None,
) -> ToolResponse:
    """Resolve a tool name to a canonical tool record with confidence and provenance.

    Implements ``FR-011``, ``FR-015``, ``FR-030``, ``FR-032``, ``FR-033``, and
    ``FR-035``.

    Args:
        name: Tool or package name to resolve.
        version: Optional version string from environment parsing.
        ecosystem: Optional ecosystem hint (``conda``, ``conda-forge``,
            ``bioconda``, ``container``, ``nf-core``, or ``unknown``).
        cache: Optional ``DiskCache`` instance (defaults to environment settings).
        client: Optional ``httpx.Client`` for testing.

    Returns:
        ``ToolResponse`` containing canonical tool fields, confidence,
        provenance, alternatives, and any warnings.

    Raises:
        MethodsmithError: With ``INVALID_INPUT``, ``NOT_FOUND``,
            ``OFFLINE_CACHE_MISS``, or ``UPSTREAM_UNAVAILABLE``.
    """
    # Version is preserved by callers; metadata resolution uses tool identity.
    _ = version
    safe_name = _safe_validate_tool_name(name)
    norm_ecosystem: str | None = None
    if ecosystem is not None:
        norm_ecosystem = ecosystem.strip().lower()
        if norm_ecosystem not in VALID_ECOSYSTEMS:
            raise MethodsmithError(
                code=ErrorCode.INVALID_INPUT,
                message=f"Unsupported ecosystem '{ecosystem}'.",
                hint=(
                    "Use one of: conda, conda-forge, bioconda, container, "
                    "nf-core, unknown."
                ),
            )

    active_cache = cache if cache is not None else DiskCache()
    override = get_override(safe_name)
    with CachedHttpClient(cache=active_cache, client=client) as http:
        return _resolve_tool_with_http(
            safe_name=safe_name,
            norm_ecosystem=norm_ecosystem,
            override=override,
            http=http,
        )


def _resolve_tool_with_http(
    safe_name: str,
    norm_ecosystem: str | None,
    override: OverrideEntry | None,
    http: CachedHttpClient,
) -> ToolResponse:

    conda_res: CondaMetadataResult | None = None
    biotools_res: BioToolsResult | None = None
    nfcore_res: NfCoreResult | None = None
    warnings: list[str] = []
    upstream_errors = 0
    offline_misses = 0
    sources_tried = 0

    def _try_conda() -> None:
        nonlocal conda_res, upstream_errors, offline_misses, sources_tried
        sources_tried += 1
        try:
            conda_res = resolve_conda_metadata(safe_name, norm_ecosystem, http)
        except OfflineMissError:
            offline_misses += 1
        except UpstreamUnavailableError as exc:
            upstream_errors += 1
            warnings.append(f"Conda metadata lookup unavailable: {exc}")

    def _try_nfcore() -> None:
        nonlocal nfcore_res, upstream_errors, offline_misses, sources_tried
        sources_tried += 1
        try:
            nfcore_res = resolve_nfcore(
                safe_name,
                http,
                allow_subcommand_lookup=(norm_ecosystem == "nf-core"),
            )
        except OfflineMissError:
            offline_misses += 1
        except UpstreamUnavailableError as exc:
            upstream_errors += 1
            warnings.append(f"nf-core metadata lookup unavailable: {exc}")

    def _try_biotools(hinted_id: str | None) -> None:
        nonlocal biotools_res, upstream_errors, offline_misses, sources_tried
        sources_tried += 1
        try:
            biotools_res = resolve_biotools(safe_name, hinted_id, http)
        except OfflineMissError:
            offline_misses += 1
        except UpstreamUnavailableError as exc:
            upstream_errors += 1
            warnings.append(f"bio.tools lookup unavailable: {exc}")

    if norm_ecosystem == "nf-core":
        _try_nfcore()
        hinted_bt = nfcore_res.biotools_id if nfcore_res else None
        _try_biotools(hinted_bt)
        if nfcore_res is None and biotools_res is None:
            _try_conda()
    else:
        _try_conda()
        hinted_bt = conda_res.biotools_id if conda_res else None
        _try_biotools(hinted_bt)
        if conda_res is None and biotools_res is None:
            _try_nfcore()

    if conda_res is None and biotools_res is None and nfcore_res is None:
        if override is not None:
            provenance = ProvenanceRecord(
                source="curated-override",
                identifier=override.tool,
                url="package://methodsmith/data/overrides.yaml",
                retrieved_on=override.reviewed_on,
            )
            data: dict[str, Any] = {
                "canonical_name": override.canonical_name or safe_name,
                "homepage": override.homepage,
                "biotools_id": override.biotools_id,
                "licence": override.licence,
                "confidence": ConfidenceLevel.HIGH.value,
                "matched_via": "curated-override",
                "alternatives": [],
                "provenance": provenance.model_dump(mode="json"),
            }
            return ToolResponse(
                summary=(
                    f"Resolved {safe_name} via curated override with high confidence."
                ),
                data=data,
                warnings=warnings,
            )

        if offline_misses > 0 and offline_misses == sources_tried:
            raise MethodsmithError(
                code=ErrorCode.OFFLINE_CACHE_MISS,
                message=f"Offline cache miss while resolving tool '{safe_name}'.",
                hint=(
                    "Disable offline mode to query upstream registries, or "
                    "populate the cache first."
                ),
            )
        if upstream_errors > 0 and upstream_errors == sources_tried:
            raise MethodsmithError(
                code=ErrorCode.UPSTREAM_UNAVAILABLE,
                message=f"All upstream metadata services failed for '{safe_name}'.",
                hint="Retry later or enable offline mode with cached data.",
            )
        raise MethodsmithError(
            code=ErrorCode.NOT_FOUND,
            message=f"Could not resolve tool '{safe_name}' in any registry.",
            hint=(
                "Verify the tool spelling or add an entry to data/overrides.yaml. "
                "Unresolved tools belong in the gaps report."
            ),
        )

    # Combine resolved metadata across sources deterministically
    canonical_name = (
        (biotools_res.canonical_name if biotools_res else None)
        or (nfcore_res.canonical_name if nfcore_res else None)
        or (conda_res.canonical_name if conda_res else None)
        or (override.canonical_name if override else None)
        or safe_name
    )
    homepage = (
        (biotools_res.homepage if biotools_res else None)
        or (nfcore_res.homepage if nfcore_res else None)
        or (conda_res.homepage if conda_res else None)
        or (override.homepage if override else None)
    )
    biotools_id = (
        (biotools_res.biotools_id if biotools_res else None)
        or (conda_res.biotools_id if conda_res else None)
        or (nfcore_res.biotools_id if nfcore_res else None)
        or (override.biotools_id if override else None)
    )
    licence = (
        (conda_res.licence if conda_res else None)
        or (biotools_res.licence if biotools_res else None)
        or (nfcore_res.licence if nfcore_res else None)
        or (override.licence if override else None)
    )
    alternatives = biotools_res.alternatives if biotools_res else []

    confidence: ConfidenceLevel
    if conda_res is not None and conda_res.matched_via == "conda-recipe-metadata":
        matched_via = conda_res.matched_via
        confidence = (
            biotools_res.confidence
            if biotools_res and biotools_res.confidence == ConfidenceLevel.LOW
            else ConfidenceLevel.HIGH
        )
        provenance = ProvenanceRecord(
            source="bioconda-recipe",
            identifier=safe_name.lower(),
            url=conda_res.source_url,
            retrieved_on=conda_res.retrieved_on,
        )
    elif biotools_res is not None:
        matched_via = "bio.tools"
        confidence = biotools_res.confidence
        provenance = ProvenanceRecord(
            source="bio.tools",
            identifier=biotools_res.biotools_id,
            url=biotools_res.source_url,
            retrieved_on=biotools_res.retrieved_on,
        )
    elif nfcore_res is not None:
        matched_via = "nf-core-modules"
        confidence = ConfidenceLevel.HIGH
        provenance = ProvenanceRecord(
            source="nf-core-modules",
            identifier=safe_name.lower(),
            url=nfcore_res.source_url,
            retrieved_on=nfcore_res.retrieved_on,
        )
    else:
        assert conda_res is not None
        matched_via = conda_res.matched_via
        confidence = ConfidenceLevel.MEDIUM
        provenance = ProvenanceRecord(
            source=conda_res.channel,
            identifier=safe_name.lower(),
            url=conda_res.source_url,
            retrieved_on=conda_res.retrieved_on,
        )

    data = {
        "canonical_name": canonical_name,
        "homepage": homepage,
        "biotools_id": biotools_id,
        "licence": licence,
        "confidence": confidence.value,
        "matched_via": matched_via,
        "alternatives": alternatives,
        "provenance": provenance.model_dump(mode="json"),
    }
    return ToolResponse(
        summary=f"Resolved {safe_name} with {confidence.value} confidence.",
        data=data,
        warnings=warnings,
    )


def _format_candidate_record(
    candidate: _CitationCandidate,
    role: CitationRole,
    confidence: ConfidenceLevel,
    style: str,
    tool_name: str,
    http: CachedHttpClient,
    warnings: list[str],
) -> CitationRecord:
    """Verify/enrich a candidate DOI with Crossref and format in ``style``."""
    bib_meta: BibMetadata | None = None
    try:
        crossref_meta, _, _ = resolve_crossref_doi(candidate.doi, http)
        bib_meta = crossref_meta
    except OfflineMissError:
        if candidate.inline_meta is None:
            raise
    except UpstreamUnavailableError as exc:
        warnings.append(f"Crossref lookup unavailable for DOI {candidate.doi}: {exc}")

    if bib_meta is None:
        if candidate.inline_meta is not None:
            bib_meta = candidate.inline_meta
        else:
            bib_meta = BibMetadata(
                doi=candidate.doi,
                url=f"https://doi.org/{candidate.doi}",
            )
            warnings.append(
                f"Crossref did not return bibliographic metadata for DOI "
                f"{candidate.doi}; emitted minimal citation."
            )

    key = build_citation_key(bib_meta, fallback_name=tool_name)
    formatted = format_citation(bib_meta, key=key, style=style)
    provenance = ProvenanceRecord(
        source=candidate.source,
        identifier=candidate.identifier,
        url=candidate.url,
        retrieved_on=candidate.retrieved_on,
    )
    return CitationRecord(
        key=key,
        doi=candidate.doi,
        formatted=formatted,
        role=role,
        provenance=provenance,
        confidence=confidence,
    )


def get_citation_entry(
    tool: str | dict[str, Any],
    style: str = "bibtex",
    cache: DiskCache | None = None,
    client: httpx.Client | None = None,
) -> ToolResponse:
    """Resolve and format the preferred and alternate citations for a tool.

    Implements PRD section 10 source priority order, Q4 multi-citation policy,
    Q7 curated override precedence, and ``FR-012`` through ``FR-019``,
    ``FR-030``, ``FR-032``, ``FR-033``, and ``FR-035``.

    Args:
        tool: Tool name string or a resolved tool record dictionary.
        style: Citation format (``bibtex``, ``ris``, or ``text``).
        cache: Optional ``DiskCache`` instance.
        client: Optional ``httpx.Client`` for testing.

    Returns:
        ``ToolResponse`` with ``data.preferred``, ``data.alternates[]``, and
        ``warnings[]``.

    Raises:
        MethodsmithError: With ``INVALID_INPUT``, ``NOT_FOUND``,
            ``OFFLINE_CACHE_MISS``, or ``UPSTREAM_UNAVAILABLE``.
    """
    norm_style = style.strip().lower()
    if norm_style not in VALID_CITATION_STYLES:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message=f"Unsupported citation style '{style}'.",
            hint="Use one of: bibtex, ris, text.",
        )

    hinted_biotools_id: str | None = None
    hinted_homepages: list[str] = []
    if isinstance(tool, str):
        raw_name = tool
    elif isinstance(tool, dict):
        raw_name = str(
            tool.get("name")
            or tool.get("canonical_name")
            or tool.get("biotools_id")
            or ""
        )
        if isinstance(tool.get("biotools_id"), str) and tool["biotools_id"].strip():
            hinted_biotools_id = tool["biotools_id"].strip()
        if isinstance(tool.get("homepage"), str) and tool["homepage"].strip():
            hinted_homepages.append(tool["homepage"].strip())
    else:
        raise MethodsmithError(
            code=ErrorCode.INVALID_INPUT,
            message="Tool must be a string name or a resolved tool record.",
            hint="Pass a tool name (for example 'samtools') or resolve_tool output.",
        )

    safe_name = _safe_validate_tool_name(raw_name)
    active_cache = cache if cache is not None else DiskCache()
    with CachedHttpClient(cache=active_cache, client=client) as http:
        return _get_citation_with_http(
            safe_name=safe_name,
            norm_style=norm_style,
            hinted_biotools_id=hinted_biotools_id,
            hinted_homepages=hinted_homepages,
            http=http,
        )


def _get_citation_with_http(
    safe_name: str,
    norm_style: str,
    hinted_biotools_id: str | None,
    hinted_homepages: list[str],
    http: CachedHttpClient,
) -> ToolResponse:
    warnings: list[str] = []

    override: OverrideEntry | None = get_override(safe_name)
    candidates_by_source: dict[str, list[_CitationCandidate]] = {}
    repo_urls: list[str] = list(hinted_homepages)
    upstream_errors = 0
    offline_misses = 0
    sources_tried = 0

    def _add_candidate(source_key: str, cand: _CitationCandidate) -> None:
        candidates_by_source.setdefault(source_key, []).append(cand)

    # Source 1: Bioconda / conda-forge recipe metadata
    sources_tried += 1
    conda_res: CondaMetadataResult | None = None
    try:
        conda_res = resolve_conda_metadata(safe_name, None, http)
    except OfflineMissError:
        offline_misses += 1
    except UpstreamUnavailableError as exc:
        upstream_errors += 1
        warnings.append(f"Conda metadata lookup unavailable: {exc}")

    if conda_res is not None:
        if not hinted_biotools_id and conda_res.biotools_id:
            hinted_biotools_id = conda_res.biotools_id
        for u in conda_res.repo_urls:
            if u not in repo_urls:
                repo_urls.append(u)
        for idx, raw_doi in enumerate(conda_res.dois):
            try:
                norm_doi = validate_doi(raw_doi)
            except ValueError:
                continue
            _add_candidate(
                "bioconda-recipe",
                _CitationCandidate(
                    doi=norm_doi,
                    source="bioconda-recipe",
                    identifier=safe_name.lower(),
                    url=conda_res.source_url,
                    retrieved_on=conda_res.retrieved_on,
                    is_primary=(idx == 0 and len(conda_res.dois) == 1),
                ),
            )

    # Source 2: bio.tools registry
    sources_tried += 1
    biotools_res: BioToolsResult | None = None
    try:
        biotools_res = resolve_biotools(safe_name, hinted_biotools_id, http)
    except OfflineMissError:
        offline_misses += 1
    except UpstreamUnavailableError as exc:
        upstream_errors += 1
        warnings.append(f"bio.tools lookup unavailable: {exc}")

    if biotools_res is not None:
        if biotools_res.homepage and biotools_res.homepage not in repo_urls:
            repo_urls.append(biotools_res.homepage)
        has_explicit_primary = any(p.is_primary for p in biotools_res.publications)
        for idx, pub in enumerate(biotools_res.publications):
            try:
                norm_doi = validate_doi(pub.doi)
            except ValueError:
                continue
            _add_candidate(
                "bio.tools",
                _CitationCandidate(
                    doi=norm_doi,
                    source="bio.tools",
                    identifier=biotools_res.biotools_id,
                    url=biotools_res.source_url,
                    retrieved_on=biotools_res.retrieved_on,
                    is_primary=(
                        pub.is_primary or (not has_explicit_primary and idx == 0)
                    ),
                ),
            )

    # Source 3: nf-core module metadata
    sources_tried += 1
    nfcore_res: NfCoreResult | None = None
    try:
        nfcore_res = resolve_nfcore(safe_name, http, allow_subcommand_lookup=False)
    except OfflineMissError:
        offline_misses += 1
    except UpstreamUnavailableError as exc:
        upstream_errors += 1
        warnings.append(f"nf-core metadata lookup unavailable: {exc}")

    if nfcore_res is not None:
        if nfcore_res.homepage and nfcore_res.homepage not in repo_urls:
            repo_urls.append(nfcore_res.homepage)
        if nfcore_res.doi:
            try:
                norm_doi = validate_doi(nfcore_res.doi)
                _add_candidate(
                    "nf-core-modules",
                    _CitationCandidate(
                        doi=norm_doi,
                        source="nf-core-modules",
                        identifier=safe_name.lower(),
                        url=nfcore_res.source_url,
                        retrieved_on=nfcore_res.retrieved_on,
                        is_primary=True,
                        inline_meta=nfcore_res.inline_metadata,
                    ),
                )
            except ValueError:
                pass

    # Source 4: Repository citation files (ONLY when sources 1-3 found nothing)
    if override is None and not candidates_by_source and repo_urls:
        sources_tried += 1
        repo_res: RepoCitationResult | None = None
        try:
            repo_res = resolve_repo_citation(repo_urls, http)
        except OfflineMissError:
            offline_misses += 1
        except UpstreamUnavailableError as exc:
            upstream_errors += 1
            warnings.append(f"Repository citation lookup unavailable: {exc}")

        if repo_res is not None:
            _add_candidate(
                repo_res.source,
                _CitationCandidate(
                    doi=repo_res.preferred_doi,
                    source=repo_res.source,
                    identifier=repo_res.identifier,
                    url=repo_res.source_url,
                    retrieved_on=repo_res.retrieved_on,
                    is_primary=True,
                    inline_meta=repo_res.inline_metadata,
                ),
            )
            for alt_doi in repo_res.alternate_dois:
                _add_candidate(
                    repo_res.source,
                    _CitationCandidate(
                        doi=alt_doi,
                        source=repo_res.source,
                        identifier=repo_res.identifier,
                        url=repo_res.source_url,
                        retrieved_on=repo_res.retrieved_on,
                        is_primary=False,
                    ),
                )

    # Check if nothing found across override + sources 1-4
    if override is None and not candidates_by_source:
        if offline_misses > 0 and offline_misses == sources_tried:
            raise MethodsmithError(
                code=ErrorCode.OFFLINE_CACHE_MISS,
                message=(
                    f"Offline cache miss while resolving citation for '{safe_name}'."
                ),
                hint=(
                    "Disable offline mode to query upstream sources, or add a "
                    "curated entry to data/overrides.yaml."
                ),
            )
        if upstream_errors > 0 and upstream_errors == sources_tried:
            raise MethodsmithError(
                code=ErrorCode.UPSTREAM_UNAVAILABLE,
                message=f"All citation metadata sources failed for '{safe_name}'.",
                hint="Retry later or use offline mode with cached data.",
            )
        raise MethodsmithError(
            code=ErrorCode.NOT_FOUND,
            message=f"No citation found for '{safe_name}'.",
            hint=(
                f"'{safe_name}' has been flagged for the gaps report "
                "(tools_without_citation). Verify the tool name or add a curated "
                "entry to data/overrides.yaml."
            ),
        )

    # Select preferred and alternate candidates + detect source disagreements
    preferred_cand, alternate_cands, overall_confidence = _select_citations(
        override=override,
        candidates_by_source=candidates_by_source,
        warnings=warnings,
    )

    try:
        preferred_record = _format_candidate_record(
            candidate=preferred_cand,
            role=CitationRole.PREFERRED,
            confidence=overall_confidence,
            style=norm_style,
            tool_name=safe_name,
            http=http,
            warnings=warnings,
        )
        alternate_records = [
            _format_candidate_record(
                candidate=alt,
                role=CitationRole.ALTERNATE,
                confidence=(
                    ConfidenceLevel.LOW
                    if overall_confidence == ConfidenceLevel.LOW
                    else ConfidenceLevel.MEDIUM
                ),
                style=norm_style,
                tool_name=safe_name,
                http=http,
                warnings=warnings,
            )
            for alt in alternate_cands
        ]
    except OfflineMissError as exc:
        raise MethodsmithError(
            code=ErrorCode.OFFLINE_CACHE_MISS,
            message=(
                f"Offline cache miss fetching Crossref metadata for '{safe_name}'."
            ),
            hint="Disable offline mode to cache Crossref metadata for this DOI.",
        ) from exc

    alt_count = len(alternate_records)
    alt_suffix = (
        f" and {alt_count} alternate citation{'s' if alt_count != 1 else ''}"
        if alt_count > 0
        else ""
    )
    summary = (
        f"Found 1 preferred citation{alt_suffix} for {safe_name} "
        f"({overall_confidence.value} confidence)."
    )

    return ToolResponse(
        summary=summary,
        data={
            "preferred": preferred_record.model_dump(mode="json"),
            "alternates": [rec.model_dump(mode="json") for rec in alternate_records],
        },
        warnings=warnings,
    )


def _select_citations(
    override: OverrideEntry | None,
    candidates_by_source: dict[str, list[_CitationCandidate]],
    warnings: list[str],
) -> tuple[_CitationCandidate, list[_CitationCandidate], ConfidenceLevel]:
    """Choose preferred citation, deduplicated alternates, and conflict confidence."""
    all_upstream: list[_CitationCandidate] = [
        cand for source_list in candidates_by_source.values() for cand in source_list
    ]

    if override is not None:
        pref_doi = validate_doi(override.doi)
        pref_cand = _CitationCandidate(
            doi=pref_doi,
            source="curated-override",
            identifier=override.tool,
            url="package://methodsmith/data/overrides.yaml",
            retrieved_on=override.reviewed_on,
            is_primary=True,
            inline_meta=override.to_bib_metadata(),
        )
        # Check if upstream primary DOIs disagree with the override DOI
        disagreeing_sources: list[str] = []
        for src_name, src_cands in candidates_by_source.items():
            primary_dois = {c.doi.lower() for c in src_cands if c.is_primary} or {
                c.doi.lower() for c in src_cands
            }
            if primary_dois and pref_doi.lower() not in primary_dois:
                disagreeing_sources.append(src_name)

        alternates = _dedupe_alternates(pref_doi, all_upstream)
        confidence = ConfidenceLevel.HIGH
        if disagreeing_sources:
            confidence = ConfidenceLevel.LOW
            warnings.append(
                f"Curated override DOI {pref_doi} disagrees with upstream "
                f"source(s): {', '.join(disagreeing_sources)}. Returning both."
            )
        return pref_cand, alternates, confidence

    # No override: evaluate agreement across upstream sources in priority order
    source_order = (
        "bioconda-recipe",
        "bio.tools",
        "nf-core-modules",
        "citation-cff",
        "repo-readme",
    )
    primary_sets: list[tuple[str, list[_CitationCandidate]]] = []
    for src in source_order:
        cands = candidates_by_source.get(src)
        if not cands:
            continue
        primaries = [c for c in cands if c.is_primary] or cands
        primary_sets.append((src, primaries))

    # Check cross-source disagreement
    conflict = False
    if len(primary_sets) >= 2:
        first_src, first_prims = primary_sets[0]
        first_dois = {c.doi.lower() for c in first_prims}
        for other_src, other_prims in primary_sets[1:]:
            other_dois = {c.doi.lower() for c in other_prims}
            if not (first_dois & other_dois):
                conflict = True
                warnings.append(
                    f"Citation conflict between {first_src} "
                    f"({', '.join(sorted(first_dois))}) and {other_src} "
                    f"({', '.join(sorted(other_dois))}). "
                    "Returning both with low confidence."
                )

    # Check intra-source ambiguity (e.g. multiple Primary DOIs in bio.tools or recipe)
    if not conflict and len(primary_sets) == 1 and len(primary_sets[0][1]) > 1:
        src_name, prims = primary_sets[0]
        conflict = True
        warnings.append(
            f"Multiple candidate citations found in {src_name} "
            f"({', '.join(c.doi for c in prims)}). Returning all with low confidence."
        )

    # Pick preferred candidate: prefer an agreed DOI across sources if no conflict
    preferred_cand: _CitationCandidate | None = None
    if not conflict and len(primary_sets) >= 2:
        common = set.intersection(
            *({c.doi.lower() for c in prims} for _, prims in primary_sets)
        )
        if common:
            for _, prims in primary_sets:
                for cand in prims:
                    if cand.doi.lower() in common:
                        preferred_cand = cand
                        break
                if preferred_cand is not None:
                    break

    if preferred_cand is None:
        preferred_cand = primary_sets[0][1][0]

    alternates = _dedupe_alternates(preferred_cand.doi, all_upstream)
    if conflict:
        confidence = ConfidenceLevel.LOW
    elif preferred_cand.source in {"repo-readme"} or (
        preferred_cand.source == "bio.tools" and not preferred_cand.is_primary
    ):
        confidence = ConfidenceLevel.MEDIUM
    else:
        confidence = ConfidenceLevel.HIGH

    return preferred_cand, alternates, confidence


def _dedupe_alternates(
    preferred_doi: str,
    candidates: list[_CitationCandidate],
) -> list[_CitationCandidate]:
    """Return unique alternate candidates excluding ``preferred_doi``."""
    seen: set[str] = {preferred_doi.lower()}
    alternates: list[_CitationCandidate] = []
    for cand in candidates:
        lowered = cand.doi.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        alternates.append(cand)
    return alternates
