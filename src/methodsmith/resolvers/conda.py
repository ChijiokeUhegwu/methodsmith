"""Resolver for Bioconda and conda-forge metadata (Anaconda.org & recipe meta.yaml)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import yaml
from pydantic import BaseModel, Field

from methodsmith.resolvers._http import (
    CachedHttpClient,
    url_quote_segment,
    validate_tool_identifier,
)

_SET_VAR_RE = re.compile(
    r"^\s*\{%-?\s*set\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*['\"]([^'\"]*)['\"]\s*-?%\}"
)
_MUSTACHE_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)(?:\|(lower|upper))?\s*\}\}")
_ANY_JINJA_EXPR_RE = re.compile(r"\{\{.*?\}\}")
_ANY_JINJA_STMT_RE = re.compile(r"^\s*\{%.*?%\}\s*$")
_SELECTOR_COMMENT_RE = re.compile(r"\s+#\s*\[[^\]]+\]\s*$")


class CondaMetadataResult(BaseModel):
    """Metadata resolved from Anaconda.org and/or Bioconda recipe ``meta.yaml``.

    Attributes:
        canonical_name: Package name from conda metadata.
        homepage: Upstream project homepage URL.
        licence: Software licence string if present.
        biotools_id: Extracted ``biotools:<id>`` identifier if present.
        dois: Extracted ``doi:<doi>`` identifiers from ``extra.identifiers``.
        repo_urls: Candidate GitHub/source URLs (``home``, ``dev_url``,
            ``source_git_url``) for fallback repository citation lookup.
        channel: Channel where the package was matched (``bioconda`` or
            ``conda-forge``).
        matched_via: Provenance label (``conda-recipe-metadata`` or
            ``anaconda-api``).
        source_url: Endpoint URL that provided the record.
        retrieved_on: UTC date when the metadata was retrieved.
    """

    canonical_name: str | None = None
    homepage: str | None = None
    licence: str | None = None
    biotools_id: str | None = None
    dois: list[str] = Field(default_factory=list)
    repo_urls: list[str] = Field(default_factory=list)
    channel: str
    matched_via: str
    source_url: str
    retrieved_on: date


def parse_bioconda_meta_yaml_static(raw_yaml: str) -> dict[str, Any]:
    """Statically extract ``about`` and ``extra`` metadata from Bioconda ``meta.yaml``.

    Never executes Jinja2 templates or Python code. Resolves simple literal
    ``{% set var = "..." %}`` definitions and ``{{ var }}`` / ``|lower`` /
    ``|upper`` substitutions before calling ``yaml.safe_load``.

    Args:
        raw_yaml: Raw text of a Bioconda recipe ``meta.yaml``.

    Returns:
        Dictionary containing ``home``, ``license``, ``dev_url``,
        ``biotools_id``, and ``dois`` keys when found.
    """
    variables: dict[str, str] = {}
    cleaned_lines: list[str] = []

    for line in raw_yaml.splitlines():
        set_match = _SET_VAR_RE.match(line)
        if set_match:
            variables[set_match.group(1)] = set_match.group(2)
            continue
        if _ANY_JINJA_STMT_RE.match(line):
            continue

        def _sub_var(match: re.Match[str]) -> str:
            var_name = match.group(1)
            flt = match.group(2)
            val = variables.get(var_name, "")
            if flt == "lower":
                return val.lower()
            if flt == "upper":
                return val.upper()
            return val

        resolved = _MUSTACHE_RE.sub(_sub_var, line)
        resolved = _ANY_JINJA_EXPR_RE.sub("_jinja_", resolved)
        resolved = _SELECTOR_COMMENT_RE.sub("", resolved)
        cleaned_lines.append(resolved)

    cleaned_text = "\n".join(cleaned_lines)
    parsed: Any = None
    try:
        parsed = yaml.safe_load(cleaned_text)
    except yaml.YAMLError:
        parsed = None

    result: dict[str, Any] = {
        "home": None,
        "license": None,
        "dev_url": None,
        "biotools_id": None,
        "dois": [],
    }

    if isinstance(parsed, dict):
        about = parsed.get("about")
        if isinstance(about, dict):
            if isinstance(about.get("home"), str) and about["home"].strip():
                result["home"] = about["home"].strip()
            if isinstance(about.get("license"), str) and about["license"].strip():
                result["license"] = about["license"].strip()
            if isinstance(about.get("dev_url"), str) and about["dev_url"].strip():
                result["dev_url"] = about["dev_url"].strip()

        extra = parsed.get("extra")
        if isinstance(extra, dict):
            identifiers = extra.get("identifiers")
            if isinstance(identifiers, list):
                _extract_identifiers_list(identifiers, result)
        return result

    # Fallback line-level extraction for recipes with Jinja blocks breaking YAML
    in_identifiers = False
    for line in cleaned_lines:
        stripped = line.strip()
        if stripped.startswith("identifiers:"):
            in_identifiers = True
            continue
        if in_identifiers:
            if stripped.startswith("- "):
                _extract_identifiers_list([stripped[2:].strip()], result)
            elif stripped and not stripped.startswith("#"):
                in_identifiers = False
    return result


def _extract_identifiers_list(identifiers: list[Any], out: dict[str, Any]) -> None:
    """Populate ``biotools_id`` and ``dois`` from a list of identifier strings."""
    for item in identifiers:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        lowered = cleaned.lower()
        if lowered.startswith("biotools:") and not out["biotools_id"]:
            ident = cleaned.split(":", 1)[1].strip()
            if ident and "_jinja_" not in ident:
                out["biotools_id"] = ident
        elif lowered.startswith("doi:"):
            doi_val = cleaned.split(":", 1)[1].strip()
            if doi_val and "_jinja_" not in doi_val and doi_val not in out["dois"]:
                out["dois"].append(doi_val)


def resolve_conda_metadata(
    name: str,
    ecosystem: str | None,
    http: CachedHttpClient,
) -> CondaMetadataResult | None:
    """Resolve package and recipe identifier metadata from Bioconda / conda-forge.

    Args:
        name: Tool or package name.
        ecosystem: Optional ecosystem hint (``conda``, ``bioconda``,
            ``conda-forge``, etc.).
        http: Cached HTTP client instance.

    Returns:
        ``CondaMetadataResult`` if found on Anaconda.org or Bioconda recipes,
        otherwise ``None``.
    """
    safe_name = validate_tool_identifier(name)
    encoded = url_quote_segment(safe_name)
    lower_name = safe_name.lower()
    encoded_lower = url_quote_segment(lower_name)

    channels = (
        ["conda-forge", "bioconda"]
        if ecosystem == "conda-forge"
        else ["bioconda", "conda-forge"]
    )

    api_data: dict[str, Any] | None = None
    matched_channel: str | None = None
    api_url = ""
    api_retrieved: date | None = None

    for channel in channels:
        url = f"https://api.anaconda.org/package/{channel}/{encoded_lower}"
        entry = http.fetch_json("anaconda", f"{channel}/{lower_name}", url)
        if entry is not None and isinstance(entry.payload, dict):
            api_data = entry.payload
            matched_channel = channel
            api_url = url
            api_retrieved = entry.retrieved_on
            break

    # Fetch Bioconda recipe meta.yaml for extra.identifiers (DOIs & biotools ID)
    recipe_data: dict[str, Any] | None = None
    recipe_url = (
        "https://raw.githubusercontent.com/bioconda/bioconda-recipes/"
        f"master/recipes/{encoded_lower}/meta.yaml"
    )
    recipe_retrieved: date | None = None
    if ecosystem != "conda-forge":
        recipe_entry = http.fetch_text("bioconda_meta", lower_name, recipe_url)
        if recipe_entry is not None and isinstance(recipe_entry.payload, str):
            recipe_data = parse_bioconda_meta_yaml_static(recipe_entry.payload)
            recipe_retrieved = recipe_entry.retrieved_on

    if api_data is None and recipe_data is None:
        return None

    homepage: str | None = None
    licence: str | None = None
    canonical_name: str | None = safe_name
    repo_urls: list[str] = []

    if api_data is not None:
        if isinstance(api_data.get("name"), str) and api_data["name"].strip():
            canonical_name = api_data["name"].strip()
        if isinstance(api_data.get("home"), str) and api_data["home"].strip():
            homepage = api_data["home"].strip()
            repo_urls.append(homepage)
        if isinstance(api_data.get("license"), str) and api_data["license"].strip():
            licence = api_data["license"].strip()
        for key in ("dev_url", "source_git_url", "doc_url"):
            val = api_data.get(key)
            if isinstance(val, str) and val.strip() and val.strip() not in repo_urls:
                repo_urls.append(val.strip())

    biotools_id: str | None = None
    dois: list[str] = []
    if recipe_data is not None:
        if not homepage and isinstance(recipe_data.get("home"), str):
            homepage = recipe_data["home"]
        if homepage and homepage not in repo_urls:
            repo_urls.append(homepage)
        if not licence and isinstance(recipe_data.get("license"), str):
            licence = recipe_data["license"]
        if isinstance(recipe_data.get("dev_url"), str):
            dev_url = recipe_data["dev_url"]
            if dev_url not in repo_urls:
                repo_urls.append(dev_url)
        if isinstance(recipe_data.get("biotools_id"), str):
            biotools_id = recipe_data["biotools_id"]
        dois = list(recipe_data.get("dois", []))

    retrieved_on = recipe_retrieved or api_retrieved
    assert retrieved_on is not None
    primary_url = recipe_url if recipe_data is not None else api_url
    matched_via = "conda-recipe-metadata" if recipe_data is not None else "anaconda-api"
    if matched_channel is None:
        matched_channel = "bioconda"
    if not encoded:  # pragma: no cover - defensive
        pass

    return CondaMetadataResult(
        canonical_name=canonical_name,
        homepage=homepage,
        licence=licence,
        biotools_id=biotools_id,
        dois=dois,
        repo_urls=repo_urls,
        channel=matched_channel,
        matched_via=matched_via,
        source_url=primary_url,
        retrieved_on=retrieved_on,
    )
