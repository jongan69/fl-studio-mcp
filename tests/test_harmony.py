import mido
import pytest

from fl_studio_mcp.tools.genre_midi import export_genre_midi
from fl_studio_mcp.tools.harmony import ChordBar, LeadNote, chord_pitches, closest_voicing


def notes(track):
    return [(x.channel, x.note, x.velocity) for x in track if x.type == "note_on" and x.velocity]


def test_smooth_inversion_preserves_color_and_uses_common_tone():
    before = (60, 64, 67, 71)
    target = chord_pitches(0, (0, 2, 4, 5, 7, 9, 11), ChordBar(6, "min7"), "lifted")
    voiced = closest_voicing(target, before)
    assert set(n % 12 for n in voiced) == {9, 0, 4, 7}
    assert sum(abs(a - b) for a, b in zip(before, voiced)) < 6
    assert voiced[:3] == before[:3]


def test_borrowed_chord_pedal_bass_and_lead_import_as_separate_notes(tmp_path):
    path = tmp_path / "lead.mid"
    result = export_genre_midi(
        "deep house", 123, str(path), "A", bars=4,
        progression=[ChordBar(1, "add9"), ChordBar(6, "maj7", 1)],
        voice_leading=True, melody=[LeadNote(.5, 1.25, 76, 94), LeadNote(3, .75, 81, 109)],
    )
    f = mido.MidiFile(path)
    assert result["voice_leading"]
    assert len(f.tracks) == 6
    assert f.tracks[-1].name == "Lead Melody"
    assert notes(f.tracks[-1]) == [(3, 76, 94), (3, 81, 109)]
    assert [p for _, p, _ in notes(f.tracks[2])] == [45] * 16
    assert {pitch % 12 for _, pitch, _ in notes(f.tracks[3])[:4]} == {9, 0, 4, 11}


@pytest.mark.parametrize("args", [
    {"progression": [ChordBar(0)]},
    {"progression": [ChordBar(1, "impossible")]},
    {"progression": [ChordBar(1, "maj7", 8)]},
    {"progression": [ChordBar(1)] * 3},
    {"melody": [LeadNote(31, 2, 69)]},
    {"melody": [LeadNote(0, 1, 69), LeadNote(.5, 1, 69)]},
    {"melody": [LeadNote(-1, 1, 69)]},
])
def test_bad_lead_or_chord_cannot_write(tmp_path, args):
    with pytest.raises(ValueError):
        export_genre_midi("deep house", 123, str(tmp_path / "bad.mid"), "A", **args)
    assert not list(tmp_path.iterdir())
