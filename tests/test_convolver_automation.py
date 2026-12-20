import hashlib
import struct

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools import convolver_automation as c
from fl_studio_mcp.tools import convolver_link
from fl_studio_mcp.tools.automation import _envelope
from fl_studio_mcp.tools.playlist import _read_project


def projects(folder, monkeypatch, *, clean_lane=True, target_track=4):
    def write(path, body, count):
        path.write_bytes(b"FLhd" + struct.pack("<IHHH", 6, 0, count, 96)
                         + b"FLdt" + struct.pack("<I", len(body)) + body)
        return path

    head = ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
    src_body = head + ev(64, 0) + ev(21, 4)
    src_body += ev(99, 0) + ev(233, row(0, 0, 1 if clean_lane else 4))
    header, tail = b"\x03" + bytes(20), b"\0scratch convolver state"
    monkeypatch.setattr(convolver_link, "_STATE_WITHOUT_PATH",
                        {hashlib.sha256(header + tail).hexdigest()})
    src_body += (ev(236, bytes(12)) + ev(201, convolver_link._PLUGIN_NAME)
                 + ev(212, struct.pack("<I", target_track) + bytes(48))
                 + ev(155, 0) + ev(128, 0) + ev(41, 0)
                 + ev(213, header + bytes([len(convolver_link._STOCK)]) + convolver_link._STOCK + tail))
    src = write(folder / "source.flp", src_body, 1)
    link = bytearray(20)
    struct.pack_into("<H", link, 2, 0)
    struct.pack_into("<I", link, 8, c._DONOR_FADER_EVENT)
    env = bytearray(181)
    env[:17] = bytes.fromhex("0100000040000000000400000003000000")
    struct.pack_into("<I", env, 17, 2)
    struct.pack_into("<ddf4s", env, 21, 0, .8, 0, b"\0" * 4)
    struct.pack_into("<ddf4s", env, 45, 4, 0, 0, b"\0\0\0\x02")
    native = ev(21, 5) + ev(201, b"\0\0")
    monkeypatch.setattr(c, "_DONOR_INVARIANT_SHA256", hashlib.sha256(native).hexdigest())
    automation_row = bytearray(row(0, 0, 4))
    struct.pack_into("<ff", automation_row, 24, -1, -1)
    donor = write(folder / "donor.flp", head + ev(227, bytes(link)) + ev(64, 0)
                  + native + ev(203, "Insert 2 - Volume\0".encode("utf-16le"))
                  + ev(234, bytes(env)) + ev(99, 0) + ev(233, bytes(automation_row)), 1)
    return src, donor


def test_preview_and_attach_native_wet_ramp_to_fresh_copy(tmp_path, monkeypatch):
    src, donor = projects(tmp_path, monkeypatch)
    before = src.read_bytes()
    p = c.create_saved_convolver_wet_ramp(str(src), str(donor), 0)
    out = tmp_path / "wet.flp"
    result = c.create_saved_convolver_wet_ramp(str(src), str(donor), 0,
                                                output=str(out), preview_token=p["preview_token"])
    assert result["event_id"] == 0x71008001 and not result["native_reopen_verified"]
    assert result["channel"] == 1
    _, d = _read_project(str(out))
    assert _envelope(d, 1)[2:] == (.72, 0)
    assert src.read_bytes() == before
    with pytest.raises(FileExistsError):
        c.create_saved_convolver_wet_ramp(str(src), str(donor), 0, output=str(out),
                                           preview_token=p["preview_token"])


@pytest.mark.parametrize(("opts", "error"), [
    ({"clean_lane": False}, "occupied"),
    ({"target_track": 3}, "Insert 4"),
])
def test_unexpected_target_or_lane_held(tmp_path, monkeypatch, opts, error):
    src, donor = projects(tmp_path, monkeypatch, **opts)
    with pytest.raises(ValueError, match=error):
        c.create_saved_convolver_wet_ramp(str(src), str(donor), 0)


def test_changed_values_cannot_reuse_preview(tmp_path, monkeypatch):
    src, donor = projects(tmp_path, monkeypatch)
    p = c.create_saved_convolver_wet_ramp(str(src), str(donor), 0)
    out = tmp_path / "wet.flp"
    with pytest.raises(ValueError, match="stale"):
        c.create_saved_convolver_wet_ramp(str(src), str(donor), 0, final_value=.4,
                                           output=str(out), preview_token=p["preview_token"])
    assert not out.exists()
