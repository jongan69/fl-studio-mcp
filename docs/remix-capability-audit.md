# FL Studio remix capability audit

Compared the Karl-Andres-derived production bridge with two MIT-licensed
implementations. Source and docs were reviewed; upstream installers and plugins
were not executed. Features are not a cross-machine reliability or audio-quality rank.

| Workflow | Our workbench | Origami FL Studio Agent | Geezoria FLStudioMCP |
| --- | --- | --- | --- |
| Source audio | Local pinned Spleeter and Hybrid Demucs; exact-frame stem kit; ground-truth scoring, comparison of original/removal/replacement, reviewable pitch draft. | Local four-stem inference and loop preparation. Published split-quality fixture was synthetic. | Demucs or distinct DSP fallback; offline remix project builder. |
| Playlist | Preview and persist moves/relinks on supported saved Audio Clips. Single-clip insertion is qualified with a matching local donor; arbitrary live insertions are not. | Native Bridge can add at the selected bar; arbitrary moves/removals aren't equivalent to add. | Copy-on-write pattern arrangement; separate builder creates Audio Clip channels. |
| Instruments and edits | Guarded drum and plugin writes; 26 genre profiles, role-mixed multitrack MIDI, reviewed source-note export, original bass/saw/texture previews; no arbitrary plugin loader. | Native targeted note writes and stock preset/sample loading; not arbitrary VST support. | Offline FLP builder and preset grafting, with FL-version assumptions. |
| Recovery | Byte-copy checkpoints, copy-only FLP edits, session-bound previews and explicit readback/rollback status. No general live undo guarantee. | Draft and undo operations; not all topology edits revert. | Preview-first transactions, version history, diff, and rollback. |
| Render | Native macOS WAV render verified on a saved scratch project; manual split render verified. Offline audio QC and no-clobber media output; not blanket native support. | Live rendering captures playback; separate isolated CLI export. | Saved-project CLI export; that path cannot split mixer tracks. |

## Code reviewed

- Origami: [coverage map](https://github.com/origami-research/fl-studio-agent/blob/main/docs/24-coverage-map.md), [stem inference](https://github.com/origami-research/fl-studio-agent/blob/main/mcp-server/src/fl_mcp/stem_model.py), [MIDI pairing](https://github.com/origami-research/fl-studio-agent/blob/main/mcp-server/src/fl_mcp/fl/install.py), [third-party notices](https://github.com/origami-research/fl-studio-agent/blob/main/NOTICE.md).
- Geezoria revision `49266ad94243da0582beb0525aa41af6de7acfb9`:
  [transactions](https://github.com/geezoria/FLStudioMCP/tree/49266ad94243da0582beb0525aa41af6de7acfb9/src/fl_studio_mcp/flp_transaction),
  [Playlist writer](https://github.com/geezoria/FLStudioMCP/blob/49266ad94243da0582beb0525aa41af6de7acfb9/src/fl_studio_mcp/flp_writer.py),
  [CLI render](https://github.com/geezoria/FLStudioMCP/blob/49266ad94243da0582beb0525aa41af6de7acfb9/src/fl_studio_mcp/fl_render.py).

## Acceptance gates for remaining work

1. Separators are pinned locally. Qualify several authorized recordings with
   overlap stitching, cancellation, complete durations and listening for bleed;
   do not generalize from the authored fixture matrix.
2. Write real Audio Clips in a new project on a pinned licensed FL build; prove
   the expected bar offsets before and after reopen, plus intact sample links.
   Also compare the source, a native bounce and a reopened bounce for pitch,
   envelope and unintended stretching. Don't infer this from a manifest.
3. Render the same scratch session, including tails, and verify length, silence,
   audible phrase alignment, and mix/stem reconstruction where applicable.
4. Compare the same eight-bar exercise across all three systems for time to
   usable edit, incorrect writes, reopen accuracy, and recovery. No superiority
   claim based on tool count or synthetic fixtures.

The Playlist event-storage framing was adapted from Geezoria’s FLP parser at the
revision above; see [the retained MIT notice](third-party/geezoria-FLStudioMCP-MIT.txt).
No upstream audio, model weights or FL stock assets ship here. The repair applies the researched controller
assignment convention to our existing script. The CLI wrapper follows [Image-Line’s command-line export documentation](https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/fformats_save_export.htm).


## Architecture decision

Keep the auditable MIDI mailbox for documented controls. Do not add a generic
"execute code" tool or treat a return value as a confirmed on-disk edit. The
guarded grid operation demonstrates the mutation contract: preview, bind to a
project session and verified current state, apply a bounded write, reread, and
report verified rollback or uncertain outcome rather than automatically retrying.
An app restart, controller reload, or project load invalidates the preview.

Move saved-project operations behind copy-only checkpoints and verified reads.
Keep native rendering and stem analysis separate from the interactive controller.
A future native Playlist adapter should expose narrowly typed clip operations with
actual target and offset receipts, not grow the legacy transport. A project
reopen/readback on the pinned FL version is the acceptance criterion for those
new persistence operations.

Live smoke on macOS FL Studio 2026, scripting API 45: connected through configured
MCP; read the blank project's five channels, round-tripped tempo 130→126→130,
then previewed a four-step kick grid, rejected a stale session and restored the
four steps to off with native readback. The original song library was not opened
for writing. These checks do not qualify automatic clip placement or native render.
