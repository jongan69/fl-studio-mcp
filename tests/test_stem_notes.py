import hashlib
import json
import subprocess
import wave

import mido
import pytest

from fl_studio_mcp.tools import stem_notes as n


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x00\x00" * 44100)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_reviewed_midi_retains_source_times_and_shared_boundary(source, tmp_path):
    path, digest = source
    out = tmp_path / "reviewed.mid"
    rows = [n.ReviewedStemNote(.125, .5, 33), n.ReviewedStemNote(.5, .875, 33)]
    receipt = n.export_reviewed_stem_midi(str(path), digest, rows, str(out), 120)
    f = mido.MidiFile(out)
    actual = []
    tick = 0
    for m in f.tracks[0]:
        tick += m.time
        if m.type.startswith("note_"):
            actual.append((tick, m.type, m.note))
    assert actual == [
        (240, "note_on", 33), (960, "note_off", 33), (960, "note_on", 33),
        (1680, "note_off", 33),
    ]
    assert receipt["length_seconds"] == 1 and receipt["notes"] == 2
    with pytest.raises(FileExistsError):
        n.export_reviewed_stem_midi(str(path), digest, rows, str(out), 120)


@pytest.mark.parametrize("bad", ["digest", "overlap", "range", "bpm"])
def test_invalid_review_does_not_write(source, tmp_path, bad):
    path, digest = source
    rows = [n.ReviewedStemNote(.125, .5, 69), n.ReviewedStemNote(.5, .875, 69)]
    if bad == "digest":
        digest = "wrong"
    elif bad == "overlap":
        rows[-1] = n.ReviewedStemNote(.45, .8, 69)
    elif bad == "range":
        rows[-1] = n.ReviewedStemNote(.5, 1.1, 69)
    out = tmp_path / "refused.mid"
    with pytest.raises(ValueError):
        n.export_reviewed_stem_midi(str(path), digest, rows, str(out), 20 if bad == "bpm" else 140)
    assert not out.exists()


def test_model_draft_is_reviewable_but_never_produces_a_midi(source, tmp_path, monkeypatch):
    path, digest = source
    model = tmp_path / "model"
    model.write_bytes(b"test-weight")
    monkeypatch.setattr(n, "_config", lambda: (tmp_path / "runner", model))
    monkeypatch.setattr(n, "MODEL_HASH", hashlib.sha256(model.read_bytes()).hexdigest())

    def infer(argv, **kwargs):
        assert argv[1:3] == ["-I", str(n.Path(n.__file__).with_name("_pitch_worker.py"))]
        weights, stage = map(n.Path, (argv[3], argv[5]))
        assert weights.read_bytes() == model.read_bytes()
        assert kwargs["timeout"] == 180 and not kwargs.get("shell")
        row = {"start": .1, "end": .9, "midi": 36, "strength": .8, "bend_bins": [0, 1, 2]}
        stage.write_text(json.dumps([row]), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(n.subprocess, "run", infer)
    # The fake replaces subprocess.run globally. Give probe exact metadata without a worker.
    monkeypatch.setattr(n, "probe", lambda _: {
        "audio": {"codec_name": "pcm_s16le", "channels": 1, "sample_rate": "44100"},
        "format": {"format_name": "wav", "duration": "1"}, "path": str(path), "sha256": digest,
    })
    dest = tmp_path / "review"
    r = n.draft_stem_notes(str(path), str(dest))
    manifest = json.loads((dest / "stem-note-draft.json").read_text(encoding="utf-8"))
    assert [p.name for p in dest.iterdir()] == ["stem-note-draft.json"]
    assert r["review_required"] and r["note_count"] == 1
    assert "bend_bins" not in r["first_candidates"][0]
    assert manifest["notes"][0]["bend_bins"] == [0, 1, 2]
    page = n.list_stem_note_candidates(str(dest / "stem-note-draft.json"), digest, limit=1)
    assert page["notes"] == r["first_candidates"] and page["next_offset"] is None
    with pytest.raises(ValueError):
        n.list_stem_note_candidates(str(dest / "stem-note-draft.json"), "wrong")


def test_out_of_range_worker_data_is_refused():
    with pytest.raises(ValueError):
        n._validate([{"start": .4, "end": 1.5, "midi": 32, "strength": .9, "bend_bins": []}], 1)
