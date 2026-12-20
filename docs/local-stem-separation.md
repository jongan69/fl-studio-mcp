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
