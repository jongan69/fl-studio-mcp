import hashlib
import json
import subprocess
import wave
from pathlib import Path
from struct import pack

import pytest

from fl_studio_mcp.tools import stem_separation as stem


def wav(path: Path, sample: int, frames: int = 300, rate: int = 44_100):
    with wave.open(str(path), "wb") as f:
        f.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes(pack("<hh", sample, -sample) * frames)


def fake_infer(exe, model, source, stage):
    for name, sample in zip(stem.ROLES, [1024, 512, 256, 208]):
        wav(stage / f"{name}.wav", sample)


@pytest.fixture
def project(tmp_path, monkeypatch):
    src, out = tmp_path / "song.wav", tmp_path / "stems"
    wav(src, 2000)
    monkeypatch.setattr(stem, "_configuration", lambda: (Path("/python"), Path("/model")))
    monkeypatch.setattr(stem, "_infer", fake_infer)
    return src, out


def test_atomic_bundle_exact_reconstruction_and_artifact_hashes(project):
    src, out = project
    result = stem.separate_stems(str(src), str(out))
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["technical"] == {
        "frames": 300,
        "channels": 2,
        "sample_rate": 44_100,
        "reconstruction_snr_db": None,
        "reconstruction_exact": True,
    }
    assert manifest["source_sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert result["audition_required"] is True
    for role, artifact in manifest["stems"].items():
        assert hashlib.sha256((out / f"{role}.wav").read_bytes()).hexdigest() == artifact["sha256"]
    with pytest.raises(FileExistsError):
        stem.separate_stems(str(src), str(out))


@pytest.mark.parametrize("failure", ["missing", "unaligned", "unrelated", "timeout", "source_edit"])
def test_never_publish_invalid_or_partial_results(project, monkeypatch, failure):
    src, out = project

    def broken(exe, model, source, stage):
        fake_infer(exe, model, source, stage)
        if failure == "missing":
            (stage / "other.wav").unlink()
        elif failure == "unaligned":
            wav(stage / "other.wav", 208, frames=299)
        elif failure == "unrelated":
            wav(stage / "other.wav", -15000)
        elif failure == "source_edit":
            wav(src, 1)
        else:
            raise subprocess.TimeoutExpired("fake-worker", 1)

    monkeypatch.setattr(stem, "_infer", broken)
    with pytest.raises((ValueError, subprocess.TimeoutExpired)):
        stem.separate_stems(str(src), str(out))
    assert not out.exists()
    assert not list(out.parent.glob(".flmcp-stems-*"))


def test_concurrent_empty_dir_is_never_replaced(project, monkeypatch):
    src, out = project

    def racing(exe, model, source, stage):
        fake_infer(exe, model, source, stage)
        out.mkdir()

    monkeypatch.setattr(stem, "_infer", racing)
    with pytest.raises(FileExistsError):
        stem.separate_stems(str(src), str(out))
    assert out.is_dir() and not list(out.iterdir())


def test_backend_disabled_until_provisioned(tmp_path, monkeypatch):
    monkeypatch.delenv("FL_MCP_STEM_PYTHON", raising=False)
    monkeypatch.delenv("FL_MCP_STEM_MODEL_DIR", raising=False)
    src = tmp_path / "song.wav"
    wav(src, 2000)
    with pytest.raises(RuntimeError, match="FL_MCP_STEM_PYTHON"):
        stem.separate_stems(str(src), str(tmp_path / "stems"))


def test_inference_invokes_only_the_pinned_entry_point(monkeypatch):
    def fake_run(argv, **kw):
        assert argv[0:2] == ["/python with spaces", "-I"]
        assert Path(argv[2]).name == "_stem_worker.py"
        assert argv[3:] == ["/model", "/test source.wav", "/stage"]
        assert kw["timeout"] == 600
        assert not kw.get("shell")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(stem.subprocess, "run", fake_run)
    stem._infer(
        Path("/python with spaces"), Path("/model"), Path("/test source.wav"), Path("/stage")
    )


def test_demucs_is_explicit_pinned_and_verified_before_worker(tmp_path, monkeypatch):
    exe = tmp_path / "python"
    exe.touch()
    exe.chmod(0o700)
    model = tmp_path / stem.DEMUCS_MODEL
    model.write_bytes(b"pinned checkpoint")
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("FL_MCP_DEMUCS_PYTHON", str(exe))
    monkeypatch.setenv("FL_MCP_DEMUCS_MODEL_DIR", str(tmp_path))

    def fake(argv, **kwargs):
        assert argv[:2] == [str(exe), "-I"]
        assert Path(argv[2]).name == "_demucs_worker.py"
        assert Path(argv[3]).read_bytes() == model.read_bytes()
        assert argv[-2:] == ["/source.wav", str(stage)]
        assert kwargs["check"] is False and not kwargs.get("shell")
        return subprocess.CompletedProcess(argv, 0, stderr=b"")

    monkeypatch.setattr(stem.subprocess, "run", fake)
    with pytest.raises(RuntimeError, match="digest mismatch"):
        stem._demucs_infer(Path("/source.wav"), stage, tmp_path)
    monkeypatch.setattr(stem, "DEMUCS_SHA256", hashlib.sha256(model.read_bytes()).hexdigest())
    stem._demucs_infer(Path("/source.wav"), stage, tmp_path)


def test_demucs_bundle_honors_shared_reconstruction_contract(project, monkeypatch):
    def mock_demucs(src, stage, scratch):
        fake_infer(None, None, src, stage)

    def unexpected_config():
        raise AssertionError("Never configure Spleeter for a Demucs request")

    src, out = project
    monkeypatch.setattr(stem, "_configuration", unexpected_config)
    monkeypatch.setattr(stem, "_demucs_infer", mock_demucs)
    receipt = stem.separate_stems(str(src), str(out), "htdemucs")
    assert receipt["model_name"] == stem.DEMUCS_MODEL
    assert receipt["backend"] == "demucs==4.1.0"
    assert receipt["technical"]["reconstruction_exact"]


def test_fine_tuned_requires_every_checkpoint_before_worker(tmp_path, monkeypatch):
    exe = tmp_path / "python"
    exe.touch()
    exe.chmod(0o700)
    weights = tmp_path / "weights"
    weights.mkdir()
    pin = {}
    for i, name in enumerate(stem.DEMUCS_FT_MODELS):
        data = bytes([i]) * 300
        (weights / name).write_bytes(data)
        pin[name] = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(stem, "DEMUCS_FT_MODELS", pin)
    monkeypatch.setenv("FL_MCP_DEMUCS_PYTHON", str(exe))
    monkeypatch.setenv("FL_MCP_DEMUCS_MODEL_DIR", str(weights))
    dirs = tmp_path / "bad", tmp_path / "good"
    for stage in dirs:
        stage.mkdir()
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        assert argv[:2] == [str(exe), "-I"] and kwargs["timeout"] == 600
        snapshots = Path(argv[3])
        assert set(p.name for p in snapshots.iterdir()) == set(pin)
        return subprocess.CompletedProcess(argv, 0, stderr=b"")

    monkeypatch.setattr(stem.subprocess, "run", fake_run)
    last = weights / list(pin)[-1]
    original = last.read_bytes()
    last.write_bytes(b"not approved")
    with pytest.raises(RuntimeError, match="digest mismatch"):
        stem._demucs_infer(Path("/source.wav"), tmp_path, dirs[0], fine_tuned=True)
    assert not calls
    last.write_bytes(original)
    stem._demucs_infer(Path("/source.wav"), tmp_path, dirs[1], fine_tuned=True)
    assert len(calls) == 1


def test_fine_tuned_receipt_lists_all_approved_checkpoints(project, monkeypatch):
    def fake(src, stage, scratch, *, fine_tuned):
        assert fine_tuned
        fake_infer(None, None, src, stage)

    monkeypatch.setattr(stem, "_demucs_infer", fake)
    src, out = project
    receipt = stem.separate_stems(str(src), str(out), "htdemucs_ft")
    assert receipt["model_name"] == "htdemucs_ft"
    assert receipt["checkpoint_sha256"] == stem.DEMUCS_FT_MODELS
    assert receipt["model_sha256_scope"] == "canonical checkpoint manifest"
    assert receipt["technical"]["reconstruction_exact"]
