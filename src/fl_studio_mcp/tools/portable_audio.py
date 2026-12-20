"""Stage a hash-bound relative Audio Clip-only copy of a saved scratch project."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
from pathlib import Path

from fl_studio_mcp.tools.audio_insert import _signature
from fl_studio_mcp.tools.media_publish import publish_media_bundle
from fl_studio_mcp.tools.playlist import (
    _link_event,
    _parse,
    _pcm_wav,
    _read_project,
    _sample_event,
)
from fl_studio_mcp.tools.stem_separation import _publish_no_replace

_MAX_CHANNELS = 64
_MAX_MEDIA_BYTES = 2 * 1024**3
_RECEIPT = "audio-clip-bundle.json"
_PROJECT = "Project.flp"
_SCOPE = "Saved Audio Clip WAV links only. Plugin assets, IRs, stock packs and FL reopen unverified."


def _decode(link: bytes) -> str:
    name = link.decode("utf-16le")
    if not name.endswith("\0") or not name[:-1] or "\0" in name[:-1]:
        raise ValueError("Invalid Audio Clip link")
    return name[:-1]


def _plain(name: str) -> bool:
    return not (name.startswith(("%", "~")) or "\\" in name or ":" in name
                or any(ord(c) < 32 for c in name) or ".." in name.split("/"))


def _beneath(path: Path, root: Path) -> Path:
    # Check both the named path and the physical path. Do not package symlinks.
    if not path.is_relative_to(root):
        raise ValueError("Audio Clip is outside the selected media folder")
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        if current.is_symlink():
            raise ValueError("Audio Clip path contains a symlink")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError("Audio Clip is not an ordinary file in the selected media folder")
    return resolved


def _clips(raw: bytes, *, inspect_only: bool = False) -> dict:
    _, channels, _ = _parse(raw, inspect_initial_meter=inspect_only)
    if any(channel.get(196, b"").rstrip(b"\0")
           for channel in channels.values() if channel.get(21) != b"\x04"):
        raise ValueError("Non-Audio Clip sample references need a separate media workflow")
    clips = {key: channel for key, channel in channels.items() if channel.get(21) == b"\x04"}
    if not 1 <= len(clips) <= _MAX_CHANNELS:
        raise ValueError("Choose a project with 1–64 native Audio Clip channels")
    return clips


def _media(path: Path) -> dict:
    if path.suffix.lower() != ".wav":
        raise ValueError("Portability currently accepts only native integer PCM WAV clips")
    return _pcm_wav(path)


def _copy_verified(source: Path, destination: Path, expected_digest: str) -> None:
    # Snapshot at most the file size checked on the opened descriptor.
    with source.open("rb") as inp, destination.open("xb") as out:
        original = os.fstat(inp.fileno())
        if not 44 <= original.st_size <= 1024**3:
            raise ValueError("WAV size changed before copying")
        remainder = original.st_size
        digest = hashlib.sha256()
        while remainder:
            block = inp.read(min(1024**2, remainder))
            if not block:
                raise ValueError("WAV was truncated during portable copy")
            digest.update(block)
            out.write(block)
            remainder -= len(block)
        if inp.read(1) or digest.hexdigest() != expected_digest:
            raise ValueError("WAV changed during portable copy")


def inspect_portable_audio_copy(project: str) -> dict:
    """Check stored relative PCM Audio Clip links from this saved FLP's own folder.

    Does not follow absolute, macro, parent traversal or symlink links. Verifies
    media bytes present at these paths, not how a particular FL host resolves them.
    """
    source, raw = _read_project(project)
    results = []
    total = 0
    media_by_path = {}
    for channel, info in sorted(_clips(raw, inspect_only=True).items()):
        name = _decode(info.get(196, b""))
        status, digest = "relative_wav_verified", None
        if not _plain(name) or Path(name).is_absolute():
            status = "not_relative_portable"
        else:
            try:
                path = _beneath(source.parent / name, source.parent)
                if path not in media_by_path:
                    total += path.stat().st_size
                    if total > _MAX_MEDIA_BYTES:
                        raise OverflowError("Audio Clip dependency audit is limited to 2 GiB")
                    media_by_path[path] = _media(path)["sha256"]
                digest = media_by_path[path]
            except FileNotFoundError:
                status = "missing"
            except (OSError, ValueError):
                status = "unsupported_local_wav"
        results.append({"channel": channel, "link": name, "status": status, "sha256": digest})
    if _read_project(str(source))[1] != raw:
        raise ValueError("Project changed during inspection")
    passed = all(x["sha256"] is not None for x in results)
    return {
        "project_sha256": hashlib.sha256(raw).hexdigest(), "audio_clip_links_pass": passed,
        "clips": results, "native_reopen_verified": False, "scope": _SCOPE,
    }


def prepare_portable_audio_copy(
    project: str,
    media_root: str | None = None,
    output_directory: str | None = None,
    preview_sha256: str | None = None,
) -> dict:
    """Preview, then copy a saved scratch FLP and its native Audio Clip WAVs.

    Only copies media from the explicitly selected folder (default: source
    project folder). Apply with the exact preview token and a new destination.
    Rewrites only Audio Clip links inside the generated FLP; no source edits or
    native reopen. Not a full FL dependency collector or native ZIP export.
    """
    source, raw = _read_project(project)
    root = Path(media_root).expanduser().resolve(strict=True) if media_root else source.parent
    ppq, channels, rows = _parse(raw)
    clips = _clips(raw)
    by_path, content, rewrites, descriptions = {}, {}, [], []
    total = 0
    for channel, info in sorted(clips.items()):
        name = _decode(info.get(196, b""))
        if not _plain(name):
            raise ValueError("Use plain local WAV links, not environment-specific aliases")
        path = _beneath(source.parent / name, root)
        if path not in by_path:
            total += path.stat().st_size
            if total > _MAX_MEDIA_BYTES:
                raise OverflowError("Portable copy is limited to 2 GiB of WAV input")
            by_path[path] = _media(path)
        digest = by_path[path]["sha256"]
        if digest not in content:
            content[digest] = (path, f"Audio-{len(content) + 1:03d}-{digest[:12]}.wav")
        _, target = content[digest]
        start, _, end = _link_event(raw, channel)
        link = (target + "\0").encode("utf-16le")
        rewrites.append((start, end, _sample_event(link)))
        descriptions.append({"channel": channel, "file": target, "sha256": digest})
    receipt = {
        "source_sha256": hashlib.sha256(raw).hexdigest(), "clips": descriptions,
        "distinct_wavs": len(content), "native_reopen_verified": False, "scope": _SCOPE,
    }
    token = _signature({"receipt": receipt, "source": str(source), "media_root": str(root)})
    if output_directory is None:
        return {"status": "preview", "preview_sha256": token, **receipt}
    if token != preview_sha256:
        raise ValueError("Portable-audio preview is missing or stale")
    out = Path(output_directory).expanduser()
    if not out.name or out.name in (".", ".."):
        raise ValueError("Choose a new output directory")
    dest = out.parent.resolve(strict=True) / out.name
    if os.path.lexists(dest):
        raise FileExistsError("Portable project output already exists")
    parts = []
    cursor = 22
    for start, end, payload in sorted(rewrites):
        parts.extend((raw[cursor:start], payload))
        cursor = end
    parts.append(raw[cursor:])
    body = b"".join(parts)
    updated = raw[:18] + struct.pack("<I", len(body)) + body
    new_ppq, new_channels, new_rows = _parse(updated)
    wanted_channels = {ch: dict(info) for ch, info in channels.items()}
    for desc in descriptions:
        wanted_channels[desc["channel"]][196] = (desc["file"] + "\0").encode("utf-16le")
    if (ppq != new_ppq or new_channels != wanted_channels
            or [r[1:] for r in rows] != [r[1:] for r in new_rows]):
        raise RuntimeError("Portable rewrite changed channel state or Playlist placement")

    with tempfile.TemporaryDirectory(prefix=".fl-mcp-portable-", dir=dest.parent) as scratch:
        stage = Path(scratch) / "copy"
        stage.mkdir()
        for digest, (source_wav, name) in content.items():
            if _beneath(source_wav, root) != source_wav:
                raise ValueError("Audio Clip path changed during copy")
            _copy_verified(source_wav, stage / name, digest)
        result_project = stage / _PROJECT
        result_project.write_bytes(updated)
        verified = inspect_portable_audio_copy(str(result_project))
        expected = {desc["channel"]: desc["sha256"] for desc in descriptions}
        if (not verified["audio_clip_links_pass"]
                or {r["channel"]: r["sha256"] for r in verified["clips"]} != expected
                or _read_project(str(source))[1] != raw):
            raise ValueError("Source changed or the portable copy did not match its preview")
        receipt = {"status": "audio_clip_copy_verified", "project": _PROJECT,
                   "project_sha256": verified["project_sha256"], **receipt}
        (stage / _RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        publish_media_bundle(stage, dest, _RECEIPT, _publish_no_replace)
    return {"directory": str(dest), **receipt}
