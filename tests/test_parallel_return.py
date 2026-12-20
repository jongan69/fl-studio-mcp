import struct
import wave

import pytest

from fl_studio_mcp.tools.parallel_return import verify_parallel_return


def _fixture(tmp_path, problem=None):
    dry = [1000, 100, -100, -1000, 0, 0, 0, 0]
    ref = dry[:4]
    wet = [250, 30, -40, -200, 500, -250, 100, 30]
    master = [a + b for a, b in zip(dry, wet, strict=True)]
    if problem == "dry":
        ref[1] += 1
    elif problem == "clipped":
        master[0] = 32767
    elif problem == "non_isolated":
        dry[-1] = 300
        master[-1] += 300
    elif problem == "unrelated":
        master[0] = 6000
    elif problem == "empty":
        wet[4:] = [0] * 4
        master[4:] = [0] * 4
    files = []
    for name, values in zip(("ref", "dry", "wet", "master"), (ref, dry, wet, master), strict=True):
        path = tmp_path / f"{name}.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            out.writeframes(struct.pack(f"<{len(values)}h", *values))
        files.append(str(path))
    return files


def test_pass_exact_active_part_and_mix(tmp_path):
    got = verify_parallel_return(*_fixture(tmp_path), active_frames=4, tail_start_frame=4)
    assert got["technical_pass"] and got["frames"] == 8
    assert got["dry_error_lsb"] == got["master_sum_error_lsb"] == 0
    assert got["wet_tail_peak_dbfs"] is not None and got["dry_tail_peak_dbfs"] is None


@pytest.mark.parametrize("problem", ["dry", "clipped", "non_isolated", "unrelated", "empty"])
def test_rejects_inconsistent_native_splits(tmp_path, problem):
    got = verify_parallel_return(*_fixture(tmp_path, problem), active_frames=4, tail_start_frame=4)
    assert not got["technical_pass"] and got["issues"]


def test_requires_observed_tail_window(tmp_path):
    with pytest.raises(ValueError, match="real tail window"):
        verify_parallel_return(*_fixture(tmp_path), active_frames=4, tail_start_frame=8)
