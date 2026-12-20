"""Isolated, pinned Basic Pitch ONNX inference. No launcher or remote options."""
from __future__ import annotations

import json
import sys
from importlib.metadata import version
from pathlib import Path


def main() -> None:
    if version("basic-pitch") != "0.4.0":
        raise RuntimeError("Use basic-pitch==0.4.0")
    from basic_pitch.inference import predict

    model, source, output = map(Path, sys.argv[1:4])
    params = json.loads(sys.argv[4])
    _, _, notes = predict(source, model, **params, multiple_pitch_bends=True)
    if len(notes) > 2_048:
        raise ValueError("Too many note candidates; split the stem into shorter excerpts")
    payload = []
    for start, end, note, strength, bends in notes:
        contour = [int(b) for b in bends] if bends is not None else []
        payload.append({
            "start": float(start), "end": float(end), "midi": int(note),
            "strength": float(strength), "bend_bins": contour,
        })
    with output.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, allow_nan=False)


if __name__ == "__main__":
    main()
