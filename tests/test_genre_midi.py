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


def test_full_section_form_changes_backing_without_moving_explicit_lead(tmp_path):
    from fl_studio_mcp.tools.genre_midi import EDMSection
    from fl_studio_mcp.tools.harmony import LeadNote

    path = tmp_path / "song.mid"
    form = [
        EDMSection("intro", 8, "Cold Open"), EDMSection("groove", 8),
        EDMSection("breakdown", 8, "Afterimage"),
        EDMSection("build", 8), EDMSection("drop", 16),
        EDMSection("breakdown", 8), EDMSection("outro", 8, mute_roles=("texture",)),
    ]
    out = export_genre_midi(
        "deep house", 128, str(path), "A", bars=64, sections=form,
        melody=[LeadNote(65.125, 1.75, 76), LeadNote(128.5, 1, 81, 104)],
    )
    midi = mido.MidiFile(path)
    markers = [(tick // BAR + 1, m.text) for tick, m in zip(
        accumulate(m.time for m in midi.tracks[0]), midi.tracks[0], strict=True,
    ) if m.type == "marker"]
    assert markers == [(1, "Cold Open"), (9, "Groove"), (17, "Afterimage"), (25, "Build"),
                       (33, "Drop"), (49, "Breakdown"), (57, "Outro")]
    assert out["seconds"] == pytest.approx(120, abs=.001)
    assert all(sum(m.time for m in track) == 64 * BAR for track in midi.tracks)
    drums, bass, harmony, texture, lead = [read_notes(track) for track in midi.tracks[1:]]
    assert not [n for n in drums if 16 * BAR <= n[0] < 24 * BAR]
    assert not [n for n in bass if 16 * BAR <= n[0] < 32 * BAR]
    assert not [n for n in texture if n[0] >= 56 * BAR]
    assert [n for n in harmony if 16 * BAR <= n[0] < 24 * BAR]
    assert [n for n in drums if 24 * BAR <= n[0] < 32 * BAR and n[2] == 38]
    assert not [n for n in drums if 32 * BAR - BAR // 8 <= n[0] < 32 * BAR]
    assert any(n[2] == 36 and n[0] == 32 * BAR for n in drums)
    assert [(n[0], n[2]) for n in lead] == [(31260, 76), (61680, 81)]


@pytest.mark.parametrize("type_of_error", ["unknown", "total", "role", "label"])
def test_invalid_form_creates_no_file(tmp_path, type_of_error):
    from fl_studio_mcp.tools.genre_midi import EDMSection

    sections = [EDMSection("intro", 4), EDMSection("drop", 4)]
    sections[1] = {
        "unknown": EDMSection("chorus", 4),
        "total": EDMSection("drop", 3),
        "role": EDMSection("drop", 4, mute_roles=("lead",)),
        "label": EDMSection("drop", 4, "Drop\nAgain"),
    }[type_of_error]
    path = tmp_path / "rejected.mid"
    with pytest.raises(ValueError):
        export_genre_midi("deep house", 128, str(path), "A", bars=8, sections=sections)
    assert not path.exists()
