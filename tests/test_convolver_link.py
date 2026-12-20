import hashlib
import struct
import wave

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools import convolver_link as c
from fl_studio_mcp.tools.playlist import _read_project


def fixture(root, monkeypatch, *, extra=False, altered=False):
    header = b"\x03" + bytes(20)
    tail = b"\0" + b"verified-trailer"
    mask = hashlib.sha256(header + tail).hexdigest()
    monkeypatch.setattr(c, "_STATE_WITHOUT_PATH", {mask})
    info = (ev(236, bytes(12)) + ev(201, c._PLUGIN_NAME) + ev(212, bytes(52))
            + ev(155, 0) + ev(128, 0) + ev(41, 0))
    info += ev(213, header + bytes([len(c._STOCK)]) + c._STOCK + tail + (b"x" if altered else b""))
    body = (ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
            + ev(64, 0) + ev(21, 2) + ev(99, 0) + ev(233, row(0, 20481, 1))
            + info + (info if extra else b""))
    p = root / "fixture.flp"
    p.write_bytes(b"FLhd" + struct.pack("<IHHH", 6, 0, 1, 96)
                  + b"FLdt" + struct.pack("<I", len(body)) + body)
    return p


def owned_wav(p, value=18000):
    with wave.open(str(p), "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", ""))
        w.writeframes(struct.pack("<hh", value, value) + bytes(4000))
    return p


def test_variable_length_path_changes_only_the_target_state(tmp_path, monkeypatch):
    src = fixture(tmp_path, monkeypatch)
    ir = owned_wav(tmp_path / "ir.wav")
    before = src.read_bytes()
    p = c.relink_saved_convolver_impulse(str(src), str(ir))
    dest = tmp_path / "copy.flp"
    r = c.relink_saved_convolver_impulse(str(src), str(ir), str(dest), p["preview_sha256"])
    assert r["status"] == "saved_copy_verified" and not r["native_reopen_verified"]
    assert src.read_bytes() == before
    changed = _read_project(str(dest))[1]
    assert c._slot(changed)[3] == str(ir).encode()
    assert not c._STOCK in changed
    with pytest.raises(FileExistsError):
        c.relink_saved_convolver_impulse(str(src), str(ir), str(dest), p["preview_sha256"])


@pytest.mark.parametrize("opts", [{"extra": True}, {"altered": True}])
def test_ambiguous_or_unknown_plugin_guard_refuses_state(tmp_path, monkeypatch, opts):
    src = fixture(tmp_path, monkeypatch, **opts)
    ir = owned_wav(tmp_path / "probe.wav")
    with pytest.raises(ValueError, match="qualified scratch"):
        c.relink_saved_convolver_impulse(str(src), str(ir))


def test_preview_is_invalidated_when_the_impulse_changes(tmp_path, monkeypatch):
    src = fixture(tmp_path, monkeypatch)
    ir = owned_wav(tmp_path / "probe.wav")
    p = c.relink_saved_convolver_impulse(str(src), str(ir))
    owned_wav(ir, 1000)
    dest = tmp_path / "copy.flp"
    with pytest.raises(ValueError, match="stale"):
        c.relink_saved_convolver_impulse(str(src), str(ir), str(dest), p["preview_sha256"])
    assert not dest.exists()


def test_relative_impulse_must_be_a_real_sibling(tmp_path, monkeypatch):
    src = fixture(tmp_path, monkeypatch)
    ir = owned_wav(tmp_path / "room.wav")
    p = c.relink_saved_convolver_impulse(str(src), str(ir), sibling_relative=True)
    out = tmp_path / "portable.flp"
    result = c.relink_saved_convolver_impulse(
        str(src), str(ir), str(out), p["preview_sha256"], sibling_relative=True,
    )
    assert result["new_impulse"] == "room.wav"
    assert c._slot(out.read_bytes())[3] == b"room.wav"
    other = tmp_path / "elsewhere"
    other.mkdir()
    external = owned_wav(other / "remote.wav")
    with pytest.raises(ValueError, match="sibling"):
        c.relink_saved_convolver_impulse(str(src), str(external), sibling_relative=True)
    linked = tmp_path / "alias.wav"
    linked.symlink_to(ir)
    with pytest.raises(ValueError, match="sibling"):
        c.relink_saved_convolver_impulse(str(src), str(linked), sibling_relative=True)
