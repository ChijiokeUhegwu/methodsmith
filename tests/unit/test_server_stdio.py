"""MCP server and stdio transport tests for M1 and M2."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from methodsmith.server import mcp


def _extract_json_payload(result: Any) -> dict[str, Any]:
    """Extract JSON dict from a FastMCP or MCP tool call result."""
    if getattr(result, "structured_content", None) is not None:
        return dict(result.structured_content)
    if getattr(result, "structuredContent", None) is not None:
        return dict(result.structuredContent)
    text_block = result.content[0].text
    parsed: dict[str, Any] = json.loads(text_block)
    return parsed


@pytest.mark.asyncio
async def test_mcp_in_memory_tools_m1_and_m2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-memory FastMCP client lists and executes M1 and M2 tools offline."""
    monkeypatch.setenv("METHODSMITH_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("METHODSMITH_OFFLINE", "1")

    async with Client(mcp) as client:
        tools = await client.list_tools()
        assert [t.name for t in tools] == [
            "parse_environment",
            "resolve_tool",
            "get_citation",
            "detect_databases",
            "generate_methods",
            "export_report",
            "check_methods_text",
        ]

        ok_res = await client.call_tool(
            "parse_environment",
            {
                "content": "dependencies:\n  - exampletool=1.2.3\n  - anothertool\n",
                "format": "conda",
            },
        )
        ok_data = _extract_json_payload(ok_res)
        assert ok_data["summary"] == (
            "Parsed 2 tools from a conda environment. 1 is unpinned."
        )
        assert ok_data["data"]["detected_format"] == "conda"
        assert len(ok_data["data"]["tools"]) == 2
        assert ok_data["warnings"] == ["anothertool has no version specified."]

        err_res = await client.call_tool(
            "parse_environment",
            {"content": "random unsupported text"},
        )
        err_data = _extract_json_payload(err_res)
        assert err_data["error"]["code"] == "UNSUPPORTED_FORMAT"
        assert "hint" in err_data["error"]

        cont_res = await client.call_tool(
            "parse_environment",
            {"content": "quay.io/biocontainers/fastqc:0.12.1--hdfd78af_0\n"},
        )
        cont_data = _extract_json_payload(cont_res)
        assert cont_data["data"]["detected_format"] == "containers"
        assert cont_data["data"]["tools"][0]["name"] == "fastqc"
        assert cont_data["data"]["tools"][0]["version"] == "0.12.1"

        res_tool = await client.call_tool("resolve_tool", {"name": "samtools"})
        res_payload = _extract_json_payload(res_tool)
        assert res_payload["data"]["biotools_id"] == "samtools"
        assert res_payload["data"]["matched_via"] == "curated-override"

        cit_tool = await client.call_tool(
            "get_citation",
            {"tool": "samtools", "style": "bibtex"},
        )
        cit_payload = _extract_json_payload(cit_tool)
        assert cit_payload["data"]["preferred"]["doi"] == "10.1093/gigascience/giab008"
        assert (
            cit_payload["data"]["preferred"]["provenance"]["source"]
            == "curated-override"
        )

        miss_tool = await client.call_tool("get_citation", {"tool": "fastqc"})
        miss_payload = _extract_json_payload(miss_tool)
        assert miss_payload["error"]["code"] == "OFFLINE_CACHE_MISS"

        db_res = await client.call_tool(
            "detect_databases",
            {"content": "params.kraken2_db = '/data/dbs/k2_standard_20240112'\n"},
        )
        db_payload = _extract_json_payload(db_res)
        assert db_payload["data"]["databases"][0]["name"] == "Kraken2"
        assert db_payload["data"]["databases"][0]["version"] == "20240112"

        inv = {
            "tools": [
                {
                    "name": "samtools",
                    "version": "1.19.2",
                    "pinned": True,
                    "source": "bioconda",
                }
            ],
            "databases": db_payload["data"]["databases"],
            "citations": [
                {
                    **cit_payload["data"]["preferred"],
                    "tool": "samtools",
                }
            ],
        }
        gen_res = await client.call_tool("generate_methods", {"inventory": inv})
        gen_payload = _extract_json_payload(gen_res)
        assert "samtools v1.19.2 [danecek2021]" in gen_payload["data"]["paragraph"]

        exp_res = await client.call_tool(
            "export_report", {"inventory": inv, "format": "json"}
        )
        exp_payload = _extract_json_payload(exp_res)
        assert exp_payload["data"]["files"][0]["name"] == "inventory_report.json"

        chk_res = await client.call_tool(
            "check_methods_text",
            {"text": gen_payload["data"]["paragraph"], "inventory": inv},
        )
        chk_payload = _extract_json_payload(chk_res)
        assert chk_payload["data"]["missing_tools"] == []
        assert chk_payload["data"]["uncited_tools"] == []


@pytest.mark.asyncio
async def test_mcp_stdio_transport_smoke() -> None:
    """Server starts over stdio transport and serves registered tools."""
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "methodsmith.server"],
    )
    async with (
        stdio_client(server_params) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        listed = await session.list_tools()
        assert [tool.name for tool in listed.tools] == [
            "parse_environment",
            "resolve_tool",
            "get_citation",
            "detect_databases",
            "generate_methods",
            "export_report",
            "check_methods_text",
        ]

        result = await session.call_tool(
            "parse_environment",
            {"content": "dependencies:\n  - samtools=1.19.2\n"},
        )
        payload = _extract_json_payload(result)
        assert payload["summary"] == "Parsed 1 tool from a conda environment."
        assert payload["data"]["tools"][0]["name"] == "samtools"
        assert payload["data"]["tools"][0]["pinned"] is True
