import struct
import wave

import pytest

from fl_studio_mcp.tools.stem_input import prepare_stem_input


def _wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def test_attenuates_both_channels_without_changing_timing(tmp_path):
    src, dest = tmp_path / "mix.wav", tmp_path / "working.wav"
    _wav(src, [-32768, 32767, 0, 301, -98, 417])
    raw = src.read_bytes()
    got = prepare_stem_input(str(src), str(dest))
    assert got["source_sha256"] != got["prepared_sha256"]
    assert got["frames"] == 3 and got["input_reached_pcm_limit"]
    assert got["input_gain_db"] == -6 and got["output_sample_peak_dbfs"] == -6
    with wave.open(str(dest)) as f:
        assert f.getnframes() == 3 and f.getnchannels() == 2
        assert struct.unpack("<6h", f.readframes(3)) == tuple(
            round(x * 10 ** (-6 / 20)) for x in (-32768, 32767, 0, 301, -98, 417)
        )
    assert src.read_bytes() == raw
    with pytest.raises(FileExistsError):
        prepare_stem_input(str(src), str(dest))


@pytest.mark.parametrize("gain", [0, 3, -25, float("nan"), True])
def test_invalid_gain_produces_no_working_file(tmp_path, gain):
    src, dest = tmp_path / "mix.wav", tmp_path / "out.wav"
    _wav(src, [1000, 500])
    with pytest.raises(ValueError, match="attenuation"):
        prepare_stem_input(str(src), str(dest), gain)
    assert not dest.exists()


def test_refuses_silent_or_dangling_output(tmp_path):
    src, dest = tmp_path / "mix.wav", tmp_path / "out.wav"
    _wav(src, [0, 0])
    with pytest.raises(ValueError, match="nonzero"):
        prepare_stem_input(str(src), str(dest))
    assert not dest.exists()
    dest.symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        prepare_stem_input(str(src), str(dest))
    assert dest.is_symlink()
