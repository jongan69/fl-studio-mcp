"""Isolated entry point used by the optional local stem backend venv."""

from __future__ import annotations

import sys
from importlib.metadata import version
from pathlib import Path


def main() -> None:
    if version("fl-studio-agent") != "0.1.44":
        raise RuntimeError("Use the pinned fl-studio-agent 0.1.44 backend")
    import soundfile
    from fl_mcp import stem_model

    model_dir, source, output = map(Path, sys.argv[1:])
    samples, rate = soundfile.read(source, dtype="float32", always_2d=True)
    stem_model.write(
        samples,
        rate,
        stem_model.model(model_dir),
        {role: output / f"{role}.wav" for role in ("vocals", "drums", "bass", "other")},
    )


if __name__ == "__main__":
    main()
