# Spend prompt space on the track, not on the tool catalog

Set `FL_MCP_TOOL_MODE=compact` in the MCP server environment and reconnect
the client to re-read its tool list. Use this with the repo's locked FastMCP
environment. Default `full` preserves clients that want one typed tool per
operation. Both modes run the same underlying tools and safeguards.

1. **Find:** `fl_find({"query":"separate stems"})` returns a short ranked list.
2. **Read the exact operation:** `fl_find({"query":"fl_separate_stems"})` returns
   its original description, input schema, output schema and any annotations.
   Reuse the schema for repeat calls within the same server version.
3. **Run:** `fl_run({"operation":"fl_separate_stems","arguments":{...}})` calls
   precisely that registered tool. The original argument validation and output
   are used. Confirmation, preview defaults, and write checks still apply.
   Never blindly repeat an unverified write.

Compact mode doesn't add a shell, an arbitrary code runner or a generic MIDI
route. It only accepts exact known operations. Read `fl://status` and
`fl://project` in either mode. To expose all legacy names as direct MCP tools
again, set the mode to `full` and reconnect.

## Measured discovery cost

On the 88-operation build before this change, minified JSON serialized from
actual MCP discovery measured:

| Initial tool list | UTF-8 bytes | o200k_base tokens |
| --- | ---: | ---: |
| Full, 88 advertised tools | 50,172 | 11,647 |
| Compact, two advertised tools | 832 | 190 |

That is **98.4% fewer tokens for initial tool discovery**, not a prediction of
overall task cost. In one stem-separation path the search result cost 92 tokens
and the exact schema 120 more, for 402 total discovery tokens. Actual tool
calls and results, which are not included, depend on the job. Search and
schema discovery add a round trip when the operation is not already known.
The full-mode alternative remains valuable for clients that eagerly exercise
many unrelated operations in a single request.

Reproduce: `uv run --with tiktoken==0.12.0 python scripts/measure_tool_catalog.py`.
The tokenizer is a measurement dependency only, not required by the server.
