import struct

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools.note_layer import _note_event, layer_saved_pattern_notes
from fl_studio_mcp.tools.note_transfer import _lane
from fl_studio_mcp.tools.playlist import _parse


def fixture(tmp, *, target_kind=2, populated=False, nonchronological=False):
    def note(tick, lane, pitch):
        return struct.pack("<IHHIHH8B", tick, 0, lane, 96, pitch, 0, 120, 64, 0, 1, 64, 80, 0, 0)

    body = ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
    body += ev(64, 0) + ev(21, 2) + ev(64, 1) + ev(21, target_kind)
    body += ev(64, 2) + ev(21, 2)
    notes = [note(0, 2, 66), note(0, 0, 41), note(96, 0, 45), note(96, 2, 61)]
    if populated:
        notes.append(note(144, 1, 43))
    if nonchronological:
        notes.reverse()
    body += ev(65, 1) + ev(224, b"".join(notes))
    body += ev(65, 2) + ev(224, note(384, 1, 36))
    body += ev(99, 0) + ev(233, row(0, 20481, 1) + row(768, 20482, 1))
    src = tmp / "native.flp"
    src.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 3, 96) + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return src


def test_layers_exact_notes_in_one_pattern_and_crosses_varint_boundary(tmp_path):
    src = fixture(tmp_path)
    before = src.read_bytes()
    dst = tmp_path / "new.flp"
    preview = layer_saved_pattern_notes(str(src), 1, 0, 1)
    assert not dst.exists()
    assert preview["copied_note_count"] == 2
    result = layer_saved_pattern_notes(str(src), 1, 0, 1, str(dst), preview["preview_token"])
    assert result["status"] == "saved_copy_verified"
    assert not result["native_reopen_verified"]
    after = dst.read_bytes()
    assert src.read_bytes() == before
    assert _lane(after, 1, 1) == _lane(before, 1, 0) == _lane(after, 1, 0)
    assert _lane(after, 1, 2) == _lane(before, 1, 2)
    assert _lane(after, 2, 1) == _lane(before, 2, 1)
    start1, _, end1 = _note_event(before, 1)
    start2, _, end2 = _note_event(after, 1)
    assert after[:18] == before[:18] and after[22:start2] == before[22:start1]
    assert after[end2:] == before[end1:]
    assert [r[1:] for r in _parse(after)[2]] == [r[1:] for r in _parse(before)[2]]
    with pytest.raises(FileExistsError):
        layer_saved_pattern_notes(str(src), 1, 0, 1, str(dst), preview["preview_token"])


@pytest.mark.parametrize(("overrides", "error"), [
    ({"target_kind": 4}, "native generator"),
    ({"populated": True}, "empty target"),
    ({"nonchronological": True}, "chronological"),
])
def test_refuses_unsupported_lanes(tmp_path, overrides, error):
    src = fixture(tmp_path, **overrides)
    with pytest.raises(ValueError, match=error):
        layer_saved_pattern_notes(str(src), 1, 0, 1)


def test_preview_bound_to_source_note_event_and_channels(tmp_path):
    src = fixture(tmp_path)
    dst = tmp_path / "new.flp"
    token = layer_saved_pattern_notes(str(src), 1, 0, 1)["preview_token"]
    with pytest.raises(ValueError, match="different channel"):
        layer_saved_pattern_notes(str(src), 1, 2, 1, str(dst), token)
    raw = bytearray(src.read_bytes())
    _, offset, _ = _note_event(raw, 1)
    raw[offset + 24 + 21] += 1
    src.write_bytes(raw)
    with pytest.raises(ValueError, match="stale"):
        layer_saved_pattern_notes(str(src), 1, 0, 1, str(dst), token)
    assert not dst.exists()
