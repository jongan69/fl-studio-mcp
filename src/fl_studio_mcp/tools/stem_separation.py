"""Offline stem separation through explicit local Spleeter or Hybrid Demucs runtimes."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array
from pathlib import Path

from fl_studio_mcp.tools.media_publish import publish_media_bundle, staged_media_files

ROLES = ("vocals", "drums", "bass", "other")
MODEL_NAME = "spleeter-4stems.onnx"
MODEL_SHA256 = "cc2078ed3a669b183c56f7e70fa6ba7ef9d9fee120a8539b78c2b50fed184cdd"
BACKEND_VERSION = "0.1.44"
DEMUCS_MODEL = "955717e8-8726e21a.th"
DEMUCS_SHA256 = "8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4"
DEMUCS_VERSION = "4.1.0"
RATE = 44_100
MAX_FRAMES = 300 * RATE
MAX_BYTES = 4 * MAX_FRAMES + 1024 * 1024
TIMEOUT_SECONDS = 600


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def _pcm(path: Path) -> wave.Wave_read:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Expected a bounded regular WAV file")
    stream = wave.open(str(path), "rb")
    if (
        stream.getframerate() != RATE
        or stream.getsampwidth() != 2
        or stream.getnchannels() not in (1, 2)
        or not 0 < stream.getnframes() <= MAX_FRAMES
    ):
        stream.close()
        raise ValueError("Use mono or stereo 44.1 kHz signed 16-bit PCM WAV, at most 5 minutes")
    return stream


def _samples(raw: bytes) -> array:
    out = array("h")
    out.frombytes(raw)
    if sys.byteorder == "big":
        out.byteswap()
    return out


def _validate(source: Path, paths: list[Path]) -> dict:
    from contextlib import ExitStack
    from math import log10

    with ExitStack() as stack:
        src, *stems = [stack.enter_context(_pcm(p)) for p in [source, *paths]]
        count = src.getnframes()
        ch = src.getnchannels()
        if any(w.getnframes() != count or w.getnchannels() != ch for w in stems):
            raise ValueError("Every stem must retain the source frame count and channel layout")
        energy = residual = 0
        for start in range(0, count, 65_536):
            frames = min(count - start, 65_536)
            chunks = [w.readframes(frames) for w in [src, *stems]]
            if any(len(raw) != frames * ch * 2 for raw in chunks):
                raise ValueError("Incomplete PCM WAV data")
            for mix, vocal, drums, bass, other in zip(*map(_samples, chunks), strict=True):
                energy += mix * mix
                error = vocal + drums + bass + other - mix
                residual += error * error
        if energy == 0:
            raise ValueError("Cannot verify stem reconstruction of a silent source")
        snr = 10 * log10(energy / residual) if residual else None
        if snr is not None and snr < 20:
            raise ValueError("Four stem sum did not reconstruct the source (minimum 20 dB SNR)")
    return {
        "frames": count,
        "channels": ch,
        "sample_rate": RATE,
        "reconstruction_snr_db": snr,
        "reconstruction_exact": residual == 0,
    }


def _publish_no_replace(stage: Path, dest: Path) -> None:
    # POSIX rename can replace an empty destination; use an exclusive rename instead.
    if os.name == "nt":
        os.rename(stage, dest)
        return
    lib = ctypes.CDLL(None, use_errno=True)
    old, new = os.fsencode(stage), os.fsencode(dest)
    if sys.platform == "darwin":
        rename = lib.renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        args = (old, new, 4)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(lib, "renameat2"):
        rename = lib.renameat2
        rename.argtypes = (
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        )
        args = (-100, old, -100, new, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, "Atomic exclusive directory publication unsupported")
    rename.restype = ctypes.c_int
    if rename(*args):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(dest))


def _configuration() -> tuple[Path, Path]:
    exe = Path(os.environ.get("FL_MCP_STEM_PYTHON", ""))
    model_dir = Path(os.environ.get("FL_MCP_STEM_MODEL_DIR", ""))
    if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise RuntimeError("Set FL_MCP_STEM_PYTHON to the installed backend venv Python")
    if not model_dir.is_absolute() or not model_dir.is_dir():
        raise RuntimeError(
            "Set FL_MCP_STEM_MODEL_DIR to the explicitly provisioned model directory"
        )
    model = model_dir / MODEL_NAME
    if model.is_symlink() or not model.is_file() or model.stat().st_size != 157_214_482:
        raise RuntimeError(f"Missing or unexpected local model: {MODEL_NAME}")
    if _sha256(model) != MODEL_SHA256:
        raise RuntimeError(f"Model does not match the pinned checkpoint: {MODEL_NAME}")
    # Do not resolve a venv executable symlink: doing so loses the venv.
    return exe, model_dir.resolve(strict=True)


def _infer(exe: Path, model_dir: Path, source: Path, stage: Path) -> None:
    worker = Path(__file__).with_name("_stem_worker.py")
    result = subprocess.run(
        [str(exe), "-I", str(worker), str(model_dir), str(source), str(stage)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Local stem worker failed ({result.returncode}); verify fl-studio-agent "
            f"{BACKEND_VERSION} and its CPU audio dependencies are installed"
        )


def _demucs_infer(source: Path, stage: Path, scratch: Path) -> None:
    exe = Path(os.environ.get("FL_MCP_DEMUCS_PYTHON", ""))
    weights = Path(os.environ.get("FL_MCP_DEMUCS_MODEL_DIR", "")) / DEMUCS_MODEL
    if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise RuntimeError("Set FL_MCP_DEMUCS_PYTHON to the installed Demucs venv Python")
    if (
        not weights.is_absolute() or weights.is_symlink() or not weights.is_file()
        or weights.stat().st_size > 120 * 1024 * 1024
    ):
        raise RuntimeError("Provision the pinned htdemucs checkpoint in FL_MCP_DEMUCS_MODEL_DIR")
    # Torch serialization is executable; never load unpinned or mutable checkpoint files.
    model = scratch / "htdemucs.th"
    shutil.copyfile(weights, model)
    if _sha256(model) != DEMUCS_SHA256:
        raise RuntimeError("Demucs checkpoint digest mismatch; refused to load it")
    worker = Path(__file__).with_name("_demucs_worker.py")
    result = subprocess.run(
        [str(exe), "-I", str(worker), str(model), str(source), str(stage)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        if b"A stem exceeds PCM16 headroom" in result.stderr:
            raise ValueError("Demucs stem exceeds PCM16 headroom; use an attenuated input copy")
        raise RuntimeError(
            f"Local Demucs worker failed ({result.returncode}); check the pinned runner "
            "and a non-silent, mono-compatible WAV"
        )


def separate_stems(source: str, output_dir: str, backend: str = "spleeter") -> dict:
    """Split one local 44.1 kHz PCM16 WAV into four stems in a new directory.

    Requires an explicitly provisioned local backend; no download or upload.
    Outputs are technically validated together, not a separation quality verdict.
    This does not import the files into FL Studio.
    """
    if backend not in ("spleeter", "htdemucs"):
        raise ValueError("Choose spleeter or htdemucs; no search or download is performed")
    src = Path(source).expanduser().resolve(strict=True)
    with _pcm(src):
        pass
    out = Path(output_dir).expanduser()
    if out.name in ("", ".", ".."):
        raise ValueError("Output must be a new named directory")
    dest = out.parent.resolve(strict=True) / out.name
    if os.path.lexists(dest):
        raise FileExistsError(f"Output already exists: {dest}")
    config = _configuration() if backend == "spleeter" else None
    # Siblings share a filesystem; only the validated bundle gets published.
    with tempfile.TemporaryDirectory(prefix=".flmcp-stems-", dir=dest.parent) as work:
        scratch = Path(work)
        snapshot = scratch / "source.wav"
        stage = scratch / "bundle"
        stage.mkdir()
        source_digest = _sha256(src)
        with src.open("rb") as f:
            with snapshot.open("xb") as target:
                target.write(f.read(MAX_BYTES + 1))
        if snapshot.stat().st_size > MAX_BYTES or _sha256(snapshot) != source_digest:
            raise ValueError("Source changed while preparing the separation")
        if config is None:
            _demucs_infer(snapshot, stage, scratch)
        else:
            _infer(*config, snapshot, stage)
        files = [stage / f"{role}.wav" for role in ROLES]
        if staged_media_files(stage) != set(files):
            raise ValueError("Backend must return exactly vocals, drums, bass and other")
        technical = _validate(snapshot, files)
        if _sha256(src) != source_digest or _sha256(snapshot) != source_digest:
            raise ValueError("Source changed during separation")
        receipt = {
            "schema": "fl-mcp-local-stems-v1",
            "backend": (f"demucs=={DEMUCS_VERSION}" if config is None
                        else f"fl-studio-agent=={BACKEND_VERSION}"),
            "model_name": DEMUCS_MODEL if config is None else MODEL_NAME,
            "model_sha256": DEMUCS_SHA256 if config is None else MODEL_SHA256,
            "source_sha256": source_digest,
            "technical": technical,
            "stems": {
                role: {"file": p.name, "sha256": _sha256(p)} for role, p in zip(ROLES, files)
            },
            "audition_required": True,
        }
        (stage / "manifest.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        publish_media_bundle(stage, dest, "manifest.json", _publish_no_replace)
    return {"output_dir": str(dest), **receipt}
