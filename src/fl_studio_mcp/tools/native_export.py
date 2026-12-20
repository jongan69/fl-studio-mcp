"""Opt-in macOS export of a saved scratch project using FL's command line."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from threading import Lock

from fl_studio_mcp.tools.audio import verify_native_export
from fl_studio_mcp.tools.remix import _digest, _flp, checkpoint

_export_lock = Lock()
_FL_PARENT = Path("/Applications")
_FL_APPS = ("FL Studio 2026.app", "FL Studio.app")


def _fl_executable() -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("This native export adapter supports macOS only")
    for app in _FL_APPS:
        executable = _FL_PARENT / app / "Contents/MacOS/OsxFL"
        if executable.is_file() and os.access(executable, os.X_OK):
            return executable
    raise RuntimeError("Cannot find the installed FL Studio app in Applications")


def _check_not_running() -> None:
    result = subprocess.run(["/usr/bin/pgrep", "-x", "OsxFL"], capture_output=True, check=False)
    if result.returncode != 1:
        raise RuntimeError("Quit interactive FL Studio before using the offline export tool")


def _render(executable: Path, scratch: Path, timeout_seconds: int) -> None:
    subprocess.run(
        [str(executable), "-R", "-Ewav", str(scratch)],
        cwd=scratch.parent,
        check=True,
        timeout=timeout_seconds,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def export_saved_scratch(
    project: str,
    output_wav: str,
    expected_seconds: float,
    tolerance_seconds: float = 0.15,
    timeout_seconds: int = 120,
    confirm_scratch: bool = False,
) -> dict:
    """Render an explicitly confirmed, saved scratch FLP to a new WAV on macOS.

    FL must be closed. Supply the full expected song duration including any tail.
    This is a mix export, not live capture or split mixer-track export.
    """
    if not confirm_scratch:
        raise ValueError("Confirm this is your disposable, saved scratch project")
    if not 15 <= timeout_seconds <= 300:
        raise ValueError("Use a timeout of 15–300 seconds")
    source = _flp(project)
    output = Path(output_wav).expanduser().absolute()
    if output.suffix.lower() != ".wav" or os.path.lexists(output):
        raise ValueError("Use a new .wav output path")
    if not output.parent.is_dir():
        raise ValueError("Output folder does not exist")
    executable = _fl_executable()
    if not _export_lock.acquire(blocking=False):
        raise RuntimeError("Another native FL export is already running")
    token = uuid.uuid4().hex
    scratch = source.with_name(f"FLMCP-render-{token}.flp")
    bounce = scratch.with_suffix(".wav")
    original = _digest(source)
    try:
        _check_not_running()
        if os.path.lexists(bounce):
            raise RuntimeError("Unexpected staging collision")
        checkpoint(str(source), str(scratch), original)
        _check_not_running()
        _render(executable, scratch, timeout_seconds)
        if not bounce.is_file() or not stat.S_ISREG(bounce.lstat().st_mode):
            raise RuntimeError("FL did not produce the exact staged WAV")
        if _digest(source) != original:
            raise RuntimeError("Original scratch input changed during export")
        report = verify_native_export(
            str(scratch), str(bounce), expected_seconds, tolerance_seconds
        )
        if not report["technical_pass"]:
            raise RuntimeError("Native render failed QC: " + "; ".join(report["issues"]))
        with tempfile.TemporaryDirectory(dir=output.parent) as folder:
            verified = Path(folder) / "verified.wav"
            shutil.copyfile(bounce, verified)
            if _digest(verified) != report["export"]["file"]["sha256"]:
                raise RuntimeError("Export changed before delivery")
            os.link(verified, output)
        summary = report["export"]
        return {
            "output": str(output),
            "sha256": summary["file"]["sha256"],
            "source_sha256": original,
            "duration_seconds": report["actual_seconds"],
            "integrated_lufs": summary["integrated_lufs"],
            "true_peak_dbtp": summary["true_peak_dbtp"],
            "technical_pass": True,
            "scope": "Native saved-copy WAV; not proof of listening approval or isolated stems.",
        }
    finally:
        scratch.unlink(missing_ok=True)
        bounce.unlink(missing_ok=True)
        _export_lock.release()
