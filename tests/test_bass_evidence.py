import math
import struct
import wave

import pytest

from fl_studio_mcp.tools.bass_evidence import BassWindow, bass_window_evidence


def fixture(tmp_path):
    path = tmp_path / "bass.wav"
    rate = 44100
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        samples = []
        for n in range(rate):
            t = n / rate
            if t < .3:
                v = 8000 * math.sin(2 * math.pi * 55 * t) + 1600 * math.sin(4 * math.pi * 55 * t)
            elif t < .5:
                v = 0
            else:
                u = t - .5
                v = 7100 * math.sin(2 * math.pi * (46 * u + 102 * u * u))
            samples.extend([round(v), 0])
        wav.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return path


def test_steady_bass_silence_and_slide_are_distinguished(tmp_path):
    path = fixture(tmp_path)
    args = [BassWindow(.02, .28), BassWindow(.31, .49), BassWindow(.51, .99)]
    r = bass_window_evidence(str(path), args)
    steady, silent, slide = r["rows"]
    assert steady["midi"] == 33 and abs(steady["cents_offset"]) < 3
    assert silent["status"] == "unknown"
    assert slide["status"] == "unknown"
    assert all(x["midi"] is None for x in bass_window_evidence(str(path), args, channel="right")[
        "rows"
    ])
    assert sorted(x.name for x in tmp_path.iterdir()) == ["bass.wav"]


def test_bass_evidence_requires_valid_windows(tmp_path):
    path = fixture(tmp_path)
    with pytest.raises(ValueError, match="within the stem"):
        bass_window_evidence(str(path), [BassWindow(0, .05)])
    with pytest.raises(ValueError, match="within the stem"):
        bass_window_evidence(str(path), [BassWindow(0, 1.1)])
