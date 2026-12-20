# FL Studio production bridge

Maintained fork of karl-andres/fl-studio-mcp, preserving its MIT license and attribution.
Designed to support an editable remix workflow, with explicit readbacks and technical QC.
The tool cannot judge whether a song sounds professionally finished.

## Install from this checkout

```sh
uv sync --group dev
uv run python scripts/install_production.py
codex mcp add fl-studio -- /absolute/path/to/checkout/.venv/bin/fl-studio-mcp
```

Enable a **dedicated** virtual MIDI port named `FLStudioMCP`; select this controller
and enable that input in FL MIDI settings. A different port can be chosen by setting
`FL_MCP_MIDI_PORT` to its exact name. No arbitrary MIDI-device fallback is allowed.
Reload the script in FL's Script output window after updates. Both ends must be updated:
old controllers lack response IDs and will intentionally fail the new handshake.
Install FFmpeg and FFprobe on PATH for offline audio tools. No hosted AI or API key needed.
The installer backs up existing FL scripts and verifies installed SHA-256 hashes.

## Implemented and checked

| Capability | Status / limits |
| --- | --- |
| Dedicated MIDI connection and handshake | Live FL 2026 response verified, not just port-open status |
| Request correlation and mailbox serialization | Stale response rejection; thread + process lock; duplicate most-recent request suppression |
| Error propagation | Unsupported/error responses are failures; timeout means outcome unknown, no blind mutation retry |
| Tempo read/write | Live 126 BPM verified; FL API uses milli-BPM; finite 40–240 guard |
| Native pattern creation/naming/select/list | Live seven-pattern rebuild readback; existing notes preserved |
| Channel volume and pan | API argument order corrected; live normalized volume readback verified |
| Native mixer routes | Generic route tool, graph feedback prevention, live send readback |
| Existing plugin parameters, transport, channel rack | Inherited upstream; not every plugin has been verified |
| Persistent piano roll note scripts | Entire queue preflight before clear; note errors surfaced; GUI trigger still required; modified validation unit-tested, not yet live-auditioned |
| Musical phrase preparation | Explicit measured BPM/downbeat inputs; exact beat count; non-overwriting pitch-preserving FFmpeg preview |
| MIDI arrangement export | Editable notes, beat times, lengths, velocity and MIDI channels; round-trip test |
| Audio inspection and provenance | Codec/rate/channel metadata and SHA-256 |
| Export measurements | Full decode, integrated LUFS, true peak and LRA; no listening claim |
| Delivery encoding | Non-overwriting 24-bit stereo WAV and 320kbps MP3 from an already finished master; both measured |
| Stem QC | Common sample rate and duration check; does not prove musical alignment |

The controller's response writer uses normal file writes because FL 26's embedded
Python rejects `os.replace`. The reader retries incomplete JSON and only accepts a
matching request ID. Server-side command writes use atomic replacement. Duplicate
suppression is in-memory for the last request, not durable exactly-once execution.
A process crash during a mutation requires inspecting FL before retrying.

Piano roll tools default to `auto_trigger=False` to prevent unverified focus from
causing keystrokes in another application. The inherited optional keyboard trigger
is not used by the production validation. Queueing notes is not proof they exist
inside the intended pattern/channel. Inspect focus and read back the actual score.
Do not concurrently enqueue notes while the FL piano script is processing.

## Remix workbench

- **Preview guarded drum writes** with `fl_guarded_drum_grid`. Preview the exact
  selected pattern and named channel, then apply using its current project-session
  identifier and prior booleans. The controller refuses stale projects or mismatched
  steps, rereads the result from FL, and attempts a verified rollback on an edit
  error. Scope is only the first 16 steps; it never calls Save or moves clips.
- **Checkpoint a saved song** with `fl_checkpoint_project`. Supply a new .flp
  path; an optional expected digest prevents restoring the wrong revision. To
  restore, copy the checkpoint back out under another new filename. The file
  copy does not collect samples, plugin binaries, or unsaved UI edits. Put
  checkpoints beside the source when relative sample paths matter.
- **Move an existing Audio Clip in a saved copy.** Use `fl_inspect_saved_playlist`
  to find the one-based clip index. Preview `fl_move_saved_audio_clip` with a
  one-based destination bar; apply using the exact preview hash and an unused
  sibling `.flp` path. Scope: FL 26.1.7.5421, one fixed-4/4 arrangement,
  ungrouped audio, same track, no overlaps. The tool only changes the four-byte
  start position. In a real Mac smoke test, the clip moved from bar 1 to bar 82,
  retained track, length and all five other clips, and remained at bar 82 after
  opening, saving to a fresh FLP, and reopening that file in FL. Each new output
  still requires its own native readback. This does not import new audio.
- **Prepare a Playlist kit** with `fl_prepare_stem_kit`: supply isolated WAV
  stems, measured source/target BPM, a shared source downbeat in seconds,
  and the destination bar. It returns individually editable 24-bit WAVs of
  identical frame count and a `playlist-plan.json` assigning one track per
  stem. Import each file at that bar in FL; the tool does not move the Playlist.
  Unheard tempo matching and measured equal lengths do not prove alignment.
- **Check the original split** with `fl_check_stem_reconstruction`: supply a
  PCM reference and 2–8 time-aligned PCM stems. A null test measures how much
  remains after subtracting the unnormalized stem sum. A close sum can still
  contain bleed or artifacts. Run on the original split, before creative
  stretching, effects, or mix changes.
- **Audition a sound-design chain** with `fl_preview_sound_chain`. Compare a dry
  texture, saw ring modulation, and a convolution blend of the same excerpt.
  See [the sound-design workflow](docs/sound-design-workflow.md). This is offline
  DSP, not live FL plugin control.
- **Compare bounces** with `fl_compare_mix_reference`. It returns integrated
  loudness, true peak and loudness-range differences without altering either
  file. Use comparable sections and audition them at matched levels.

- **Experimental macOS scratch WAV export** with `fl_export_saved_scratch_wav`.
  It requires a saved disposable project, interactive FL closed, an explicitly
  confirmed scratch run, a new output on a hard-link-capable filesystem, and an
  expected duration including tails. It invokes FL on a sibling copy and only
  publishes a WAV after decode and duration checks. Automated tests use simulated
  native process output with real WAV/QC. A native Mac smoke delivered a complete non-silent WAV at the expected
  range and exact bar onset. This is an export/QC check, not a claim about
  sample or plugin sound. Listen and use manual FL export for critical output.

### macOS with FL user data on another drive

1. Use `python scripts/install_production.py --settings "/path/to/FL Studio/Settings"`
   against the same Settings folder that FL has configured. The installed
   script embeds its actual controller directory. Leave removable storage
   mounted while using the bridge.
2. Set the MCP process environment `FL_MCP_HARDWARE_DIR` to that folder's
   `Hardware/FLStudioMCP` path, and `FL_MCP_MIDI_PORT` to your exact dedicated IAC
   port. Do not use a stale launcher if you moved the checkout: use the local
   venv Python with `-m fl_studio_mcp.server` and install the package from the
   intended checkout (or set `PYTHONPATH` to its `src` directory).
3. Pair `IAC Driver FLStudioMCP` with **FL Studio MCP Controller** in FL. On
   FL Studio 2026 for macOS, with FL cleanly closed, run
   `python scripts/pair_macos.py` to preview or add `--apply` to back up the
   preferences and pair the existing input. It refuses other controllers
   and leaves outputs alone. Reopen FL and confirm `fl_connection_status`,
   then `fl_get_tempo`. An open MIDI port alone is not a connection.
4. Restart/reopen the MCP client if it cached the old launcher. The MIDI bridge
   check does not qualify writing piano-roll notes; verify that independently in
   a scratch project with the target Piano Roll and installed script visible.

## Remaining work before unattended remix production

These are real gaps, not completed features:

- Native audio import, adding new Audio Clips, wider Playlist editing, and time-warp markers.
- Plugin loading, preset-state capture and reliable plugin-specific automation.
- Correlated piano transactions with target pattern/channel identity, rollback and
  native confirmation; existing script validation prevents malformed-queue clears
  but cannot guarantee recovery from an FL error mid-edit.
- Full native session snapshot/save/reopen and live qualification of the macOS scratch renderer.
- Automated stem export with tails and routing compensation, premaster bypass state,
  null/reconstruction tests, mono cancellation and edit-click inspection.
- Beat/downbeat confidence and variable-tempo maps; harmony/key analysis with
  evidence. `fl_phrase_timing_plan` calculates a plan, it does not estimate tempo.
- Critical listening of sources, separated stems, phrase alignment and finished mix.

Image-Line's MIDI and piano APIs do not expose a complete general-purpose DAW API.
The missing operations need tested native UI adapters or a version-aware FLP writer;
there is no arbitrary code-execution endpoint or fabricated render-success response.
The current native UI automation reports no usable window for FL main-window
coordinate editing, so the native clip-placement adapter is not validated yet.

## Production workflow and acceptance gates

1. Preserve source/stems; record hashes and source codec. Lossy source decoded to
   WAV is still lossy in provenance.
2. Verify source BPM, downbeats and full vocal phrases against a click, testing
   half/double-time. For a measured 92 BPM source at 126, use 126/92 speed for
   beat-for-beat alignment. 126/(92*4/3) does not align source and house beats.
3. Approve an eight-bar vocal/drum loop by listening before a full arrangement.
   Audition timestretch and stem artifacts; use cleaner phrases where necessary.
4. Build 8/16/32-bar sections around the hook, with contrast and a stronger second
   drop. Keep kick/sub separation, vocal clarity and musical phrase pickups.
5. Mix first. Export premaster without final limiting; export master and aligned
   stems from the same project range with full tails. Never manufacture a
   premaster by turning down a limited master.
6. Measure master and MP3 separately; aim roughly -10 to -8 LUFS and <= -1 dBTP
   only if punch remains intact. Do not normalize automatically to pass a number.
7. Decode, reopen project, verify assets, listen continuously and report actual
   measured results. Technical checks do not equal artistic approval.

## Validation

```sh
uv run pytest -q
uv run ruff check src/fl_studio_mcp/tools/audio.py src/fl_studio_mcp/utils/midi_connection.py tests
```

Tests exercise channel API signatures, milli-BPM, duplicate triggers, stale response
rejection, feedback refusal, unsafe MIDI-port fallback, invalid replacement queue
preservation, source-to-target phrase duration, actual FFmpeg encodes and decode,
MIDI roundtrip, delivery bit depth/bitrate, and overwrite refusal. Live readback
was tested on FL Studio 26.1.7.5421, macOS Apple Silicon, scripting API 45.
Windows lock implementation is present but not live-tested.

After rendering in FL, run `fl_verify_native_export` with the saved project,
the native WAV and the expected song duration including tails. It decodes the WAV,
reports loudness and peak, and flags stale, silent or wrong-duration exports.
The project and export hashes identify the files inspected. The checks do not
prove that the WAV came from that project or that every intended part is audible.

## Optional offline stem separation

[`fl_separate_stems` setup and limitations](docs/local-stem-separation.md):
four source-aligned WAVs and an integrity receipt from a separately provisioned
local CPU backend. The adapter is fixture-tested; real-model inference and
production listening have not been verified in this checkout.


### Generated media on external drives

On filesystems that do not support hardlinks or atomic exclusive directory
renames, the generated WAV/MIDI tools use exclusive file creation and the
stem/note bundle tools copy their manifest last. They never adopt an existing
destination. A bundle without a readable manifest and matching files is
incomplete. This portability case was tested against a physically attached
exFAT volume on macOS. Atomic publication of a project checkpoint or modified
FLP is unchanged and still requires a compatible filesystem; export media
to the external drive and keep the transactional FLP copy on APFS or NTFS.

### Native Convolver wet ramp: qualified one-bar case

The saved wet-ramp command uses the verified 96-PPQ Insert 4 Slot 1
Convolver, and a separate, real FL Studio donor with one two-point Insert 2
Volume clip. It creates an editable native automation clip in a new sibling
FLP after a matching preview; it is not a general automation writer.

On FL Studio 26.1.7 for macOS, the unfiltered scratch return's two left
impulses measured 7735 and -5672 PCM16 without the ramp, and 6011 and
-334 with the ramp. A native return-only high shelf (Insert 4 high-band
gain 0.18, frequency 0.43, normalized scripting values) changed the same
taps to 1741 and -97 after Save As and reopening the relocated FLP. The
stereo dry split was sample-exact and the muted control was zero through
all 88,430 frames. This verifies return EQ independently of the wet
envelope; it does not verify automation of the filter frequency.

FL Studio's native Save As expanded the IR basename to an absolute path.
Before moving a resaved bundle, create a fresh sibling-relative IR copy
and recheck dependencies. This check is specific to the qualified
scratch projects and does not certify arbitrary third-party plugins.
