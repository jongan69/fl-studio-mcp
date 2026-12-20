import errno
import struct
import wave

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools import playlist


def make_wav(path, *, rate=48000, channels=2, frames=480, bits=16, value=1):
    with wave.open(str(path), "wb") as f:
        f.setparams((channels, bits // 8, rate, 0, "NONE", "not compressed"))
        f.writeframes(bytes([value]) * frames * channels * (bits // 8))
    return path


def project(tmp_path, *, group=0, shared=False, link="original.wav"):
    body = (
        ev(199, b"26.1.7.5421\0")
        + ev(17, 4)
        + ev(18, 4)
        + ev(64, 1)
        + ev(21, 4)
        + ev(196, (link + "\0").encode("utf-16le"))
        + ev(64, 6)
        + ev(21, 4)
        + ev(196, "other.wav\0".encode("utf-16le"))
        + ev(99, 0)
        + ev(233, row(192, 1, 2, group=group) + row(768, 1 if shared else 6, 1))
    )
    path = tmp_path / "test.flp"
    path.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 2, 96) + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return path


def test_preview_and_apply_only_change_exact_link_event_and_chunk_length(tmp_path):
    source = project(tmp_path)
    original = make_wav(tmp_path / "original.wav")
    replacement = make_wav(tmp_path / ("replacement" * 10 + ".wav"), value=2, bits=24)
    dest = tmp_path / "new.flp"
    raw = source.read_bytes()
    preview = playlist.relink_audio_clip(str(source), 1, str(replacement))
    assert preview["status"] == "preview" and not dest.exists()
    assert preview["replacement"]["frames"] == 480
    assert preview["replacement"]["channels"] == 2
    assert preview["replacement"]["sample_rate"] == 48000
    assert preview["original"]["bits_per_sample"] == 16
    assert preview["replacement"]["bits_per_sample"] == 24
    assert preview["original"]["path"] == str(original.resolve())
    apply = playlist.relink_audio_clip(
        str(source), 1, str(replacement), str(dest), preview["preview_sha256"]
    )
    assert apply["status"] == "saved_copy_verified"
    assert not apply["native_reopen_verified"]
    marker = ev(196, "original.wav\0".encode("utf-16le"))
    new_link = ev(196, (str(replacement.resolve()) + "\0").encode("utf-16le"))
    want = raw[22:].replace(marker, new_link, 1)
    assert dest.read_bytes() == raw[:18] + struct.pack("<I", len(want)) + want
    assert source.read_bytes() == raw
    before = playlist.inspect_saved_playlist(str(source))["clips"]
    after = playlist.inspect_saved_playlist(str(dest))["clips"]
    assert after == [{**before[0], "sample": str(replacement.resolve())}, before[1]]
    with pytest.raises(FileExistsError):
        playlist.relink_audio_clip(
            str(source), 1, str(replacement), str(dest), preview["preview_sha256"]
        )


@pytest.mark.parametrize("kwargs", [{"rate": 44100}, {"channels": 1}, {"frames": 481}])
def test_geometry_must_match(tmp_path, kwargs):
    source = project(tmp_path)
    make_wav(tmp_path / "original.wav")
    replacement = make_wav(tmp_path / "replacement.wav", **kwargs)
    with pytest.raises(ValueError, match="must match"):
        playlist.relink_audio_clip(str(source), 1, str(replacement))


@pytest.mark.parametrize("changed", ["project", "original", "replacement", "different path"])
def test_preview_binds_project_and_both_samples(tmp_path, changed):
    source = project(tmp_path)
    original = make_wav(tmp_path / "original.wav")
    replacement = make_wav(tmp_path / "replacement.wav")
    preview = playlist.relink_audio_clip(str(source), 1, str(replacement))
    if changed == "project":
        data = source.read_bytes().replace(
            "other.wav".encode("utf-16le"), "third.wav".encode("utf-16le")
        )
        source.write_bytes(data)
    elif changed == "original":
        make_wav(original, value=3)
    elif changed == "replacement":
        make_wav(replacement, value=4)
    else:
        replacement = make_wav(tmp_path / "second.wav")
    dest = tmp_path / "must-not-exist.flp"
    with pytest.raises(ValueError, match="stale"):
        playlist.relink_audio_clip(
            str(source), 1, str(replacement), str(dest), preview["preview_sha256"]
        )
    assert not dest.exists()


def test_rejects_grouped_shared_non_sibling_and_truncated_wav(tmp_path):
    make_wav(tmp_path / "original.wav")
    replacement = make_wav(tmp_path / "another.wav")
    with pytest.raises(ValueError, match="ungrouped"):
        playlist.relink_audio_clip(str(project(tmp_path, group=2)), 1, str(replacement))
    with pytest.raises(ValueError, match="shared"):
        playlist.relink_audio_clip(str(project(tmp_path, shared=True)), 1, str(replacement))
    source = project(tmp_path)
    preview = playlist.relink_audio_clip(str(source), 1, str(replacement))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with pytest.raises(ValueError, match="sibling"):
        playlist.relink_audio_clip(
            str(source),
            1,
            str(replacement),
            str(elsewhere / "other.flp"),
            preview["preview_sha256"],
        )
    replacement.write_bytes(replacement.read_bytes()[:-2])
    with pytest.raises(ValueError, match="complete RIFF"):
        playlist.relink_audio_clip(str(source), 1, str(replacement))


def test_exfat_publication_preserves_existing_file(tmp_path, monkeypatch):
    def no_links(*_):
        raise OSError(errno.ENOTSUP, "No hard links")

    monkeypatch.setattr(playlist.os, "link", no_links)
    dest = tmp_path / "new.flp"
    playlist._publish_relink(dest, b"first")
    with pytest.raises(FileExistsError):
        playlist._publish_relink(dest, b"second")
    assert dest.read_bytes() == b"first"


def test_24_bit_extensible_matches_classic_stereo_but_rejects_float(tmp_path):
    source = project(tmp_path)
    make_wav(tmp_path / "original.wav")
    replacement = tmp_path / "replacement.wav"

    def extensible(subtype):
        signature = bytes.fromhex(f"{subtype:02x}00000000001000800000aa00389b71")
        fmt = struct.pack("<HHIIHHHHI", 0xFFFE, 2, 48000, 288000, 6, 24, 22, 24, 3)
        raw = b"fmt " + struct.pack("<I", 40) + fmt + signature
        raw += b"data" + struct.pack("<I", 2880) + bytes(2880)
        replacement.write_bytes(b"RIFF" + struct.pack("<I", len(raw) + 4) + b"WAVE" + raw)

    extensible(1)
    ready = playlist.relink_audio_clip(str(source), 1, str(replacement))
    assert ready["replacement"]["channel_mask"] == 3
    extensible(3)
    with pytest.raises(ValueError, match="integer PCM"):
        playlist.relink_audio_clip(str(source), 1, str(replacement))
