import math
import struct
import subprocess

import pytest

from fl_studio_mcp.tools.synth_voice import Oscillator, export_synth_voice


def read(path):
    data = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"]
    )
    values = struct.unpack("<" + "f" * (len(data) // 4), data)
    return values[::2], values[1::2]


def amplitude(samples, freq, start, end):
    block = samples[round(start * 48000):round(end * 48000)]
    phase = 2 * math.pi * freq / 48000
    return 2 * abs(sum(
        x * complex(math.cos(i * phase), math.sin(i * phase)) for i, x in enumerate(block)
    )) / len(block)


def test_clean_sub_is_tuned_centered_and_bounded(tmp_path):
    path = tmp_path / "sub.wav"
    report = export_synth_voice(str(path), 33, project_bpm=120)
    left, right = read(path)
    assert left == right
    assert len(left) == report["frames"] == 96000
    assert left[0] == left[-1] == 0
    assert report["root_hz"] == 55
    assert -3 < report["true_peak_dbtp"] < -1
    assert amplitude(left, 55, .2, 1.4) > .7
    assert amplitude(left, 110, .2, 1.4) < .005


def test_wub_opens_harmonics_at_half_the_beat_period(tmp_path):
    path = tmp_path / "wub.wav"
    result = export_synth_voice(
        str(path), 45, "wub", project_bpm=120, beats=8, wobble_beats_per_cycle=4,
        cutoff_low_hz=70, cutoff_high_hz=2300,
    )
    left, right = read(path)
    assert left == right
    assert result["wobble_beats_per_cycle"] == 4
    assert amplitude(left, 660, .88, 1.12) > 3 * amplitude(left, 660, 1.88, 2.12)


def test_custom_patch_is_repeatable_and_does_not_overwrite(tmp_path):
    paths = [tmp_path / f"{suffix}.wav" for suffix in "ab"]
    options = {
        "voice": "saw",
        "oscillators": [Oscillator("triangle", 1, 12, 4, .8), Oscillator("saw", .4, 0, -5, -.8)],
    }
    first = export_synth_voice(str(paths[0]), 45, **options)
    second = export_synth_voice(str(paths[1]), 45, **options)
    assert first["sha256"] == second["sha256"]
    left, right = read(paths[0])
    assert left != right
    with pytest.raises(FileExistsError):
        export_synth_voice(str(paths[0]), 60)
    assert paths[0].read_bytes() == paths[1].read_bytes()


@pytest.mark.parametrize("kwargs", [
    {"voice": "unknown"},
    {"oscillators": []},
    {"oscillators": [Oscillator("triangle", .3, 36)]},
    {"oscillators": [Oscillator("sine", 0)]},
    {"wobble_beats_per_cycle": 0},
    {"cutoff_high_hz": 50},
    {"beats": .125, "attack_ms": 1000},
])
def test_invalid_contract_is_no_write(tmp_path, kwargs):
    with pytest.raises(ValueError):
        export_synth_voice(str(tmp_path / "invalid.wav"), 33, **kwargs)
    assert not list(tmp_path.iterdir())
