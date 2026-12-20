"""Pair only our existing IAC input in FL 2026, with FL closed."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

PORT = "IAC Driver FLStudioMCP"
SCRIPT_NAME = "FL Studio MCP Controller"


def pair_input(data: bytes) -> bytes:
    root = ET.fromstring(data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    nodes = root.findall(
        ".//Key[@Name='FL Studio 26']/Key[@Name='Devices']/"
        "Key[@Name='MIDI input']/Key[@Name='IAC Driver FLStudioMCP']"
    )
    if len(nodes) != 1:
        raise ValueError("Expected exactly one existing dedicated FL Studio 2026 MIDI input")
    node = nodes[0]
    fields = {}
    for key in ("Type", "ScriptFolder", "Enabled"):
        values = node.findall(f"Value[@Name='{key}'][@Type='2']")
        if len(values) != 1:
            raise ValueError(f"Unexpected settings format: {key}")
        fields[key] = values[0]
    current = fields["Type"].text, fields["ScriptFolder"].text or ""
    if current not in (("0", ""), ("-3", SCRIPT_NAME)):
        raise ValueError("This MIDI input already belongs to a different controller")
    desired = {"Type": "-3", "ScriptFolder": SCRIPT_NAME, "Enabled": "1"}
    if all(fields[k].text == v for k, v in desired.items()):
        return data
    for key, value in desired.items():
        fields[key].text = value
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def assert_closed():
    check = subprocess.run(["/usr/bin/pgrep", "-x", "OsxFL"], capture_output=True, check=False)
    if check.returncode != 1:
        raise RuntimeError("Could not confirm FL Studio is closed; quit it normally and try again")


def apply(config: Path) -> Path | None:
    assert_closed()
    original = config.read_bytes()
    updated = pair_input(original)
    if original == updated:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = config.with_name(f"{config.name}.before-mcp-pair-{stamp}")
    with backup.open("xb") as file:
        file.write(original)
    shutil.copymode(config, backup)
    with tempfile.NamedTemporaryFile(dir=config.parent, delete=False) as file:
        pending = Path(file.name)
        file.write(updated)
        file.flush()
        os.fsync(file.fileno())
    try:
        shutil.copymode(config, pending)
        assert_closed()
        if config.read_bytes() != original:
            raise RuntimeError("FL Studio settings changed during pairing; nothing replaced")
        os.replace(pending, config)
    finally:
        pending.unlink(missing_ok=True)
    return backup


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Back up and update reg.xml")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.exit(2, "This pairing command is for macOS only.\n")
    registry = Path.home() / "Library/Preferences/Image-Line/reg.xml"
    if args.apply:
        backup = apply(registry)
        print(f"Paired {PORT} only. Backup: {backup}" if backup else "Already paired.")
    else:
        original = registry.read_bytes()
        print("Already paired." if pair_input(original) == original else "Ready to pair.")
