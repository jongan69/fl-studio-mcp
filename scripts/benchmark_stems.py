"""Compare both pinned local separators against authored, aligned multitracks."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from statistics import median
from time import monotonic

from fl_studio_mcp.tools.stem_audition import score_stem_isolation
from fl_studio_mcp.tools.stem_separation import ROLES, _sha256, _validate, separate_stems

DEFAULT_MODELS = ("spleeter", "htdemucs")
MODELS = (*DEFAULT_MODELS, "htdemucs_ft")


def benchmark(fixtures: list[Path], output: Path, backends=DEFAULT_MODELS) -> dict:
    if not backends or len(set(backends)) != len(backends) or any(b not in MODELS for b in backends):
        raise ValueError("Choose distinct, supported benchmark backends")
    if not 2 <= len(fixtures) <= 12:
        raise ValueError("Provide 2–12 independent reference fixtures")
    fixtures = [p.resolve(strict=True) for p in fixtures]
    names = [p.name for p in fixtures]
    if len({n.casefold() for n in names}) != len(fixtures) or any(
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", n) for n in names
    ):
        raise ValueError("Fixture directories must have distinct, simple names")
    plans = []
    for fixture in fixtures:
        mix = fixture / "mix.wav"
        refs = [fixture / f"ref-{role}.wav" for role in ROLES]
        digests = [_sha256(p) for p in [mix, *refs]]
        if len(set(digests)) != len(digests):
            raise ValueError(f"Repeated WAV content in {fixture.name}")
        result = _validate(mix, refs)
        # Each source needs a reference from the same mix, not a second separator guess.
        if not result["reconstruction_exact"] and result["reconstruction_snr_db"] < 55:
            raise ValueError(f"Reference stems do not reconstruct {fixture.name} at >=55 dB")
        if [_sha256(p) for p in [mix, *refs]] != digests:
            raise ValueError("Reference changed during verification")
        plans.append((mix, refs, digests, result))
    if len({digests[0] for _, _, digests, _ in plans}) != len(plans):
        raise ValueError("Each fixture must have a distinct mixture")

    output.mkdir(exist_ok=False)
    runs = []
    for mix, refs, digests, reference_technical in plans:
        name = mix.parent.name
        for backend in backends:
            start = monotonic()
            per_model = output / f"{name}-{backend}"
            receipt = separate_stems(str(mix), str(per_model), backend)
            seconds = round(monotonic() - start, 3)
            if receipt["source_sha256"] != digests[0]:
                raise RuntimeError("Mixture changed before separation")
            scores = {}
            for role, ref, digest in zip(ROLES, refs, digests[1:], strict=True):
                estimate = per_model / f"{role}.wav"
                score = score_stem_isolation(str(mix), str(ref), str(estimate))
                if (
                    score["mixture_sha256"] != digests[0]
                    or score["reference_sha256"] != digest
                    or score["estimate_sha256"] != receipt["stems"][role]["sha256"]
                ):
                    raise RuntimeError("Reference or separated WAV changed before scoring")
                scores[role] = score
            runs.append({
                "fixture": name, "backend": backend, "seconds": seconds,
                "model_sha256": receipt["model_sha256"], "technical": receipt["technical"],
                "reference_technical": reference_technical, "scores": scores,
            })
    summary = {}
    for backend in backends:
        summary[backend] = {}
        for role in ROLES:
            data = [r["scores"][role]["estimate"]["si_sdr_db"] for r in runs
                    if r["backend"] == backend]
            summary[backend][role] = {
                "median_si_sdr_db": round(median(data), 3)
                if all(x is not None for x in data) else None,
                "finite_scores": sum(x is not None for x in data),
                "fixture_count": len(fixtures),
            }
    report = {
        "schema": "fl-mcp-stem-benchmark-v1",
        "runs": runs, "summary": summary, "listening_required": True,
        "limits": "Only the supplied references. Reconstruction cannot prove isolation. "
        "Do not infer genre-wide winners or combine estimates from different models.",
    }
    with (output / "benchmark.json").open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, allow_nan=False)
        handle.write("\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New local output directory")
    parser.add_argument("fixtures", type=Path, nargs="+",
                        help="Directories with mix.wav and ref-<role>.wav")
    parser.add_argument("--backend", choices=MODELS, action="append",
                        help="Select explicit backends; repeat for comparisons")
    args = parser.parse_args()
    result = benchmark(args.fixtures, args.output, args.backend or DEFAULT_MODELS)
    print(json.dumps(result["summary"], indent=2))
