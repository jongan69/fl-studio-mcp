import struct

import pytest

from fl_studio_mcp.tools.automation import _SIMPLE_HEADER, set_saved_automation_end
from fl_studio_mcp.tools.playlist import _events, inspect_saved_playlist
from test_playlist import ev, row


def _fixture(path, *, groups=0, trim=-1, link=True, duplicate=False, tension=0):
    native_link = ev(227, bytes.fromhex("0000030000000000c01f807008000000d5010000"))
    points = (
        _SIMPLE_HEADER + struct.pack("<I", 2)
        + struct.pack("<ddf4s", 0, 0.75, 0, bytes(4))
        + struct.pack("<ddf4s", 4, 0.75, tension, b"\0\0\0\x02") + bytes(112)
    )
    placement = bytearray(row(0, 3, 4, group=groups))
    struct.pack_into("<ff", placement, 24, trim, -1)
    body = (
        ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
        + (native_link if link else b"")
        + ev(64, 3) + ev(21, 5)
        + ev(234, points) * (2 if duplicate else 1)
        + ev(99, 0) + ev(233, placement)
    )
    path.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 1, 96)
        + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return path


def test_value_only_saved_copy_and_link_survives(tmp_path):
    source = _fixture(tmp_path / "base.flp")
    original = source.read_bytes()
    dest = tmp_path / "sweep.flp"
    f = set_saved_automation_end
    assert inspect_saved_playlist(str(source))["clips"][0]["kind"] == "automation"
    p = f(str(source), 3, 0)
    assert p["status"] == "preview" and p["old_final_value"] == 0.75
    assert not dest.exists()
    r = f(str(source), 3, 0, str(dest), p["source_sha256"])
    assert not r["native_reopen_verified"]
    updated = dest.read_bytes()
    pos = next(pos for k, pos, _ in _events(original) if k == 234) + 53
    assert updated[:pos] == original[:pos] and updated[pos + 8:] == original[pos + 8:]
    assert updated[pos:pos + 8] == bytes(8)
    assert source.read_bytes() == original
    assert f(str(dest), 3, 0.25)["old_final_value"] == 0
    with pytest.raises(FileExistsError):
        f(str(source), 3, 0, str(dest), p["source_sha256"])


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"groups": 1}, "trimmed"), ({"trim": 0.5}, "trimmed"),
    ({"link": False}, "controller link"), ({"duplicate": True}, "one native automation"),
    ({"tension": 0.125}, "zero-tension"),
])
def test_unsupported_envelopes_refuse(tmp_path, kwargs, message):
    source = _fixture(tmp_path / "base.flp", **kwargs)
    with pytest.raises(ValueError, match=message):
        set_saved_automation_end(str(source), 3, 0)


def test_automation_rejects_stale_and_bad_input(tmp_path):
    source = _fixture(tmp_path / "base.flp")
    dest = tmp_path / "target.flp"
    with pytest.raises(ValueError, match="stale"):
        set_saved_automation_end(str(source), 3, 0, str(dest), "old")
    for invalid in (float("nan"), float("inf"), -0.2, 1.1, False):
        with pytest.raises(ValueError, match="normalized"):
            set_saved_automation_end(str(source), 3, invalid)
    assert not dest.exists()
