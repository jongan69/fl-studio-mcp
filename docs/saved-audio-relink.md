# Replace a saved Playlist stem without moving the clip

On a **saved FL Studio 26.1.7.5421 project** with a single, fixed-4/4
arrangement, use `fl_inspect_saved_playlist` to find the one-based clip index.
`fl_relink_saved_audio_clip(project, clip_index, replacement)` previews a single
ungrouped Audio Clip whose channel is not shared by any other Playlist clip.
The original link must resolve to an ordinary local WAV. Both files must be
integer PCM RIFF WAVs (8–32 bits; standard or WAVE_FORMAT_EXTENSIBLE), with
matching sample rate, channel layout and exact sample-frame count; bit depth
can differ. FL alias
paths, other formats, unreadable/missing files and shared channels are refused.

Review the source path, clip, and both sample receipts. To apply, rerun with a
new sibling `.flp` as `output` and the exact `preview_sha256` as
`expected_preview_sha256`. The preview binds the source FLP bytes, both
resolved paths and their audio bytes. This operation cannot overwrite existing
files. The sibling has one changed native sample-link event pointing to the
replacement's absolute path. It preserves all clip offsets, lengths, source
offsets, groups, tracks, stretch settings, and all other channel/event bytes.
Only the target event and its enclosing length encoding are rewritten.

Open the sibling in FL Studio and audition before relying on it. The receipt
proves an offline FLP parse and copy verification, not native reopen, audio
quality, source-phase alignment, audibly equivalent stretch behavior, or
portable media packaging. Keep the replacement at its recorded path. This
does not add new channels, import into a live session, or perform in-place
relinking.


Native Mac smoke: a synthetic 24-bit stereo extensible WAV replaced one existing
channel's source in a disposable FLP. FL Studio opened it, saved a separate copy,
and reopened that copy. The replacement sample link, bar 82 and all six clip
placements survived the resave. Audio playback wasn't evaluated in that smoke.

## Qualification gate for a neutral clip

`fl_verify_neutral_clip_render` checks an isolated, unprocessed bounce against
the source WAV at the expected time. It searches only within a small declared
offset window, checks the whole waveform after allowing one positive constant
gain, and reports extra signal outside the placed region. A matching file link,
length, or energy onset alone cannot pass a mistuned or time-stretched clip.
This test intentionally fails on clips with processing, mixed-in audio,
substantial gain changes, mismatched sample rates, or channel changes.

A separate native test for *new* Audio Clip insertion remains unqualified:
both a local scratch donor and its replacement rendered at the expected
position but failed the full audio comparison. Correct placement is not proof
of neutral playback. Do not use an unverified source channel as a neutral
template. Existing saved-source relink is separate.

FL's default declick can have a short, quiet tail. The verifier allows a
bounded tail only when explicitly requested. With a 12 ms allowance, a
hand-placed native donor and a generated two-second clip at bar 2 both
matched all 88,200 in-clip stereo frames at unity gain in FL 26.1.7.5421.
The earlier bootstrapped donor and its replacement still failed the same
test. This distinguishes a safe starting layout from one that merely
opens and shows the right clip positions.

## Insert a new clip in a compatible saved copy

`fl_insert_saved_audio_clip` adds one new Audio Clip channel and Playlist item
at a whole bar, without opening or changing the original FLP. This is a
separate, narrowly qualified operation on saved FL Studio 26.1.7.5421 fixed
4/4 projects, not live insertion or a general project builder.

1. In FL, create a scratch donor at the same tempo and PPQ. Add one native
   Audio Clip to the Master route, load an ordinary PCM WAV, and place the full
   unedited sample at bar one. Render the donor alone, at its source sample
   rate/channel geometry. Use the local donor FLP and its verified neutral WAV
   bounce, not a dynamically generated clone.
2. Provide an incoming PCM WAV with the same sample rate, length in frames,
   bit depth, channel count, and layout as the donor WAV. The tool verifies the
   donor bounce and previews the exact project, source, track, bar and linked
   input. Rerun with the preview digest and a new sibling FLP to apply.
3. Reopen the sibling in FL and render to qualify its sound. The receipt's
   `native_reopen_verified` remains false for newly produced copies until
   separately checked. An on-disk parse is not a native render receipt.

Verified with a hand-created local donor and unprocessed stereo source:
blank original preserved, new clip at bar 2, correct link after native resave,
and all 88,200 in-clip rendered frames matched the incoming WAV exactly.
The earlier bootstrapped donor is rejected. Unsupported layout, existing
automation, overlaps, tempo mismatch or stale inputs are held. No native
donor, project, proprietary channel defaults or audio files are bundled.


### Place a set of stems in one saved copy

`fl_insert_saved_audio_clips` applies 2–8 ordered placements as one copy.
Supply each WAV, its matching neutral donor FLP and bounce, the target
bar, and Playlist track. Stems of identical geometry can share one donor.
Use a single common downbeat and different Playlist tracks for aligned
stems. These are Playlist track numbers, **not** mixer assignments; the
new Audio Clip channels retain the qualified donor's direct Master route.

The preview binds each WAV, donor and bounce, placement order and final
planned FLP digest. Pass the same ordered plan, preview digest and a new
sibling output path to apply it. The tool builds all edits in memory and
publishes only the final copy. An overlap detected against an earlier edit,
an input change, a stale preview or an existing output does not publish a
partial batch. The source project remains unchanged.

On macOS FL Studio 26.1.7.5421, compact stdio generated three placements
(two WAVs at bar 2 on different tracks, then another at bar 3). FL resaved
and reopened all three links and positions, and a native six-second bounce
had a silent first bar. In the bar where two WAVs played, their sum matched
the rendered PCM within one PCM16 count; the next bar matched its input
sample for sample. This verified a narrow saved-copy workflow, not arbitrary
live imports, grouped clips, complex routing, or a general FLP writer.

## Portable Audio Clip copy (offline qualification)

`fl_inspect_portable_audio_copy` checks whether a saved project's ordinary
relative Audio Clip WAV links resolve beside it. For a saved scratch project
with absolute WAV links, `fl_prepare_portable_audio_copy` previews which WAVs
it would copy from one allowed media folder. Apply with the preview fingerprint
and a new output folder. The source stays unchanged; the copy deduplicates
equal WAVs, rewrites only Audio Clip paths, and preserves the Playlist offsets.

One MCP proof copied two unique WAVs for three native Audio Clip channels,
then moved the output to a clean directory. All three relative links
revalidated at their original sample hashes and Playlist coordinates. This
is a filesystem and saved-project check only. It does not collect sampler or
plugin assets, Convolver IRs, stock packs, or custom settings. The new folder
still needs an FL reopen, a WAV bounce matched to the reference, and validation
on a second device before calling a complete remix session portable.
