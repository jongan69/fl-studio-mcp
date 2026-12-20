"""Isolated CPU runner for an explicitly provisioned, digest-verified Demucs model."""

from __future__ import annotations

import sys
import wave
from importlib.metadata import version
from pathlib import Path

import numpy as np
import torch
from demucs.apply import BagOfModels, apply_model
from demucs.states import load_model


def infer(model_file: Path, source: Path, out: Path) -> None:
    if version("demucs") != "4.1.0":
        raise RuntimeError("Use the pinned demucs==4.1.0 runner")
    torch.set_num_threads(4)
    if model_file.is_dir():
        names = ("f7e0c4bc-ba3fe64a.th", "d12395a8-e57c48e6.th",
                 "92cfc3b6-ef3bcb9c.th", "04573f0d-f3cf25b2.th")
        if {path.name for path in model_file.iterdir()} != set(names):
            raise ValueError("Fine-tuned Demucs requires exactly four pinned checkpoints")
        models = [load_model(model_file / name).eval() for name in names]
        if any(m.sources != ["drums", "bass", "other", "vocals"] for m in models):
            raise ValueError("Fine-tuned Demucs stem order does not match the official model bag")
        model = BagOfModels(models, weights=np.eye(4).tolist()).eval()
    else:
        model = load_model(model_file).eval()
    roles = list(model.sources)
    if sorted(roles) != ["bass", "drums", "other", "vocals"] or model.samplerate != 44100:
        raise ValueError("Unexpected Hybrid Demucs model geometry")
    with wave.open(str(source), "rb") as wav:
        channels, frames = wav.getnchannels(), wav.getnframes()
        samples = np.frombuffer(wav.readframes(frames), dtype="<i2")
        x = torch.from_numpy(samples.reshape(-1, channels).T.astype(np.float32) / 32768)
    model_input = x if channels == 2 else x.repeat(2, 1)
    ref = model_input.mean(dim=0)
    level, center = ref.std(), ref.mean()
    if not torch.isfinite(level) or level < 1e-7:
        raise ValueError("Cannot separate silent or mono-cancelling material")
    with torch.inference_mode():
        separated = apply_model(
            model, ((model_input - center) / level)[None],
            device="cpu", split=True, overlap=.25, shifts=0, progress=False,
        )[0] * level + center
    if separated.shape != (4, 2, frames) or not torch.isfinite(separated).all():
        raise ValueError("Demucs returned invalid frames")
    for role, audio in zip(roles, separated, strict=True):
        if channels == 1:
            audio = audio.mean(dim=0, keepdim=True)
        pcm = np.rint(audio.T.numpy() * 32768)
        if pcm.min() < -32768 or pcm.max() > 32767:
            raise ValueError("A stem exceeds PCM16 headroom; attenuate the input and retry")
        with wave.open(str(out / f"{role}.wav"), "wb") as wav:
            wav.setparams((channels, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(pcm.astype("<i2").tobytes())


if __name__ == "__main__":
    infer(*(Path(p) for p in sys.argv[1:]))
