from collections import Counter
from itertools import accumulate

import mido
import pytest

from fl_studio_mcp.tools.genre_blend import PROFILES
from fl_studio_mcp.tools.genre_midi import BAR, export_genre_midi


def read_notes(track):
    return [
        (tick, m.channel, m.note, m.velocity)
        for tick, m in zip(accumulate(m.time for m in track), track)
        if m.type == "note_on" and m.velocity
    ]


def test_role_only_ab_keeps_timing_and_other_lanes(tmp_path):
    a, b = (tmp_path / f"{name}.mid" for name in "ab")
    params = {"anchor": "deep house", "project_bpm": 123, "tonic": "A",
              "secondary": ["melodic dubstep", "trouse"]}
    export_genre_midi(output=str(a), **params)
    result = export_genre_midi(
        output=str(b), **params, role_sources={"harmony": "melodic dubstep", "texture": "trouse"}
    )
    first, second = [mido.MidiFile(path) for path in (a, b)]
    assert first.type == second.type == 1
    assert first.tracks[0] == second.tracks[0]
    assert all(read_notes(first.tracks[i]) == read_notes(second.tracks[i]) for i in (1, 2))
    assert all(read_notes(first.tracks[i]) != read_notes(second.tracks[i]) for i in (3, 4))
    assert result["seconds"] == pytest.approx(8 * 4 * 60 / 123, abs=0.001)


@pytest.mark.parametrize("style,profile", PROFILES.items())
def test_all_profiles_produce_bounded_balanced_midi(tmp_path, style, profile):
    path = tmp_path / "sketch.mid"
    fallback = (
        {"secondary": ["deep house"], "role_sources": {"drums": "deep house"}}
        if profile.feel == "unspecified" else {}
    )
    result = export_genre_midi(style, 140, str(path), "B", "major", 16, **fallback)
    file = mido.MidiFile(path)
    for track in file.tracks[1:]:
        active = Counter()
        assert sum(m.time for m in track) == 16 * BAR
        for m in track:
            if m.type in ("note_on", "note_off"):
                active[m.note] += 1 if m.type == "note_on" and m.velocity else -1
                assert active[m.note] in (0, 1)
        assert all(n == 0 for n in active.values())
    assert result["tracks"]["drums"]["notes"] > 0
    assert bool(result["tracks"]["bass"]["notes"]) == (style != "hardstyle")


def test_export_refuses_overwrite_and_dangling_link(tmp_path):
    existing = tmp_path / "existing.mid"
    existing.write_bytes(b"preserve")
    dangling = tmp_path / "dangling.mid"
    missing = tmp_path / "missing.mid"
    dangling.symlink_to(missing)
    for path in (existing, dangling):
        with pytest.raises(FileExistsError):
            export_genre_midi("trap", 140, str(path), "Bb")
    assert existing.read_bytes() == b"preserve"
    assert dangling.is_symlink() and not missing.exists()
    assert not list(tmp_path.glob(".genre-midi-*"))


def test_no_output_on_unspecified_grid_or_wrong_suffix(tmp_path):
    with pytest.raises(ValueError, match="Assign drums"):
        export_genre_midi("edm remix", 123, str(tmp_path / "new.mid"), "A")
    with pytest.raises(ValueError, match=r"imports \.mid"):
        export_genre_midi("trap", 140, str(tmp_path / "new.midi"), "A")
    assert not list(tmp_path.iterdir())
