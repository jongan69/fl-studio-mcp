import hashlib
import struct
import wave

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools import ring_sidechain as rig


def setup(tmp, monkeypatch):
    head = ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
    head += ev(64, 0) + ev(21, 0)
    canonical = body = head
    for c in (1, 2):
        inc = ev(64, c) + ev(21, 4)
        name = f"{c}.wav"
        body += inc + ev(196, (name + "\0").encode("utf-16le"))
        canonical += inc + ev(196, b"\0\0")
        with wave.open(str(tmp / name), "wb") as output:
            output.setparams((2, 2, 44100, 88200, "NONE", "not compressed"))
            output.writeframes(bytes(88200 * 4))
    tail = (ev(99, 0) + ev(233, row(0, 1, 1) + row(0, 2, 2))
            + ev(236, bytes(12)) + ev(201, rig._NAME) + ev(212, bytes(52))
            + ev(155, 0) + ev(128, 0) + ev(41, 0) + ev(213, bytes(52)))
    body += tail
    monkeypatch.setattr(rig, "_LAYOUT_SHA256", hashlib.sha256(canonical + tail).hexdigest())
    p = tmp / "template.flp"
    p.write_bytes(b"FLhd" + struct.pack("<IHHH", 6, 0, 3, 96)
                  + b"FLdt" + struct.pack("<I", len(body)) + body)
    return p


def test_selection_updates_only_one_byte_and_refuses_replacement(tmp_path, monkeypatch):
    p = setup(tmp_path, monkeypatch)
    before = p.read_bytes()
    a = rig.select_saved_ring_sidechain(str(p))
    out = tmp_path / "selected.flp"
    rig.select_saved_ring_sidechain(str(p), str(out), a["preview_token"])
    assert before == p.read_bytes()
    assert out.read_bytes() == before[:-4] + b"\1\0\0\0"
    with pytest.raises(FileExistsError):
        rig.select_saved_ring_sidechain(str(p), str(out), a["preview_token"])
    with pytest.raises(ValueError, match="already selected"):
        rig.select_saved_ring_sidechain(str(out))


def test_layout_and_source_bytes_are_pinned(tmp_path, monkeypatch):
    p = setup(tmp_path, monkeypatch)
    a = rig.select_saved_ring_sidechain(str(p))
    target = tmp_path / "2.wav"
    data = target.read_bytes()
    target.write_bytes(data[:-1] + b"\x01")
    with pytest.raises(ValueError, match="stale"):
        rig.select_saved_ring_sidechain(str(p), str(tmp_path / "stale.flp"),
                                         a["preview_token"])
    data = p.read_bytes()
    p.write_bytes(data[:-5] + b"\1" + data[-4:])
    with pytest.raises(ValueError, match="topology"):
        rig.select_saved_ring_sidechain(str(p))
    assert not (tmp_path / "stale.flp").exists()
