import importlib.util
import math
import struct
import wave
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from fl_studio_mcp.tools.remix import checkpoint, compare_reference, prepare_stem_kit


def test_checkpoint_is_copy_only(tmp_path):
    source = tmp_path / "original.flp"
    original = b"FLhd\x06\0\0\0" + b"\0" * 6 + b"FLdt" + struct.pack("<I", 3) + b"abc"
    source.write_bytes(original)
    dest = tmp_path / "version.flp"
    receipt = checkpoint(str(source), str(dest))
    assert dest.read_bytes() == source.read_bytes() == original
    with pytest.raises(FileExistsError):
        checkpoint(str(source), str(dest))
    with pytest.raises(ValueError, match="expected revision"):
        checkpoint(str(source), str(tmp_path / "another.flp"), "bad")
    source.write_bytes(original[:-1])
    with pytest.raises(ValueError, match="chunks"):
        checkpoint(str(source), str(tmp_path / "truncated.flp"))
    assert checkpoint(str(dest), str(tmp_path / "restore.flp"), receipt["sha256"])["bytes"] == 25


def tone(path, amp, seconds=4):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(
            b"".join(
                struct.pack("<h", round(amp * math.sin(i * math.tau * 440 / 8000)))
                for i in range(seconds * 8000)
            )
        )


def test_exact_frames_and_failed_kit_cleanup(tmp_path):
    vocals = tmp_path / "voice.wav"
    drums = tmp_path / "drums.wav"
    tone(vocals, 4000)
    tone(drums, 8000)
    root = tmp_path / "kit"
    stems = {"vocals": str(vocals), "drums": str(drums)}
    kit = prepare_stem_kit(stems, str(root), 120, 126, 0, bars=1, playlist_bar=9)
    assert kit["frames"] == round(4 * 60 / 126 * 48000)
    assert [x["start_bar"] for x in kit["clips"]] == [9, 9]
    assert (root / "playlist-plan.json").is_file()
    with pytest.raises(FileExistsError):
        prepare_stem_kit(stems, str(root), 120, 126, 0, bars=1)
    with pytest.raises(FileNotFoundError):
        prepare_stem_kit({**stems, "bass": "missing"}, str(tmp_path / "bad"), 120, 126, 0, bars=1)
    assert not (tmp_path / "bad").exists()
    delta = compare_reference(str(vocals), str(drums))
    assert delta["mix_minus_reference"]["integrated_lufs"] == pytest.approx(-6, abs=0.1)


def test_pair_changes_only_existing_owned_input():
    path = Path(__file__).resolve().parents[1] / "scripts/pair_macos.py"
    spec = importlib.util.spec_from_file_location("pair_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    xml = b"""<XMLReg><Key Name="FL Studio 26"><Key Name="Devices">
      <Key Name="MIDI input"><Key Name="IAC Driver FLStudioMCP">
        <Value Name="Type" Type="2">0</Value><Value Name="ScriptFolder" Type="2"/>
        <Value Name="Enabled" Type="2">1</Value><Value Name="Port" Type="2">0</Value>
      </Key></Key><Key Name="MIDI output"><Value Name="Port" Type="2">7</Value></Key>
      </Key></Key></XMLReg>"""
    updated = module.pair_input(xml)
    root = ET.fromstring(updated)
    assert root.find(".//Value[@Name='ScriptFolder']").text == module.SCRIPT_NAME
    assert root.find(".//Key[@Name='MIDI output']/Value").text == "7"
    assert module.pair_input(updated) == updated
    with pytest.raises(ValueError):
        module.pair_input(xml.replace(b">0</Value>", b">99</Value>", 1))


def test_reconstruction_rejects_wrong_audio_and_checks_exact_sum(tmp_path):
    from fl_studio_mcp.tools.remix import check_stem_reconstruction

    def constant(name, n, length=1000):
        p = tmp_path / (name + ".wav")
        with wave.open(str(p), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(struct.pack("<h", n) * length)
        return str(p)

    reference = constant("reference", 3000)
    stems = [constant("a", 1000), constant("b", 2000)]
    assert check_stem_reconstruction(reference, stems)["exact_null"]
    assert not check_stem_reconstruction(reference, [stems[0], constant("wrong", 1500)])[
        "exact_null"
    ]
    with pytest.raises(ValueError, match="frame count"):
        check_stem_reconstruction(reference, [stems[0], constant("short", 2000, 900)])
    with pytest.raises(ValueError, match="silent"):
        check_stem_reconstruction(constant("silence", 0), stems)


def test_custom_mailbox_must_match_an_installed_folder(tmp_path, monkeypatch):
    from fl_studio_mcp.utils.midi_connection import _get_fl_hardware_dir

    monkeypatch.setenv("FL_MCP_HARDWARE_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="No FLStudioMCP controller"):
        _get_fl_hardware_dir()
    (tmp_path / "device_FLStudioMCP.py").touch()
    assert _get_fl_hardware_dir() == tmp_path


def test_native_export_checks_exit_file_and_full_audio(tmp_path, monkeypatch):
    from fl_studio_mcp.tools import native_export as native

    source = tmp_path / "scratch.flp"
    original = b"FLhd\x06\0\0\0" + bytes(6) + b"FLdt" + struct.pack("<I", 3) + b"abc"
    source.write_bytes(original)
    monkeypatch.setattr(native, "_fl_executable", lambda: Path("fl-fixture"))
    monkeypatch.setattr(native, "_check_not_running", lambda: None)
    monkeypatch.setattr(native, "_render", lambda exe, path, limit: None)
    wav = tmp_path / "out.wav"
    with pytest.raises(ValueError, match="Confirm"):
        native.export_saved_scratch(str(source), str(wav), 4)
    with pytest.raises(RuntimeError, match="exact staged WAV"):
        native.export_saved_scratch(str(source), str(wav), 4, confirm_scratch=True)
    assert not wav.exists()
    monkeypatch.setattr(
        native, "_render", lambda exe, path, limit: tone(path.with_suffix(".wav"), 6000)
    )
    with pytest.raises(RuntimeError, match="duration"):
        native.export_saved_scratch(str(source), str(wav), 3, confirm_scratch=True)
    assert not wav.exists()
    receipt = native.export_saved_scratch(str(source), str(wav), 4, confirm_scratch=True)
    assert receipt["technical_pass"] and receipt["duration_seconds"] == pytest.approx(4)
    assert wav.exists() and source.read_bytes() == original
    assert not list(tmp_path.glob("FLMCP-render-*"))


def test_piano_mailbox_follows_installed_settings(tmp_path, monkeypatch):
    from fl_studio_mcp.tools.piano_roll import _get_fl_scripts_dir

    root = tmp_path / "FL Studio" / "Settings"
    hardware = root / "Hardware" / "FLStudioMCP"
    hardware.mkdir(parents=True)
    (hardware / "device_FLStudioMCP.py").touch()
    monkeypatch.setenv("FL_MCP_HARDWARE_DIR", str(hardware))
    with pytest.raises(ValueError, match="Install the piano script"):
        _get_fl_scripts_dir()
    piano = root / "Piano roll scripts"
    piano.mkdir()
    (piano / "ComposeWithLLM.pyscript").touch()
    assert _get_fl_scripts_dir() == piano
    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "install_cli", repo / "scripts/install_production.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = repo / "scripts/ComposeWithLLM.pyscript"
    installed = module.installed_bytes(source, piano / source.name)
    assert f"return {str(piano)!r}".encode() in installed
    compile(installed, source.name, "exec")


def test_native_completion_waits_for_a_finalized_riff_header(tmp_path):
    from fl_studio_mcp.tools.native_export import _completed_riff_stamp

    out = tmp_path / "proof.wav"
    assert _completed_riff_stamp(out) is None
    tone(out, 6000)
    expected = out.read_bytes()
    assert _completed_riff_stamp(out)[0] == len(expected)
    out.write_bytes(expected[:-10])
    assert _completed_riff_stamp(out) is None
    out.write_bytes(expected[:4] + b"\0\0\0\0" + expected[8:])
    assert _completed_riff_stamp(out) is None
