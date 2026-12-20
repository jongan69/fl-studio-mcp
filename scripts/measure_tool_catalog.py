"""Measure MCP list-tools payloads without connecting to FL Studio."""

import asyncio
import json

import tiktoken
from fastmcp import Client

from fl_studio_mcp.compact import create_compact_server
from fl_studio_mcp.server import mcp


async def main() -> None:
    tokenizer = tiktoken.get_encoding("o200k_base")

    def measure(name, obj):
        serialized = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        print(name, len(serialized.encode()), len(tokenizer.encode(serialized)))

    async with Client(mcp) as full, Client(create_compact_server(mcp)) as compact:
        print("case utf8_bytes o200k_base_tokens")
        for name, client in (("full", full), ("compact", compact)):
            schema = [
                t.model_dump(mode="json", by_alias=True, exclude_none=True)
                for t in await client.list_tools()
            ]
            measure(name, schema)
        search = await compact.call_tool("fl_find", {"query": "separate stems"})
        exact = await compact.call_tool("fl_find", {"query": "fl_separate_stems"})
        measure("example_search", search.data)
        measure("example_exact_schema", exact.data)


if __name__ == "__main__":
    asyncio.run(main())
