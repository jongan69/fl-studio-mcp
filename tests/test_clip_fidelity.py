import math
import struct
import wave

import pytest

from fl_studio_mcp.tools.clip_fidelity import verify_neutral_clip_render

RATE = 44100


def wav(path, left):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes(struct.pack("<" + "h" * len(left), *left))


def fixture(tmp_path, mode):
    def tone(n, bend=0):
        t = n / RATE
        return round(10000 * math.sin(2 * math.pi * (430 * t + bend * t * t)) *
                     min(1, t * 200, (0.4 - t) * 200))

    before, after = tmp_path / "input.wav", tmp_path / "bounce.wav"
    original = [tone(n) for n in range(int(RATE * .4))]
    transform = [
        round(tone(n, 50 if mode == "glide" else 0) * (-.65 if mode == "polarity" else .65))
        for n in range(len(original))
    ]
    delay = 4400 + (50 if mode == "late" else 0)
    padding = [0] * 4000
    if mode == "extra":
        padding[1000] = 2220
    wav(before, original)
    wav(after, [0] * delay + transform + padding)
    return before, after


def test_positive_constant_gain_and_true_offset_pass(tmp_path):
    a, b = fixture(tmp_path, "neutral")
    r = verify_neutral_clip_render(str(a), str(b), 4411 / RATE, timing_tolerance_ms=1)
    assert r["technical_pass"]
    assert r["fitted_start_frame"] == 4400
    assert r["gain_matched_snr_db"] > 75
    assert r["linear_gain"] == pytest.approx(.65, abs=1e-5)
    assert r["outside_peak_dbfs"] is None


@pytest.mark.parametrize("mode", ["late", "glide", "polarity", "extra"])
def test_peak_or_correct_duration_alone_do_not_qualify(tmp_path, mode):
    a, b = fixture(tmp_path, mode)
    r = verify_neutral_clip_render(str(a), str(b), 4400 / RATE, timing_tolerance_ms=.1)
    assert not r["technical_pass"]
    assert r["issues"]


def test_short_low_level_native_declick_tail_can_be_explicitly_allowed(tmp_path):
    a, b = fixture(tmp_path, "neutral")
    with wave.open(str(b), "rb") as f:
        raw = f.readframes(f.getnframes())
    samples = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    start = 4400 + int(.4 * RATE)
    samples[start:start+200] = [200] * 200
    wav(b, samples)
    assert not verify_neutral_clip_render(str(a), str(b), 4400 / RATE)["technical_pass"]
    assert verify_neutral_clip_render(
        str(a), str(b), 4400 / RATE, native_declick_tail_ms=12,
    )["technical_pass"]
