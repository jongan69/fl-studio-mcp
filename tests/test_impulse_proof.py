import struct
import wave

import pytest

from fl_studio_mcp.tools.impulse_proof import verify_custom_impulse_ab


def create(path, samples, frames=8800, channels=1):
    s = [0] * frames * channels
    for frame, amplitude in samples.items():
        for ch in range(channels):
            s[frame * channels + ch] = amplitude
    with wave.open(str(path), "wb") as w:
        w.setparams((channels, 2, 44100, 0, "NONE", "not compressed"))
        w.writeframes(struct.pack(f"<{len(s)}h", *s))
    return str(path)


def fixture(root, *, wrong_b=False, dry_change=False, invert=False, latency=7):
    # For an input at 0.5 FS, the expected integer output is exactly half the IR taps.
    drive = {1000: 16384}
    a = {0: 16384, 200: 8192, 920: -4096}
    b = {0: 16384, 370: -8192, 1100: 4096}
    ir_a = create(root / "ir-a.wav", a, 1200)
    ir_b = create(root / "ir-b.wav", b, 1200)
    wet_a = create(root / "wet-a.wav", {1000 + latency + t: x // 2 for t, x in a.items()})
    wet_b = create(root / "wet-b.wav", {1000 + latency + t: (-1 if invert else 1) * x // 2
                                       for t, x in (a if wrong_b else b).items()})
    dry = create(root / "probe.wav", drive)
    dry_a = create(root / "dry-a.wav", {1000: 16370} if dry_change else drive)
    dry_b = create(root / "dry-b.wav", drive)
    return (dry, dry_a, dry_b, wet_a, wet_b, ir_a, ir_b)


def test_distinct_custom_irs_and_dry_audio_are_proven(tmp_path):
    args = fixture(tmp_path)
    receipt = verify_custom_impulse_ab(*args, latency_frames=7)
    assert receipt["technical_pass"] and receipt["issues"] == []
    assert receipt["dry_max_error_pcm16"] == {"A": 0, "B": 0}
    assert len(receipt["input_sha256"]) == 7
    for check in receipt["checks"]:
        assert check["matching_ir"]["exact_up_to_positive_gain"]
        assert check["matching_ir"]["fitted_gain"] == 1
        assert check["swapped_ir"]["fit_snr_db"] < 20
    assert not verify_custom_impulse_ab(*args)["technical_pass"]


@pytest.mark.parametrize("kwargs", [{"wrong_b": True}, {"dry_change": True}, {"invert": True}])
def test_same_ir_or_changed_dry_or_inverted_wet_cannot_pass(tmp_path, kwargs):
    args = fixture(tmp_path, **kwargs)
    receipt = verify_custom_impulse_ab(*args, latency_frames=7)
    assert not receipt["technical_pass"] and receipt["issues"]


def test_rejects_dense_ir_or_truncated_response(tmp_path):
    args = list(fixture(tmp_path))
    args[-1] = create(tmp_path / "dense.wav", {i: 128 for i in range(500)}, 1000)
    with pytest.raises(ValueError, match="sparse"):
        verify_custom_impulse_ab(*args)
    args[-1] = create(tmp_path / "late.wav", {0: 16000, 8200: -8000}, 8700)
    with pytest.raises(ValueError, match="missing the end"):
        verify_custom_impulse_ab(*args)
