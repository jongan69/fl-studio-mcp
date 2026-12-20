import struct

import pytest
from test_playlist import ev

from fl_studio_mcp.tools.note_transfer import verify_saved_note_transfer


def project(root, file, channel, *, ppq=96, velocity=80, duplicate=False, note_color=0):
    notes = struct.pack(
        "<IHHIHH8B", 0, 0, channel, 96, 33, 0, 120, 64, 0, note_color, 64, velocity, 0, 0,
    )
    notes += struct.pack(
        "<IHHIHH8B", 96, 0, channel, 96, 29, 0, 120, 64, 0, note_color, 64, 91, 0, 0,
    )
    body = b"".join([
        ev(199, b"26.1.7.5421\0"), ev(64, 0), ev(64, 1),
        ev(65, 1), ev(224, notes),
        ev(65, 2), ev(224, notes[:24]),  # Another pattern must not be compared.
    ])
    if duplicate:
        body += ev(65, 1) + ev(224, notes)
    out = root / file
    out.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 2, ppq)
        + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return str(out)


def test_verify_exact_saved_copy_ignores_only_channel(tmp_path):
    a, b = project(tmp_path, "a.flp", 0), project(tmp_path, "b.flp", 1)
    r = verify_saved_note_transfer(a, b, 1, 0, 1, 1)
    assert r["exact_transfer"] and r["source"]["notes"] == r["target"]["notes"] == 2
    assert r["source"]["note_content_sha256"] == r["target"]["note_content_sha256"]
    assert r["source"]["project_sha256"] != r["target"]["project_sha256"]


def test_detects_changed_velocity_and_missing_lane(tmp_path):
    a, b = project(tmp_path, "a.flp", 0), project(tmp_path, "b.flp", 1, velocity=82)
    assert not verify_saved_note_transfer(a, b, 1, 0, 1, 1)["exact_transfer"]
    assert not verify_saved_note_transfer(a, b, 1, 0, 3, 1)["exact_transfer"]
    with pytest.raises(ValueError, match="nonempty"):
        verify_saved_note_transfer(a, b, 3, 0, 1, 1)


def test_detects_ambiguous_note_events_and_ppq(tmp_path):
    a = project(tmp_path, "a.flp", 0)
    b = project(tmp_path, "b.flp", 1, duplicate=True)
    with pytest.raises(ValueError, match="Ambiguous"):
        verify_saved_note_transfer(a, b, 1, 0, 1, 1)
    c = project(tmp_path, "c.flp", 1, ppq=192)
    with pytest.raises(ValueError, match="same PPQ"):
        verify_saved_note_transfer(a, c, 1, 0, 1, 1)


def test_midi_import_marker_does_not_mask_channel_color_changes(tmp_path):
    a = project(tmp_path, "a.flp", 0, note_color=1)
    b = project(tmp_path, "b.flp", 1, note_color=129)
    result = verify_saved_note_transfer(a, b, 1, 0, 1, 1)
    assert result["performance_transfer"] and not result["exact_transfer"]
    assert result["comparison"] == "midi_import_marker_only"
    changed_color = project(tmp_path, "c.flp", 1, note_color=130)
    assert not verify_saved_note_transfer(a, changed_color, 1, 0, 1, 1)["performance_transfer"]
