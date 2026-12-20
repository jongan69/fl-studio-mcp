import json
import shutil
import struct
import wave

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools.playlist import _parse
from fl_studio_mcp.tools.portable_audio import (
    inspect_portable_audio_copy,
    prepare_portable_audio_copy,
)


def wav(path, amplitude=221):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        w.writeframes(struct.pack("<h", amplitude) * 1000)
    return path


def project(path, links, *, extra_sampler=False):
    body = ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
    for i, name in enumerate(links):
        kind = 0 if extra_sampler and i == len(links) - 1 else 4
        body += ev(64, i) + ev(21, kind) + ev(196, (name + "\0").encode("utf-16le"))
    clips = b"".join(row(i * 384, i, i + 1) for i in range(len(links)) if not (
        extra_sampler and i == len(links) - 1
    ))
    body += ev(99, 0) + ev(233, clips)
    path.write_bytes(b"FLhd" + struct.pack("<IHHH", 6, 0, len(links), 96)
                     + b"FLdt" + struct.pack("<I", len(body)) + body)
    return path


def test_portable_copy_survives_relocation_and_dedupes(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    a = wav(original / "a.wav")
    b = wav(original / "b.wav", amplitude=342)
    src = project(original / "source.flp", [str(a), a.name, str(b)])
    old = src.read_bytes()
    preview = prepare_portable_audio_copy(str(src))
    assert preview["distinct_wavs"] == 2
    dest = tmp_path / "bundle"
    result = prepare_portable_audio_copy(str(src), output_directory=str(dest),
                                         preview_sha256=preview["preview_sha256"])
    assert result["status"] == "audio_clip_copy_verified"
    assert (dest / "audio-clip-bundle.json").is_file()
    assert len(list(dest.glob("*.wav"))) == 2
    assert src.read_bytes() == old
    assert [r[1:] for r in _parse(old)[2]] == [
        r[1:] for r in _parse((dest / "Project.flp").read_bytes())[2]
    ]
    moved = tmp_path / "clean-room"
    shutil.move(dest, moved)
    shutil.rmtree(original)
    audit = inspect_portable_audio_copy(str(moved / "Project.flp"))
    assert audit["audio_clip_links_pass"] and not audit["native_reopen_verified"]
    assert {r["channel"]: r["sha256"] for r in audit["clips"]} == {
        r["channel"]: r["sha256"] for r in result["clips"]
    }
    first = moved / result["clips"][0]["file"]
    first.unlink()
    broken = inspect_portable_audio_copy(str(moved / "Project.flp"))
    assert not broken["audio_clip_links_pass"]
    assert [r["status"] for r in broken["clips"]].count("missing") == 2


def test_absolute_and_symlink_never_pass_relative_audit(tmp_path):
    ext = wav(tmp_path / "a.wav")
    (tmp_path / "b.wav").symlink_to(ext)
    src = project(tmp_path / "source.flp", [str(ext), "b.wav", "../a.wav"])
    audit = inspect_portable_audio_copy(str(src))
    assert [r["status"] for r in audit["clips"]] == [
        "not_relative_portable", "unsupported_local_wav", "not_relative_portable",
    ]
    with pytest.raises(ValueError, match="symlink"):
        prepare_portable_audio_copy(str(src))


def test_external_media_needs_explicit_scope(tmp_path):
    assets = tmp_path / "media"
    assets.mkdir()
    a = wav(assets / "a.wav")
    song_dir = tmp_path / "song"
    song_dir.mkdir()
    src = project(song_dir / "source.flp", [str(a)])
    with pytest.raises(ValueError, match="outside"):
        prepare_portable_audio_copy(str(src))
    assert prepare_portable_audio_copy(str(src), media_root=str(assets))["distinct_wavs"] == 1


def test_stale_media_or_occupied_destination_cannot_publish(tmp_path):
    track = wav(tmp_path / "a.wav")
    src = project(tmp_path / "source.flp", [track.name])
    draft = prepare_portable_audio_copy(str(src))
    wav(track, amplitude=500)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="stale"):
        prepare_portable_audio_copy(str(src), output_directory=str(out),
                                     preview_sha256=draft["preview_sha256"])
    assert not out.exists()
    out.mkdir()
    previous = out / "existing.json"
    previous.write_text(json.dumps({"keep": True}))
    preview = prepare_portable_audio_copy(str(src))
    with pytest.raises(FileExistsError):
        prepare_portable_audio_copy(str(src), output_directory=str(out),
                                     preview_sha256=preview["preview_sha256"])
    assert json.loads(previous.read_text()) == {"keep": True}


def test_unhandled_sampler_paths_are_not_silently_omitted(tmp_path):
    src = project(tmp_path / "source.flp", ["a.wav", "b.wav"], extra_sampler=True)
    with pytest.raises(ValueError, match="Non-Audio Clip"):
        inspect_portable_audio_copy(str(src))
    with pytest.raises(ValueError, match="Non-Audio Clip"):
        prepare_portable_audio_copy(str(src))
