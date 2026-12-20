import hashlib
import struct

import pytest
from test_playlist import ev, row

from fl_studio_mcp.tools import pattern_placement as p
from fl_studio_mcp.tools.playlist import inspect_saved_playlist


def fixture_flp(folder, name, *, placements=(), ppq=96, altered_template=False):
    body = ev(199, b"26.1.7.5421\0") + ev(17, 4) + ev(18, 4)
    body += ev(64, 0) + ev(21, 2)
    for pattern in (1, 2, 3):
        notes = struct.pack("<IHHIHH8B", 0, 0, 0, 384, 48 + pattern,
                            0, 120, 64, 0, 1, 64, 80, 0, 0)
        body += ev(65, pattern) + ev(224, notes)
    playlist = b"".join(row(start, 20480 + p, track, group=int(altered_template))
                        for start, p, track in placements)
    body += ev(99, 0) + ev(233, playlist)
    dst = folder / name
    dst.write_bytes(b"FLhd" + struct.pack("<IHHH", 6, 0, 1, ppq)
                    + b"FLdt" + struct.pack("<I", len(body)) + body)
    return dst


@pytest.fixture
def native_template(monkeypatch):
    monkeypatch.setattr(p, "_NEUTRAL_TAIL_SHA256", hashlib.sha256(bytes(74)).hexdigest())


def test_add_multiple_patterns_to_exact_bars_without_rewriting_notes(tmp_path, native_template):
    src = fixture_flp(tmp_path, "source.flp", placements=[(0, 3, 4)])
    donor = fixture_flp(tmp_path, "donor.flp", placements=[(0, 1, 1)])
    untouched = src.read_bytes()
    dst = tmp_path / "output.flp"
    req = [p.PatternPlacement(1, 1, 2, 1), p.PatternPlacement(2, 3, 1, 1)]
    preview = p.place_saved_note_patterns(str(src), str(donor), 1, req)
    assert preview["status"] == "preview" and not dst.exists()
    result = p.place_saved_note_patterns(str(src), str(donor), 1, req, str(dst), preview["preview_token"])
    assert result["status"] == "saved_copy_verified" and not result["native_reopen_verified"]
    assert src.read_bytes() == untouched
    read = inspect_saved_playlist(str(dst))
    assert [(c["track"], c["item_id"], c["position_ticks"], c["length_ticks"])
            for c in read["clips"]] == [(4, 3, 0, 384), (1, 1, 0, 768), (1, 2, 768, 384)]
    assert read["unplaced_note_pattern_count"] == 0
    with pytest.raises(FileExistsError):
        p.place_saved_note_patterns(str(src), str(donor), 1, req, str(dst), preview["preview_token"])


def test_token_binds_clip_length_and_rejects_unsafe_placement(tmp_path, native_template):
    src = fixture_flp(tmp_path, "source.flp", placements=[(0, 3, 1)])
    donor = fixture_flp(tmp_path, "donor.flp", placements=[(0, 1, 1)])
    out = tmp_path / "output.flp"
    valid = [p.PatternPlacement(2, 2, 1, 1)]
    preview = p.place_saved_note_patterns(str(src), str(donor), 1, valid)
    with pytest.raises(ValueError, match="overlap"):
        p.place_saved_note_patterns(str(src), str(donor), 1, [p.PatternPlacement(1, 1, 2, 1)])
    with pytest.raises(ValueError, match="unplaced"):
        p.place_saved_note_patterns(str(src), str(donor), 1, [p.PatternPlacement(3, 2, 2, 1)])
    with pytest.raises(ValueError, match="stale"):
        p.place_saved_note_patterns(str(src), str(donor), 1, [p.PatternPlacement(2, 2, 2, 1)],
                                    str(out), preview["preview_token"])
    assert not out.exists()


def test_rejects_non_neutral_and_wrong_ppq_donors(tmp_path, native_template):
    src = fixture_flp(tmp_path, "source.flp")
    grouped = fixture_flp(tmp_path, "grouped.flp", placements=[(0, 1, 1)], altered_template=True)
    odd_ppq = fixture_flp(tmp_path, "odd-ppq.flp", placements=[(0, 1, 1)], ppq=48)
    req = [p.PatternPlacement(1, 1, 1, 1)]
    with pytest.raises(ValueError, match="neutral"):
        p.place_saved_note_patterns(str(src), str(grouped), 1, req)
    with pytest.raises(ValueError, match="PPQ"):
        p.place_saved_note_patterns(str(src), str(odd_ppq), 1, req)
