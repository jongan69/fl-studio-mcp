import math
import struct
import subprocess
import wave

import pytest

from fl_studio_mcp.tools.stem_audition import audition_stem_replacement, score_stem_isolation

RATE = 44100


def fixture(tmp_path):
    paths, samples = {}, {}
    terms = ((220, 6000), (440, 6600), (330, 4200))
    bass, others, synth = [
        [round(a * math.sin(2 * math.pi * f * n / RATE)) for n in range(RATE // 2)]
        for f, a in terms
    ]
    mix = [a + b for a, b in zip(bass, others)]
    misaligned = [0] + bass[:-1]
    for name, arr in zip(("mix", "bass", "others", "synth", "offset"),
                         (mix, bass, others, synth, misaligned)):
        path = tmp_path / f"{name}.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            w.writeframes(struct.pack("<" + "h" * len(arr), *arr))
        paths[name], samples[name] = str(path), arr
    return paths, samples


def pcm(path):
    data = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"]
    )
    return struct.unpack("<" + "f" * (len(data) // 4), data)


def test_replacement_subtracts_only_the_stem_and_keeps_other_audio(tmp_path):
    p, s = fixture(tmp_path)
    output = tmp_path / "audition"
    receipt = audition_stem_replacement(p["mix"], p["bass"], p["synth"], str(output))
    assert receipt["frames"] == RATE // 2
    expected = (s["mix"], s["others"], [a + b for a, b in zip(s["others"], s["synth"])])
    for row, samples in zip(receipt["files"], expected):
        assert pcm(output / row["file"]) == pytest.approx([n / 32768 for n in samples], abs=1e-7)
    assert receipt["files"][0]["ab_playback_gain_db"] <= 0
    assert receipt["files"][1]["ab_playback_gain_db"] is None
    assert (output / "replacement-audition.json").exists()
    with pytest.raises(FileExistsError):
        audition_stem_replacement(p["mix"], p["bass"], p["synth"], str(output))


def test_isolation_does_not_confuse_gain_or_sum_with_original_phase(tmp_path):
    p, s = fixture(tmp_path)
    exact = tmp_path / "copy.wav"
    exact.write_bytes(open(p["bass"], "rb").read())
    r = score_stem_isolation(p["mix"], p["bass"], str(exact))
    assert r["estimate"]["exact_up_to_scale"] and r["estimate"]["sample_exact"]
    assert r["unseparated"]["si_sdr_db"] < 0
    offset = score_stem_isolation(p["mix"], p["bass"], p["offset"])
    assert not offset["estimate"]["sample_exact"]
    wrong = score_stem_isolation(p["mix"], p["bass"], p["others"])
    assert wrong["estimate"]["si_sdr_db"] is None or wrong["estimate"]["si_sdr_db"] < -40


def test_wrong_geometry_cannot_create_output_directory(tmp_path):
    p, _ = fixture(tmp_path)
    short = tmp_path / "short.wav"
    with wave.open(str(short), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        w.writeframes(b"\0" * 10)
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match="identical"):
        audition_stem_replacement(p["mix"], p["bass"], str(short), str(output))
    assert not output.exists()
