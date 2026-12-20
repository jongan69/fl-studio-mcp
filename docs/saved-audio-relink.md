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
