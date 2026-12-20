# FL Studio MCP: production workbench

Use a local MCP client to inspect an FL Studio session, make bounded edits, and
prepare or compare audio. This community project is not made or endorsed by
Image-Line. It is based on [Karl-Andres’s FL Studio MCP](https://github.com/karl-andres/fl-studio-mcp).

**Start here:** [Install and test the live bridge](PRODUCTION.md) ·
[Remix and Playlist workflows](PRODUCTION.md#remix-workbench) ·
[Sound-design audition](docs/sound-design-workflow.md) ·
[Capability audit and gaps](docs/remix-capability-audit.md) ·
[Compact MCP setup](docs/compact-tools.md) ·
[Genre and hybrid planning](docs/genre-role-blend.md)

## What works

| Task | What the workbench does |
| --- | --- |
| Check FL Studio | Reads live transport, tempo, patterns, channels and mixer state over a dedicated local MIDI port. |
| Shape a groove | Controls existing FL patterns and channels. Guarded first-bar drum edits preview, bind to the current project, read back and refuse stale steps. |
| Back up an edit | Copies a saved FLP without overwriting it. It does not capture unsaved changes, plugin binaries or external media. |
| Move audio on the Playlist | Previews a same-track move of an existing Audio Clip and writes a sibling FLP. FL Studio 26.1.7.5421, fixed 4/4, ungrouped clips only. Verified on a native Mac save/reopen. |
| Replace a saved audio source | [Preview and relink](docs/saved-audio-relink.md) a single existing clip to a matching PCM WAV without changing its position, on supported FL 26.1.7 projects. |
| Prepare a remix | Makes exact-frame WAV stems from pre-separated input at a verified tempo and generates a track/bar import plan. Tests stem reconstruction and measures mix differences. |
| Separate local audio | [Optional four-stem adapter](docs/local-stem-separation.md), tested with a real CPU model on a synthetic input. Requires separately provisioned model files. |
| Try sound-design variations | Renders equal-length dry, ring-mod and convolution-blend WAVs with stage and audition-gain receipts. This is offline, not an editable FL plugin chain. |

**Not yet qualified:** automatic new Audio Clip import, stem-isolation quality across real songs,
arbitrary plugin or preset loading, persistent automated automation lanes,
and one-click native export on a real scratch project. Existing parameter
controls are not a claim that every VST behaves identically.

## Quick setup

1. Install the Python environment with `uv sync --group dev`. Make FFmpeg and
   FFprobe available if you want audio tools.
2. Install our scripts with `uv run python scripts/install_production.py`.
   If FL uses a separate drive, use the custom Settings instructions in the
   [production guide](PRODUCTION.md#macos-with-fl-user-data-on-another-drive).
3. In FL Studio, assign the **FL Studio MCP Controller** to a dedicated virtual
   MIDI input. On macOS, use an IAC port named `FLStudioMCP`.
4. Register the installed `fl-studio-mcp` executable as a local stdio MCP server
   in your client. In Codex, on macOS:
   `codex mcp add fl-studio -- /absolute/path/to/checkout/.venv/bin/fl-studio-mcp`
5. Open an empty FL project. Ask the client to run `fl_connection_status`
   and `fl_get_tempo`. An open MIDI port alone does not prove FL is responding.

Example: “Inspect this saved scratch FLP. Preview moving audio clip 3 to bar 9.
Show me its current track and tick before you create a new copy.”

## Verification and contributions

[How to contribute](CONTRIBUTING.md) · [MIT license](LICENSE) ·
[Third-party notices](docs/third-party)

A changed file, a plugin acknowledgement, and a sound you can hear are three
different pieces of evidence. Tests and docs state which one is verified.
