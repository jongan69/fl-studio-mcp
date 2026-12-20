import struct

import pytest

from fl_studio_mcp.tools.playlist import _parse, inspect_saved_playlist, move_audio_clip


def ev(k, payload):
    if k < 192:
        return bytes([k]) + int(payload).to_bytes(1 << (k // 64), "little")
    n = len(payload)
    size = bytearray()
    while n >= 128:
        size.append((n & 127) | 128)
        n >>= 7
    return bytes([k]) + bytes(size) + bytes([n]) + payload


def row(start, channel, track, n=384, group=0):
    return struct.pack("<IHHIHH", start, 20480, channel, n, 500 - track, group) + bytes(72)


def fixture(tmp, *, version=b"26.1.7.5421\0", grouped=False):
    body = (
        ev(199, version)
        + b"\xac\x01\x01\x00\xc0\x02\x40\x03"
        + ev(17, 4)
        + ev(18, 4)
        + ev(64, 0)
        + ev(21, 4)
        + ev(196, ("stem.wav" + "\0").encode("utf-16le"))
        + ev(99, 0)
        + ev(233, row(0, 0, 1, group=int(grouped)) + row(768, 0, 1))
    )
    path = tmp / "source.flp"
    path.write_bytes(
        b"FLhd" + struct.pack("<IHHH", 6, 0, 1, 96) + b"FLdt" + struct.pack("<I", len(body)) + body
    )
    return path


def test_move_patches_one_position_and_preserves_every_other_byte(tmp_path):
    source = fixture(tmp_path)
    original = source.read_bytes()
    output = tmp_path / "new.flp"
    preview = move_audio_clip(str(source), 1, 2)
    assert preview["status"] == "preview" and preview["to_tick"] == 384
    assert not output.exists()
    written = move_audio_clip(str(source), 1, 2, str(output), preview["source_sha256"])
    assert written["status"] == "saved_copy_verified"
    assert not written["native_reopen_verified"]
    updated = output.read_bytes()
    offset = _parse(original)[2][0][0]
    assert updated[:offset] + updated[offset + 4 :] == original[:offset] + original[offset + 4 :]
    assert struct.unpack_from("<I", updated, offset)[0] == 384
    assert source.read_bytes() == original
    with pytest.raises(FileExistsError):
        move_audio_clip(str(source), 1, 2, str(output), preview["source_sha256"])


def test_playlist_fails_closed(tmp_path):
    source = fixture(tmp_path)
    output = tmp_path / "new.flp"
    with pytest.raises(ValueError, match="stale"):
        move_audio_clip(str(source), 1, 2, str(output), "wrong")
    with pytest.raises(ValueError, match="overlaps"):
        move_audio_clip(str(source), 1, 3)
    preview = move_audio_clip(str(source), 1, 2)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="sibling"):
        move_audio_clip(str(source), 1, 2, str(other / "new.flp"), preview["source_sha256"])
    with pytest.raises(ValueError, match="ungrouped"):
        move_audio_clip(str(fixture(tmp_path, grouped=True)), 1, 2)
    with pytest.raises(ValueError, match="verified FL"):
        move_audio_clip(str(fixture(tmp_path, version=b"26.2.0\0")), 1, 2)
    assert not output.exists()


def test_saved_playlist_exposes_stable_one_based_indices(tmp_path):
    source = fixture(tmp_path)
    page = inspect_saved_playlist(str(source), limit=1)
    assert page["clip_count"] == 2 and page["next_offset"] == 1
    assert page["clips"][0]["clip_index"] == 1
    assert page["clips"][0]["kind"] == "audio"
    second = inspect_saved_playlist(str(source), offset=page["next_offset"], limit=1)
    assert second["clips"][0]["clip_index"] == 2
    assert second["clips"][0]["start_bar"] == 3
    assert second["next_offset"] is None


def with_initial_meter(path, *, tick=0, numerator=4, denominator=4, duplicate=False):
    data = path.read_bytes()
    start = data.index(ev(64, 0), 30)
    # Pattern metadata already closed the project header, prior to the Playlist.
    mark = ev(148, 0x08000000 | tick) + ev(33, numerator) + ev(34, denominator)
    updated = (data[:start] + ev(65, 1) + mark * (2 if duplicate else 1)
               + ev(224, b"\0" * 24) + data[start:])
    path.write_bytes(updated[:18] + struct.pack("<I", len(updated) - 22) + updated[22:])
    return path


def test_midi_import_initial_44_is_readable_but_does_not_enable_writes(tmp_path):
    path = with_initial_meter(fixture(tmp_path))
    result = inspect_saved_playlist(str(path))
    assert result["clip_count"] == 2
    assert result["unplaced_note_pattern_count"] == 1
    assert result["unplaced_note_pattern_ids"] == [1]
    with pytest.raises(ValueError, match="time-signature"):
        move_audio_clip(str(path), 1, 2)


@pytest.mark.parametrize("options", [
    {"tick": 384}, {"numerator": 3}, {"denominator": 8}, {"duplicate": True},
])
def test_inspection_refuses_changed_or_ambiguous_meter(tmp_path, options):
    with pytest.raises(ValueError, match="marker"):
        inspect_saved_playlist(str(with_initial_meter(fixture(tmp_path), **options)))
