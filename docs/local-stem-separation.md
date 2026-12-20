# Optional local stem separation

`fl_separate_stems(source, output_dir)` creates vocals, drums, bass, and other
WAVs plus a manifest. It is offline and does not require a running FL Studio.
It does not import files into a project.

## Operator setup (one time, explicit)

1. Create a **separate** Python 3.12 environment and install
   `fl-studio-agent==0.1.44` in it from [PyPI](https://pypi.org/project/fl-studio-agent/0.1.44/).
   For example, use `uv venv --python 3.12 /absolute/path/stem-backend`, then
   `uv pip install --python /absolute/path/stem-backend/bin/python fl-studio-agent==0.1.44`.
   On Windows the venv interpreter is under `Scripts/python.exe`. This path
   must point to the venv interpreter, not its resolved system executable.
   **Do not run Origami's installer**: it is unnecessary for this adapter.
2. Provision the [pinned ONNX release asset](https://github.com/origami-research/fl-studio-agent/releases/download/stem-model-1/spleeter-4stems.onnx)
   in a directory you control. Keep its exact filename, `spleeter-4stems.onnx`.
   The MCP process independently checks size and SHA-256 against the
   [v0.1.44 manifest](https://github.com/origami-research/fl-studio-agent/blob/v0.1.44/mcp-server/src/fl_mcp/assets/sound-search.json).
3. In your **server** launcher environment set `FL_MCP_STEM_PYTHON` to the
   absolute venv Python path and `FL_MCP_STEM_MODEL_DIR` to that model's absolute
   directory. Pick an operator-controlled environment. The tool cannot set
   these paths, run arbitrary commands, or install dependencies. The backend
   needs a supported CPU ONNX Runtime wheel; Origami's package does not include
   one for Intel macOS.

Use a regular, nonempty, mono/stereo 44.1 kHz signed PCM16 WAV, at most five
minutes. If necessary, explicitly convert a local source without overwriting it:
`ffmpeg -n -i input.flac -ar 44100 -ac 2 -c:a pcm_s16le remix-source.wav`.
The tool records the digest of that WAV, not of the original FLAC.

Point `output_dir` at a nonexistent directory with an existing parent.
Atomic exclusive rename is used where available. On drives such as macOS exFAT,
the tool reserves a new directory exclusively, verifies staged media before
copying, and writes the manifest last. An interrupted copy may leave an
incomplete directory; a readable manifest and matching hashes are required
before using it. Choose a new path rather than retrying over an existing one. The output WAVs preserve source frames and
channel layout. The manifest records file hashes, the pinned model, and the
four-way reconstruction result. Exact reconstruction uses a null SNR and a
separate exact flag. A stem sum below 20 dB SNR fails; reconstructing the mix is
not evidence that vocals and instruments are isolated well. Listen before use.

No model download, external upload, Bridge, FL preset, or global app change is
performed by this tool. Unit fixtures verify the adapter contract. A real
Apple Silicon Mac test through MCP processed a generated five-second stereo
fixture into all four WAVs, preserving 220,500 frames per stem. The sum was
65.1 dB above the residual; that proves reconstruction on this fixture, not
clean source isolation on commercial music. No real song was uploaded. The integration uses the published Origami backend
without vendoring its code or Deezer model assets. See the upstream
[origin and notices](https://github.com/origami-research/fl-studio-agent/blob/v0.1.44/NOTICE.md).

## Optional Hybrid Demucs

To try a second model, provision `demucs==4.1.0` and `numpy` in a separate
CPU-capable Python environment. Download the upstream [htdemucs
checkpoint](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th)
to a controlled folder. Set `FL_MCP_DEMUCS_PYTHON` to that environment's Python
and `FL_MCP_DEMUCS_MODEL_DIR` to the checkpoint's folder. Use
`fl_separate_stems(..., backend="htdemucs")`. The worker copies and verifies the
entire exact checkpoint digest before loading, uses CPU inference, and does not
download weights, upload audio, or fall back to a different model. The default
remains Spleeter. If a Demucs stem would clip PCM16, the worker refuses it; make
a new attenuated source copy and rerun if needed.

Use the [Demucs project](https://github.com/adefossez/demucs) for model
provenance and attribution. No weights or third-party source ship in this repo.

## Evidence: separation is not reconstruction

`fl_score_stem_isolation` compares an isolated estimate against a **known,
sample-aligned** target using scale-invariant signal-to-distortion ratio
(SI-SDR), aligned SNR, and the original mixture as a baseline. Do not use
another model as ground truth or trust one metric to judge what sounds right.

On one authored 14.55-second stereo fixture (synthesized drums, bass and
chords plus computer-generated spoken voice; separate original tracks known),
the two local models gave the following SI-SDR in dB. Higher is better on this
fixture only:

| Stem | Spleeter | htdemucs |
| --- | ---: | ---: |
| Vocals | 10.0 | 17.4 |
| Drums | 6.1 | 23.2 |
| Bass | 20.2 | 34.6 |
| Other | 9.4 | 14.0 |

Spleeter's sum reconstructed the stereo mixture at roughly 65 dB residual SNR
and Hybrid Demucs at roughly 34 dB. Yet Demucs had the cleaner isolated parts
by SI-SDR on this test. Listen for bleeding drums, vocal tails and missing
attacks in a real track before deciding which model, or which stem, to use.
Never splice estimates from different models and assume they reconstruct
together.

### Run a multi-fixture benchmark

Use 2–12 distinct directories, each containing an authorized `mix.wav` and
`ref-vocals.wav`, `ref-drums.wav`, `ref-bass.wav`, `ref-other.wav`. Export
all five from the same time origin and with the same gain staging. For this
test, the reference parts must reproduce the unmastered mix to at least 55 dB
residual SNR; do not substitute generated stems as reference. Provision both
backends above, then run:

```sh
uv run python scripts/benchmark_stems.py /path/to/new-results \
  /path/to/house /path/to/half-time /path/to/drum-and-bass
```

The report binds input and output hashes and keeps each fixture/role score,
both model receipts and inference times. The report is written after all runs
complete. On an interrupted run, use a fresh output directory. Listen to each
selected part and the subtract-only mix before using it for a replacement.

On three new authored 126/148/174 BPM stereo fixtures (drum synthesis, bass and
synth chords, and a speech sample with short repeats), the median SI-SDR was:

| Stem | Spleeter | Hybrid Demucs |
| --- | ---: | ---: |
| Vocals | 13.4 | 18.2 |
| Drums | 5.2 | 15.8 |
| Bass | 12.9 | 19.2 |
| Other | 3.2 | 7.1 |

Both models struggled with half-time drums: 0.6 dB for Spleeter and 1.7 dB
for Demucs. The loud, modulated bass and sparse drums made this a harder
fixture. Demucs is the stronger **first audition** here, not a reason to
skip listening. The three fixtures do not prove performance on releases,
sung vocals, or masters with bus processing. No source audio is included.

### Try a real mix with headroom and a known vocal

`fl_prepare_stem_input` makes an explicitly attenuated 44.1 kHz PCM16 WAV
copy and records both hashes, gains, sample peaks, and unchanged frame
count. Use the **prepared** mix when comparing or subtracting its stems.
It does not limit, normalize for listening, or repair already-clipped audio.
A stem can peak above its original mixture when interference is removed, so
even a mix that is below full scale can require attenuation.

We tested both pinned models on the 127.06-second A minor, 136 BPM demo
`ETV Construction Kit - 005` from the
[Producer Space archive](https://archive.org/details/producer-space-cc0-sample-library)
([publisher's CC0 clearance](https://producerspace.com/license)). The unattenuated
source reached −0.105 dBFS sample peak and Hybrid Demucs correctly refused a
stem that would clip PCM16. Both models completed after applying the same
−6 dB working gain to the mix and the supplied vocal references. The provided
dry and wet vocals have matching geometry and their highest cross-correlation
with the mix within ±1 s was at zero lag. We did not have all four authored
stems for a reconstruction ground truth, so only the vocals were scored.

| Vocal reference | Original mixture | Spleeter | Hybrid Demucs |
| --- | ---: | ---: | ---: |
| Dry vocal, SI-SDR | −6.8 dB | −0.5 dB | 1.5 dB |
| Wet vocal, SI-SDR | −4.2 dB | 2.6 dB | 5.3 dB |

The wet reference better represents this demo's mixed vocal. Hybrid Demucs was
the better first audition on it, but the score does not establish transparent
isolation. The figures do not rank bass or drums on the demo, and do not
generalize to other tracks. No source audio is shipped.

## Fine-tuned Hybrid Demucs (optional)

`htdemucs_ft` runs the four upstream source-specific checkpoints through the
[official model bag weighting](https://github.com/facebookresearch/demucs/blob/main/demucs/remote/htdemucs_ft.yaml).
It uses the same CPU runtime as `htdemucs`. Provision these weights manually in
`FL_MCP_DEMUCS_MODEL_DIR`:

- [Drums](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/f7e0c4bc-ba3fe64a.th)
- [Bass](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/d12395a8-e57c48e6.th)
- [Other](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/92cfc3b6-ef3bcb9c.th)
- [Vocals](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/04573f0d-f3cf25b2.th)

The MCP uses four fully SHA-256-pinned private copies; it neither downloads
weights during an edit nor falls back to another backend. The manifest binds
all four checkpoints. Try it explicitly with `fl_separate_stems(...,
backend="htdemucs_ft")` or the benchmark's repeated `--backend` flags.
CPU usage is higher. The same frame, clipping, and reconstruction checks
apply. An MCP run on the 15.24-second authored house fixture preserved
672,000 stereo frames and achieved 29.60 dB reconstruction SNR. Standard
versus fine-tuned SI-SDR was 19.86/20.47 vocals, 23.06/23.47 drums,
25.75/25.84 bass, and 9.98/10.49 other. The small differences on one synthetic
fixture are not a reason to change defaults. A separate full-length local run
of the same model bag on the authorized trance demo preserved 5,603,294
stereo frames and reached 20.58 dB reconstruction SNR (near the 20 dB floor).
Wet-vocal SI-SDR rose from 5.30 to 5.50 dB; the change is modest and the vocal
still is not transparently isolated. Compare isolation and
in-context removal before choosing it;
fine-tuning is not a guarantee of better EDM stems. Defaults are unchanged.

## Replace a part without losing the original

Loop one phrase where the chosen stem is reasonably clean. Identify its
notes and performance manually first, including pickups, slides, rests,
octaves and note lengths. Keep the musical timing, compare an original-sounding
synth rebuilt from those notes, then decide whether to preserve or reharmonize
it for the drop. A copied note list does not recreate a sound.

Render the exact same range and aligned start for the source mix, estimated
stem and alternate part. `fl_audition_stem_replacement` gives you an original
mix, the subtraction on its own, and the replacement mix. Listen to the
removal-only version before judging the replacement. Residual notes or missing
kick are reasons to change model, edit the phrase boundary or keep the
original, not to apply more gain. Set the reported attenuation-only A/B gains
to compare without loudness bias, or set `bake_level_matched_ab=true` for
ready-to-play `listen-A-original.wav` and `listen-B-replacement.wav`. The two
listening copies receive only gain reduction, not limiting or compression.
They must agree within 0.2 LU and stay at or below −1 dBTP after rendering.
The three original float WAVs are unchanged. Digital silence, insufficient
loudness data or a failed measurement withholds the requested matched bundle.

## Reviewable note candidates

An optional local [Spotify Basic Pitch](https://github.com/spotify/basic-pitch)
runner drafts pitch, timing and bend-contour candidates from a short, isolated
PCM WAV. Provision `basic-pitch[onnx]==0.4.0` and `setuptools==80.9.0` in a
separate Python 3.11 environment. Point `FL_MCP_PITCH_PYTHON` at that
environment's Python and `FL_MCP_PITCH_MODEL_DIR` at the folder containing
the package's pinned `nmp.onnx` (the ICASSP 2022 ONNX asset). Runtime verifies
the exact model hash and doesn't use other installed models or send audio out.

- Use `fl_draft_stem_notes` on an isolated 0.2–90 second part; set its approximate
  pitch range and keep the original timing. The result is JSON, not MIDI.
- Inspect candidates in `fl_list_stem_note_candidates` without pulling the
  whole bend contour into the model context. Listen and correct octave errors,
  merged repeats and false attacks. Activation is not a probability.
- `fl_export_reviewed_stem_midi` requires you to supply the edited note sequence,
  source digest and verified project BPM. It preserves audio-relative timing;
  no grid quantization or pitch bends are silently applied. Import into a new
  project and preserve a separate dry source. The JSON contains the draft bends
  if you want to recreate them deliberately.

In one authored 32-note bass phrase estimated by Hybrid Demucs, the model
suggested 40 notes; 29 matched an original pitch and onset within 80 ms
(29/32 recall, 29/40 precision under that rule). The subsequent MIDI proof used
all 32 known, reviewed notes, not those raw guesses. This is a workflow
verification, not reliable automatic bass, slide, or chord transcription.

### Cross-check low-note octaves without inventing onsets

For bass with clear intended boundaries, pass candidate windows to
`fl_bass_window_evidence`. It compares the periodic pitch in two interior
sections of the chosen audio channel. Stable agreement provides a second
opinion on pitch and cents; disagreement, slides, silence and weak periodicity
may yield unknown. It does not detect starts, create MIDI, or establish every
octave in polyphonic or heavily processed material.

On the same 32-note bass fixture, all 32 pitches matched when given the
known original windows. That result is **conditional on timing already being
known**, not an improvement in automatic onset recall.

### Native same-note listening check

The MCP rendered both listening files on the authorized trance example using
the saved-and-reopened native saw/sub layer at the same WAV start and length.
Both 1,245,176-frame stereo files measured −17.31 LUFS. Original and replacement
peaks were −6.18 and −4.84 dBTP, respectively. This verifies the comparison
pipeline, not that the replacement is preferable or the extracted bass is clean
enough on other tracks.
