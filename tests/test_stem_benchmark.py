"""The operator benchmark must preserve provenance and refuse invalid references."""

import importlib.util
import json
import shutil
import struct
import wave
from pathlib import Path

import pytest

from fl_studio_mcp.tools.stem_separation import ROLES, _sha256

spec = importlib.util.spec_from_file_location(
    "benchmark_stems", Path(__file__).resolve().parents[1] / "scripts" / "benchmark_stems.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def _wav(path, values):
    with wave.open(str(path), "wb") as dst:
        dst.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        dst.writeframes(struct.pack(f"<{len(values)}h", *values))


def _fixture(root, name, gain):
    folder = root / name
    folder.mkdir()
    tracks = [[gain * (1 if (i >> k) & 1 else -1) for i in range(96)] for k in range(4)]
    for role, track in zip(ROLES, tracks, strict=True):
        _wav(folder / f"ref-{role}.wav", track)
    _wav(folder / "mix.wav", [sum(row) for row in zip(*tracks, strict=True)])
    return folder


def _separate(src, dest, backend):
    target, source = Path(dest), Path(src)
    target.mkdir()
    stems = {}
    for role in ROLES:
        out = target / f"{role}.wav"
        shutil.copyfile(source.parent / f"ref-{role}.wav", out)
        stems[role] = {"sha256": _sha256(out)}
    return {"source_sha256": _sha256(source), "model_sha256": backend, "technical": {},
            "stems": stems}


def test_exact_estimates_are_not_counted_as_finite_or_overwritten(tmp_path, monkeypatch):
    a, b = _fixture(tmp_path, "house", 120), _fixture(tmp_path, "dnb", 144)
    monkeypatch.setattr(bench, "separate_stems", _separate)
    dest = tmp_path / "out"
    report = bench.benchmark([a, b], dest)
    assert json.loads((dest / "benchmark.json").read_text()) == report
    assert len(report["runs"]) == 4
    assert report["runs"][0]["scores"]["bass"]["estimate"]["sample_exact"]
    assert report["summary"]["spleeter"]["bass"] == {
        "fixture_count": 2, "finite_scores": 0, "median_si_sdr_db": None,
    }
    with pytest.raises(FileExistsError):
        bench.benchmark([a, b], dest)


def test_reference_reconstruction_is_checked_before_creating_output(tmp_path):
    a, b = _fixture(tmp_path, "house", 120), _fixture(tmp_path, "dnb", 144)
    _wav(b / "ref-bass.wav", [9999] * 96)
    dest = tmp_path / "out"
    with pytest.raises(ValueError, match="stem sum"):
        bench.benchmark([a, b], dest)
    assert not dest.exists()


def test_result_does_not_publish_if_reference_changes(tmp_path, monkeypatch):
    a, b = _fixture(tmp_path, "house", 120), _fixture(tmp_path, "dnb", 144)

    def changed(src, dest, backend):
        receipt = _separate(src, dest, backend)
        _wav(Path(src).parent / "ref-bass.wav", [0, 5, 6, 7] * 24)
        return receipt

    monkeypatch.setattr(bench, "separate_stems", changed)
    dest = tmp_path / "out"
    with pytest.raises(RuntimeError, match="changed"):
        bench.benchmark([a, b], dest)
    assert not (dest / "benchmark.json").exists()


def test_selected_model_comparison_does_not_invoke_defaults(tmp_path, monkeypatch):
    a, b = _fixture(tmp_path, "house", 120), _fixture(tmp_path, "dnb", 144)
    monkeypatch.setattr(bench, "separate_stems", _separate)
    report = bench.benchmark([a, b], tmp_path / "out", ("htdemucs_ft",))
    assert set(report["summary"]) == {"htdemucs_ft"}
    assert [r["backend"] for r in report["runs"]] == ["htdemucs_ft", "htdemucs_ft"]
    with pytest.raises(ValueError, match="distinct"):
        bench.benchmark([a, b], tmp_path / "no-output", ("htdemucs", "htdemucs"))
    assert not (tmp_path / "no-output").exists()
