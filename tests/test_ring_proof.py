import math
import shutil
import struct
import wave

import pytest

from fl_studio_mcp.tools.ring_proof import verify_ring_mod_render

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
RATE = 44100


def _wav(path, function, extra=0):
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
        data = bytearray()
        for i in range(RATE * 2 + extra):
            x = round(32767 * function(i / RATE))
            data.extend(struct.pack("<hh", x, x))
        w.writeframes(data)
    return str(path)


def _sin(hz, t):
    return math.sin(math.tau * hz * t)


def test_native_ring_render_and_both_nulls(tmp_path):
    ring = _wav(tmp_path / "both.wav", lambda t: 0.16 * _sin(700, t) * _sin(1100, t))
    no_a = _wav(tmp_path / "no-a.wav", lambda _: 0)
    no_b = _wav(tmp_path / "no-b.wav", lambda _: 0)
    result = verify_ring_mod_render(ring, no_a, no_b)
    assert result["technical_pass"]
    assert result["sideband_hz"] == [400, 1800]
    assert result["carrier_muted_peak_dbfs"] is None
    assert result["modulator_muted_peak_dbfs"] is None
    assert len(result["channels"]) == 2


def test_internal_oscillator_and_non_null_rejected(tmp_path):
    ring = _wav(tmp_path / "wrong-both.wav", lambda t: 0.16 * _sin(700, t) * _sin(200, t))
    no_a = _wav(tmp_path / "no-a.wav", lambda t: 0.01 * _sin(1100, t))
    no_b = _wav(tmp_path / "no-b.wav", lambda _: 0)
    r = verify_ring_mod_render(ring, no_a, no_b)
    assert not r["technical_pass"]
    assert any("missing" in issue for issue in r["issues"])
    assert any("not silent" in issue for issue in r["issues"])


def test_bounce_geometry_overlap_and_identity(tmp_path):
    ring = _wav(tmp_path / "a.wav", lambda _: 0)
    other = _wav(tmp_path / "b.wav", lambda _: 0)
    short = _wav(tmp_path / "c.wav", lambda _: 0, -1)
    with pytest.raises(ValueError, match="equal rate"):
        verify_ring_mod_render(ring, other, short)
    with pytest.raises(ValueError, match="distinct"):
        verify_ring_mod_render(ring, other, other)
    with pytest.raises(ValueError, match="overlap"):
        verify_ring_mod_render(ring, other, short, 700, 1400)
