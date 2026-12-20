import asyncio
import json

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from fl_studio_mcp.compact import create_compact_server
from fl_studio_mcp.server import mcp


def encoded_size(tools):
    data = [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in tools]
    return len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())


def test_compact_discovery_keeps_every_original_schema():
    async def check():
        async with Client(mcp) as full, Client(create_compact_server(mcp)) as small:
            normal = await full.list_tools()
            reduced = await small.list_tools()
            assert {t.name for t in reduced} == {"fl_find", "fl_run"}
            assert encoded_size(reduced) < encoded_size(normal) * 0.05
            assert {str(r.uri) for r in await small.list_resources()} == {
                str(r.uri) for r in await full.list_resources()
            }
            for tool in normal:
                schema = (await small.call_tool("fl_find", {"query": tool.name})).data
                assert schema["operation"] == tool.name
                assert schema["input_schema"] == tool.input_schema
                assert schema.get("output_schema") == tool.output_schema
            result = await small.call_tool("fl_find", {"query": "separate stems"})
            assert result.data["matches"][0]["operation"] == "fl_separate_stems"

    asyncio.run(check())


def test_dispatch_uses_the_original_tool_once_and_preserves_result():
    async def check():
        service = FastMCP("fixture")
        applied = []

        @service.tool()
        def fl_fixture(amount: int, dry_run: bool = True) -> dict:
            """Example guarded operation for preview versus a native write."""
            if not dry_run:
                applied.append(amount)
            return {"amount": amount, "dry_run": dry_run}

        async with Client(service) as direct, Client(create_compact_server(service)) as small:
            a = await direct.call_tool("fl_fixture", {"amount": 7})
            b = await small.call_tool(
                "fl_run", {"operation": "fl_fixture", "arguments": {"amount": 7}}
            )
            assert a.data == b.data and a.content == b.content
            assert applied == []
            with pytest.raises(ToolError):
                await small.call_tool("fl_run", {"operation": "fl_fixture", "arguments": {}})
            with pytest.raises(ToolError):
                await small.call_tool("fl_run", {"operation": "fl_run"})
            with pytest.raises(ToolError):
                await small.call_tool("fl_fixture", {"amount": 7})
            assert applied == []
            await small.call_tool(
                "fl_run", {"operation": "fl_fixture", "arguments": {"amount": 7, "dry_run": False}}
            )
            assert applied == [7]

    asyncio.run(check())
