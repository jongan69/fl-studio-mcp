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

Point `output_dir` at a nonexistent directory with an existing parent. Use a
local filesystem with atomic exclusive directory rename; unsupported filesystems
fail without publishing the bundle. The output WAVs preserve source frames and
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
to compare without loudness bias; they are not baked into the float WAVs.
