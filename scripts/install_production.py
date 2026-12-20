"""Install this checkout's FL scripts with timestamped backups. No UI automation."""

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


def installed_bytes(source, destination):
    raw = source.read_bytes()
    directory = repr(str(destination.parent))
    if source.name == "device_FLStudioMCP.py":
        needle = b"SCRIPT_DIR = _get_script_dir()"
        replacement = f"SCRIPT_DIR = Path({directory})"
    elif source.name == "ComposeWithLLM.pyscript":
        needle = (
            b'return os.path.expanduser("~/Documents/Image-Line/FL Studio/'
            b'Settings/Piano roll scripts")'
        )
        replacement = f"return {directory}"
    else:
        raise ValueError(f"No custom mailbox rule for {source.name}")
    if raw.count(needle) != 1:
        raise ValueError("Script mailbox marker is missing or duplicated")
    return raw.replace(needle, replacement.encode())


def install(settings=None):
    root = Path(__file__).resolve().parents[1]
    if settings is None:
        settings = Path.home() / "Documents" / "Image-Line" / "FL Studio" / "Settings"
    else:
        settings = settings.expanduser().resolve(strict=True)
        if not settings.is_dir() or settings.name != "Settings":
            raise ValueError("--settings must point to an existing FL Studio Settings directory")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    receipt = []
    for relative, destination in [
        (
            "fl_controller/device_FLStudioMCP.py",
            settings / "Hardware/FLStudioMCP/device_FLStudioMCP.py",
        ),
        (
            "scripts/ComposeWithLLM.pyscript",
            settings / "Piano roll scripts/ComposeWithLLM.pyscript",
        ),
    ]:
        source = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        old = None
        if destination.exists():
            old = settings / "MCP Backups" / stamp / destination.name
            old.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, old)
        data = installed_bytes(source, destination)
        destination.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        assert hashlib.sha256(destination.read_bytes()).hexdigest() == digest
        receipt.append(
            {"file": str(destination), "backup": str(old) if old else None, "sha256": digest}
        )
    print(
        json.dumps(
            {
                "installed": receipt,
                "next": "Reload MIDI controller in FL Script output; "
                "reopen the piano roll script before using notes.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, help="Existing custom FL Settings directory")
    install(parser.parse_args().settings)
