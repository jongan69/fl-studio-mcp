import json

import mido
import pytest

from fl_studio_mcp.tools.midi_sections import export_marked_midi_sections


def score(path, *, sustain=False, marker_tick=3840, ambiguous=False, controller=False):
    f = mido.MidiFile(type=1, ticks_per_beat=480)
    t = f.add_track("Tempo")
    t.append(mido.MetaMessage("set_tempo", tempo=468750))
    t.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    for delta, label in ((0, "Cold Open"), (marker_tick, "Breakdown"),
                         (7680 - marker_tick, "Drop")):
        t.append(mido.MetaMessage("marker", text=label, time=delta))
    t.append(mido.MetaMessage("end_of_track", time=3840))
    for name, channel, pitch in (("Pads", 0, 53), ("Lead", 1, 74)):
        t = f.add_track(name)
        if controller:
            t.append(mido.Message("control_change", channel=channel, control=64, value=127))
        events = [(1750, "note_on", 80), (3841 if sustain else 3840, "note_off", 27),
                  (4000, "note_on", 92), (4200, "note_on", 0),
                  (7680, "note_on", 93), (8200, "note_off", 1)]
        if ambiguous:
            events.insert(1, (1760, "note_on", 85))
        prev = 0
        for tick, kind, velocity in events:
            t.append(mido.Message(kind, channel=channel, note=pitch,
                                  velocity=velocity, time=tick - prev))
            prev = tick
        t.append(mido.MetaMessage("end_of_track", time=11520 - prev))
    f.save(path)
    return path


def test_splits_without_retriggering_boundary_notes_and_keeps_release_velocity(tmp_path):
    src = score(tmp_path / "source.mid")
    out = tmp_path / "out"
    before = src.read_bytes()
    result = export_marked_midi_sections(str(src), str(out))
    assert src.read_bytes() == before
    assert result["exact_note_reconstruction"] and result["bars"] == 6
    assert result["native_placement_verified"] is False
    assert [s["start_bar"] for s in result["sections"]] == [1, 3, 5]
    assert result["total_notes"] == 6
    assert json.loads((out / "arrangement.json").read_text())["total_notes"] == 6
    first = mido.MidiFile(out / "Section-01.mid")
    assert any([m.type, m.velocity] == ["note_off", 27] for m in first.tracks[1]
               if m.type in ("note_off", "note_on"))
    second = mido.MidiFile(out / "Section-02.mid")
    assert [(m.time, m.velocity) for m in second.tracks[1] if m.type == "note_on"] == [
        (160, 92), (200, 0),
    ]
    with pytest.raises(FileExistsError):
        export_marked_midi_sections(str(src), str(out))


def test_reports_grouped_boundary_when_a_note_spills_into_next_section(tmp_path):
    src = score(tmp_path / "source.mid", sustain=True)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="Sustained notes"):
        export_marked_midi_sections(str(src), str(out), merge_sustains=False)
    assert not out.exists()
    r = export_marked_midi_sections(str(src), str(out))
    assert r["sustain_boundaries_grouped"] == [{"bar": 3, "label": "Breakdown"}]
    assert [s["start_bar"] for s in r["sections"]] == [1, 5]
    assert r["sections"][0]["labels"] == ["Cold Open", "Breakdown"]
    assert r["total_notes"] == 6


@pytest.mark.parametrize(("options", "message"), [
    ({"marker_tick": 2001}, "bar-aligned"),
    ({"ambiguous": True}, "unambiguously"),
    ({"controller": True}, "controllers"),
])
def test_withholds_unsupported_inputs_instead_of_altering_music(tmp_path, options, message):
    src = score(tmp_path / "source.mid", **options)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match=message):
        export_marked_midi_sections(str(src), str(out))
    assert not out.exists()
