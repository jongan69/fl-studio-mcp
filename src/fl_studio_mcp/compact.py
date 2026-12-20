"""Compact MCP discovery and dispatch without reimplementing FL operations."""

from __future__ import annotations

import re
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.transforms import Transform
from fastmcp.tools.base import Tool, ToolResult
from mcp.types import ToolAnnotations

_ROUTES = frozenset({"fl_find", "fl_run"})


class _CompactDiscovery(Transform):
    """Hide mounted tools from discovery/this interface, not from their source registry."""

    async def list_tools(self, tools):
        return [tool for tool in tools if tool.name in _ROUTES]

    async def get_tool(self, name, call_next, *, version=None):
        if name not in _ROUTES:
            return None
        return await call_next(name, version=version)


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def _describe(tool: Tool) -> dict[str, Any]:
    result = {
        "operation": tool.name,
        "description": tool.description or "",
        "input_schema": tool.parameters,
    }
    if tool.output_schema is not None:
        result["output_schema"] = tool.output_schema
    if tool.annotations is not None:
        result["annotations"] = tool.annotations.model_dump(exclude_none=True)
    return result


def create_compact_server(full: FastMCP) -> FastMCP:
    """Expose two tools for the same registry and results, keeping existing resources."""
    compact = FastMCP(
        "fl-studio-mcp",
        instructions=(
            'Use fl_find with words like "tempo", "stem", or "plugin preset". '
            "Use an exact operation name to see its original arguments and limits. "
            "Then call fl_run with that name and arguments. "
            "Prefer preview for edits; do not retry an unconfirmed write."
        ),
    )
    compact.mount(full)
    compact.add_transform(_CompactDiscovery())

    async def registered(name: str) -> Tool:
        if not re.fullmatch(r"fl_[a-z0-9_]{1,100}", name) or name in _ROUTES:
            raise ValueError("Use the exact FL operation name returned by fl_find")
        tool = await full.get_tool(name)
        if tool is None:
            raise ValueError("Unknown FL operation; discover it with fl_find")
        return tool

    @compact.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def fl_find(query: str, limit: int = 8) -> dict:
        """Search by task, or get the full original schema by exact operation name."""
        query = query.strip().casefold()
        if not query or len(query) > 160 or not 1 <= limit <= 12:
            raise ValueError("Use a 1–160 character query and a limit of 1–12")
        tools = [t for t in await full.list_tools() if t.name.startswith("fl_")]
        matches = [t for t in tools if t.name.casefold() == query]
        if matches:
            return _describe(matches[0])
        wanted = _tokens(query) - {"fl", "studio", "the", "a", "an", "and", "for", "to"}
        scored = []
        for tool in tools:
            name = _tokens(tool.name) - {"fl"}
            text = _tokens(tool.description or "")
            score = 6 * len(wanted & name) + len(wanted & text)
            if wanted and wanted <= name:
                score += 4
            if score:
                summary = next(iter((tool.description or "").splitlines()), "")
                scored.append((score, tool.name, summary[:150]))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return {
            "matches": [
                {"operation": name, "summary": summary} for _, name, summary in scored[:limit]
            ],
            "total_matches": len(scored),
        }

    @compact.tool()
    async def fl_run(operation: str, arguments: dict[str, Any] | None = None) -> ToolResult:
        """Run an exact registered operation using its original validation and results."""
        tool = await registered(operation)
        return await full.call_tool(tool.name, arguments or {})

    return compact
