# FL Studio MCP: production workbench

Use a local MCP client to inspect an FL Studio session, make bounded edits, and
prepare or compare audio. This community project is not made or endorsed by
Image-Line. It is based on [Karl-Andres’s FL Studio MCP](https://github.com/karl-andres/fl-studio-mcp).

**Start here:** [Install and test the live bridge](PRODUCTION.md) ·
[Remix and Playlist workflows](PRODUCTION.md#remix-workbench) ·
[Sound-design audition](docs/sound-design-workflow.md) ·
[Capability audit and gaps](docs/remix-capability-audit.md) ·
[Compact MCP setup](docs/compact-tools.md) ·
[Genre and hybrid planning](docs/genre-role-blend.md) ·
[Native API qualification](docs/native-api-qualification.md) ·
[External-drive media outputs](PRODUCTION.md#generated-media-on-external-drives)

## What works

| Task | What the workbench does |
| --- | --- |
| Check FL Studio | Reads live transport, tempo, patterns, channels and mixer state over a dedicated local MIDI port. |
| Shape a groove | Controls existing FL patterns and channels. Guarded first-bar drum edits preview, bind to the current project, read back and refuse stale steps. |
| Back up an edit | Copies a saved FLP without overwriting it. It does not capture unsaved changes, plugin binaries or external media. |
| Check a saved arrangement | Lists saved clip positions and flags populated MIDI patterns not yet placed in the Playlist. Recognizes the observed initial 4/4 import marker for inspection only. |
| Move audio on the Playlist | Previews a same-track move of an existing Audio Clip and writes a sibling FLP. FL Studio 26.1.7.5421, fixed 4/4, ungrouped clips only. Verified on a native Mac save/reopen. |
| Insert audio in a saved copy | [Matching local donor workflow](docs/saved-audio-relink.md#insert-a-new-clip-in-a-compatible-saved-copy), with single or 2–8 ordered placements. A native three-placement resave and waveform passed. Limited to compatible saved projects and exact matching PCM geometry. |
| Replace a saved audio source | [Preview and relink](docs/saved-audio-relink.md) a single existing clip to a matching PCM WAV without changing its position, on supported FL 26.1.7 projects. |
| Prepare a remix | Makes exact-frame WAV stems from pre-separated input at a verified tempo and generates a track/bar import plan. Tests stem reconstruction and measures mix differences. |
| Separate local audio | [Optional Spleeter and standard/fine-tuned Hybrid Demucs](docs/local-stem-separation.md) extract four stems locally. [A local benchmark](docs/local-stem-separation.md#run-a-multi-fixture-benchmark) compares isolation against known parts, not just reconstruction. Selected roles still need listening checks. |
| Draft and review stem notes | [Optional local note candidates](docs/local-stem-separation.md#reviewable-note-candidates); export the reviewed part as MIDI without moving its timing or changing the source. |
| Compare a replacement in context | Creates original, removal-only and replacement versions from aligned WAVs; optionally exports measured, level-matched listening WAVs without changing the raw previews. Does not infer that the replacement plays the right notes. |
| Write an editable genre sketch | [26 production profiles](docs/genre-role-blend.md), role-based blends, multitrack MIDI, explicit chords, smooth inversions and a separate lead. Optional 8–128 bar sectional drafts can be exported as separate note-exact MIDI files with Playlist bar positions. Native placement is separate. |
| Route a parallel FX return | [Preview a native mixer send](docs/native-api-qualification.md#parallel-send-control) with exact level and unchanged direct Master paths. Save/reopen and split-track signal verified on Mac. |
| Verify a native convolution return | [Preloaded Fruity Convolver](docs/native-api-qualification.md#preloaded-convolution-return) and a guarded parallel send; native splits prove unchanged dry, isolated tail, and a summed master. |
| Blend a loaded mixer effect | Lists loaded insert effects and [changes one exact slot mix](docs/native-api-qualification.md#effect-slot-mix) with settled readback. Verified after reopening a scratch FLP. |
| Verify a native same-note bass resynthesis | [Saved note-transfer check](docs/sound-design-workflow.md#verify-a-native-same-note-replacement) and split render proof for a centered sub and editable detuned saw pair. Instrument loading was manual. |
| Verify external-audio ring modulation | [Split-render sideband and silence checks](docs/sound-design-workflow.md#native-external-audio-ring-modulation) on a manually configured native scratch project. Does not assign plugin inputs. |
| Relink a custom Convolver impulse | [Narrow saved-copy IR relink](docs/sound-design-workflow.md#a-qualified-saved-convolver-impulse-relink) and A/B dry-null verification. Native saved/reopened audio passed on the qualified macOS scratch state. Not an arbitrary plugin loader. |
| Edit an existing Playlist automation endpoint | [Writes one endpoint into a new saved FLP](docs/sound-design-workflow.md#native-playlist-automation) without changing its linked control. Verified with a native mixer-volume render. |
| Edit a loaded native patch | Search exposed controls; preview exact changes, commit and verify readback. Verified 3x Osc and Sytrus values after saving/reopening in FL on Mac. |
| Export a native scratch FLP | Verified local WAV render of a supported saved scratch project on macOS. Not a general export for active projects, arbitrary plugins, formats or platforms. |
| Try sound-design variations | Renders tunable subs/saws/wubs and equal-length dry, ring-mod and convolution WAVs, with a fixed saw or aligned audio carrier. The offline sounds are samples, not native presets or automation. |

## Not yet qualified

- Automatic live Audio Clip insertion or import without a neutral donor of
  the exact source geometry. Multi-clip batch insertion remains donor-bound.
- Stem-isolation performance across real releases and instruments. The evidence
  includes authored fixtures and one trance vocal reference, not broad validation.
- Automatic transcription of isolated parts into reliable editable notes. For now,
  review the draft pitch, phrasing, slides and timing first, then export intentional MIDI.
- Arbitrary plugin loading, live creation of zero-level sidechains, IR changes outside the verified Convolver state, and generic persistent automation links. One saved-template ring-input selection and one donor-backed wet ramp are qualified.
- Native pattern-per-section generation and automatic native patch assignment. A single existing 64-bar pattern survived native placement and reopen.
- [Portable Audio Clip copy](docs/saved-audio-relink.md#portable-audio-clip-copy-offline-qualification) passed native reopen and exact PCM on the two-WAV scratch fixture. This is not arbitrary plugin or IR dependency discovery.
- End-to-end unattended native remixing and production export outside the
  documented scratch-project case.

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
