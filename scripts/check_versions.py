"""Verify that the Git release tag, pyproject.toml, and server.json versions match."""

from __future__ import annotations

import json
import os
import tomllib


def main() -> None:
    """Exit non-zero when release tag, pyproject.toml, and server.json disagree."""
    tag = os.environ["GITHUB_REF_NAME"].removeprefix("v")
    with open("pyproject.toml", "rb") as f:
        pyproject_version = tomllib.load(f)["project"]["version"]
    with open("server.json", encoding="utf-8") as f:
        server = json.load(f)

    versions = {
        "tag": tag,
        "pyproject": pyproject_version,
        "server.json": server["version"],
        "server.json package": server["packages"][0]["version"],
    }
    if len(set(versions.values())) != 1:
        raise SystemExit(f"Version mismatch: {versions}")
    print("All versions agree:", tag)


if __name__ == "__main__":
    main()
