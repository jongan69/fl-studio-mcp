import struct

import pytest
from test_audio_relink import make_wav
from test_playlist import ev

from fl_studio_mcp.tools import audio_insert, playlist

# A generated layout-only fixture: no proprietary/native channel state shipped.
_EVENTS = audio_insert._CHANNEL_EVENTS


def src(tmp_path, stem, *, clip_len=384, tick=0, mixer_track=0, tempo=120000, nesting=b""):
    sample = make_wav(tmp_path / f"{stem}.wav", frames=96000)
    name = sample.stem
    audio_fields = {
        64: 0,
        21: 4,
        203: (name + "\0").encode("utf-16le"),
        196: (sample.name + "\0").encode("utf-16le"),
        201: b"\0\0",
        104: mixer_track,
        143: 0x0102,
    }
    channel = b"".join(ev(k, audio_fields.get(k, b"" if k >= 192 else 0)) for k in _EVENTS)
    rawrow = (
        struct.pack("<IHHIHH", tick, 20480, 0, clip_len, 499, 0)
        + bytes.fromhex("7800408040648080")
        + struct.pack("<ffI", -1.0, -1.0, 12)
        + bytes(52)
    )
    body = (
        ev(199, b"26.1.7.5421\0")
        + ev(17, 4)
        + ev(18, 4)
        + ev(156, tempo)
        + channel
        + nesting
        + ev(99, 0)
        + ev(233, rawrow)
        + ev(128, 0x00226688)
    )
    path = tmp_path / f"{stem}.flp"
    path.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 1, 96) + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return path


@pytest.fixture
def render(tmp_path, monkeypatch):
    proof = tmp_path / "synthetic-bounce.wav"
    def pretend(src, dest, *args, **kwargs):
        p = audio_insert.Path(dest)
        return {"technical_pass": bool(p.read_bytes().startswith(b"verified")),
                "render_sha256": audio_insert._digest_file(p)}

    monkeypatch.setattr(audio_insert, "verify_neutral_clip_render", pretend)
    proof.write_bytes(b"verified-timing-and-waveform")
    return str(proof)


def test_inserts_new_channel_without_reordering_or_mutating_existing_clip(tmp_path, render):
    project, donor = src(tmp_path, "target"), src(tmp_path, "donor")
    frames = 96000
    sample = make_wav(tmp_path / "new-stem.wav", frames=frames, value=2)
    out = tmp_path / "new.flp"
    raw = project.read_bytes()
    donor_raw = donor.read_bytes()
    kwargs = {
        "project": str(project),
        "donor_project": str(donor),
        "wav": str(sample),
        "target_bar": 6,
        "track": 5,
        "donor_render": render,
    }
    preview = audio_insert.insert_saved_audio_clip(**kwargs)
    assert preview["status"] == "preview" and preview["position_ticks"] == 1920
    assert preview["length_ticks"] == 384 and preview["new_channel"] == 1
    assert not out.exists()
    result = audio_insert.insert_saved_audio_clip(
        **kwargs, output=str(out), expected_preview_sha256=preview["preview_sha256"]
    )
    assert result["status"] == "saved_copy_verified" and not result["native_reopen_verified"]
    assert project.read_bytes() == raw and donor.read_bytes() == donor_raw
    copy = out.read_bytes()
    _, channels, rows = playlist._parse(copy)
    assert channels[1][196] == (str(sample.resolve()) + "\0").encode("utf-16le")
    old_row = playlist._parse(raw)[2][0][0]
    assert raw[old_row : old_row + 88] == copy[rows[0][0] : rows[0][0] + 88]
    assert rows[1][1:] == (1920, 1, 384, 5, 0)
    assert struct.unpack_from("<I", copy, rows[1][0] + 32)[0] == 13
    assert copy[-5:] == raw[-5:]
    with pytest.raises(FileExistsError):
        audio_insert.insert_saved_audio_clip(
            **kwargs, output=str(out), expected_preview_sha256=preview["preview_sha256"]
        )


def test_rejects_stale_sample_and_full_clip_overlap(tmp_path, render):
    project, donor = src(tmp_path, "target"), src(tmp_path, "donor")
    sample = make_wav(tmp_path / "new-stem.wav", frames=96000)
    args = (str(project), str(donor), str(sample))
    with pytest.raises(ValueError, match="overlap"):
        audio_insert.insert_saved_audio_clip(*args, target_bar=1, track=1, donor_render=render)
    p = audio_insert.insert_saved_audio_clip(*args, target_bar=1, track=2, donor_render=render)
    make_wav(sample, frames=96000, value=2)
    with pytest.raises(ValueError, match="stale"):
        audio_insert.insert_saved_audio_clip(
            *args,
            target_bar=1,
            track=2,
            donor_render=render,
            output=str(tmp_path / "out.flp"),
            expected_preview_sha256=p["preview_sha256"],
        )


def test_rejects_mismatched_span_foreign_donor_and_automation(tmp_path, render):
    project, donor = src(tmp_path, "target"), src(tmp_path, "donor", mixer_track=1)
    sample = make_wav(tmp_path / "new-stem.wav", frames=96000)
    args = (str(project), str(donor), str(sample))
    with pytest.raises(ValueError, match="Master route"):
        audio_insert.insert_saved_audio_clip(*args, target_bar=2, track=2, donor_render=render)
    src(tmp_path, "donor")
    make_wav(sample, frames=48123)
    with pytest.raises(ValueError, match="geometry"):
        audio_insert.insert_saved_audio_clip(*args, target_bar=2, track=2, donor_render=render)
    src(tmp_path, "target", nesting=ev(223, b"recorded-controller"))
    with pytest.raises(ValueError, match="recorded controllers"):
        audio_insert.insert_saved_audio_clip(*args, target_bar=2, track=2, donor_render=render)

def test_rejects_non_neutral_donor_bounce(tmp_path, render):
    project, donor = src(tmp_path, "target"), src(tmp_path, "donor")
    sample = make_wav(tmp_path / "new-stem.wav", frames=96000)
    audio_insert.Path(render).write_bytes(b"wrong-donor-waveform")
    with pytest.raises(ValueError, match="neutral waveform"):
        audio_insert.insert_saved_audio_clip(str(project), str(donor), str(sample), 2, 2, render)
