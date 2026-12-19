"""Measures for searching sound: how far apart two renders are, whether a render is broken, and picking for spread.

Claude cannot listen, so the workbench's search (batch.py, scan.py, Nearby and sheets) measures:

- `features(y, sr)`: diversity.py's timbre (a Gaussian over MFCCs c1-c19) and motion (fluctuation
  patterns, how loudness moves in 12 bands at 0.5 to 16 Hz).
- `distance(a, b)`: diversity.py's combined distance on a fixed scale. diversity.py divides by the
  median pair of whatever pool it is given; here the scale is fixed once, from the founder's first
  110 workbench renders (`calibrate`), so 1.0 is a typical pair of his renders and a number means
  the same thing in every batch, scan and sheet.
- `failures(y, sr, take)`: the measurable ways a render is broken. None says a render is good.
- `spread(feats, k)`: greedy farthest-point picking, as `diversity.py --pick`.

    uv run python sketches/audition.py --calibrate [RENDER_DIR]   # print the scale from a set of renders
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diversity  # noqa: E402

# The median pair of the founder's first 110 workbench renders (2026-12-13 and 2026-12-18), from `--calibrate`.
TIMBRE_SCALE = 72.9
MOTION_SCALE = 2.85

NEAR_DUPLICATE = 0.06  # closer than 93% of the single-knob moves he made by hand (median 0.16): the same sound to the search
FAR = 1.0  # at least a typical pair apart from every keep

Feature = tuple[np.ndarray, np.ndarray, np.ndarray]  # timbre mean, timbre covariance, motion


def mono(y: np.ndarray) -> np.ndarray:
    return y.mean(axis=1) if y.ndim == 2 else y


def features(y: np.ndarray, sr: int) -> Feature:
    x = mono(np.asarray(y, dtype=np.float64))
    m, c = diversity.timbre(x, sr)
    return m, c, diversity.motion(x, sr)


def save(path: Path, f: Feature) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.stem}.tmp.npz")
    np.savez(tmp, m=f[0], c=f[1], fp=f[2])
    tmp.replace(path)


def load(path: Path) -> Feature:
    d = np.load(path)
    return d["m"], d["c"], d["fp"]


def parts(a: Feature, b: Feature) -> tuple[float, float]:
    """The timbre and motion distances, each on its fixed scale."""
    t = diversity.kl_sym((a[0], a[1]), (b[0], b[1]))
    m = float(np.linalg.norm(a[2] - b[2]))
    return t / TIMBRE_SCALE, m / MOTION_SCALE


def distance(a: Feature, b: Feature) -> float:
    t, m = parts(a, b)
    return 0.5 * (t + m)


def nearest(f: Feature, others: list[Feature]) -> tuple[int, float]:
    """The index of the closest of `others` and its distance, or (-1, inf) when there are none."""
    best, at = np.inf, -1
    for i, o in enumerate(others):
        d = distance(f, o)
        if d < best:
            best, at = d, i
    return at, float(best)


def failures(y: np.ndarray, sr: int, take: np.ndarray | None = None) -> list[str]:
    """What is measurably broken in a levelled render (-16 LUFS, soft clip above 0.7): empty when nothing is.

    - mostly silent: over three quarters of its 50 ms windows sit 40 dB or more under its loudest (a sparse
      render of struck hits sits around 60%)
    - clipped: over 1% of its samples above 0.95, the soft clip driven hard
    - DC: a mean over 0.02 of full scale
    - the take with an effect on it: mean magnitude-squared coherence with the take as read over
      100 Hz to 4 kHz above 0.1 (the worlds page's rule)
    """
    x = mono(np.asarray(y, dtype=np.float64))
    out = []
    w = max(1, int(0.05 * sr))
    if len(x) >= w:
        rms = np.sqrt(np.mean(x[: len(x) // w * w].reshape(-1, w) ** 2, axis=1) + 1e-20)
        db = 20 * np.log10(rms)
        if np.mean(db < db.max() - 40) > 0.75:
            out.append("mostly silent")
    if np.mean(np.abs(np.asarray(y)) > 0.95) > 0.01:
        out.append("clipped")
    if abs(float(np.mean(x))) > 0.02:
        out.append("DC")
    if take is not None and coherence(x, take, sr) > 0.1:
        out.append("the take with an effect on it")
    return out


def coherence(x: np.ndarray, take: np.ndarray, sr: int) -> float:
    n = min(len(x), len(take))
    if n < 4096:
        return 0.0
    f, c = signal.coherence(x[:n], take[:n], fs=sr, nperseg=4096)
    band = (f >= 100) & (f <= 4000)
    return float(np.nanmean(c[band]))


def spread(feats: list[Feature], k: int, first: int = 0) -> list[int]:
    """`k` items most unlike each other: start from `first`, then repeatedly the item whose nearest chosen item is furthest."""
    n = len(feats)
    if n == 0:
        return []
    chosen = [first]
    near = np.array([distance(feats[first], f) for f in feats])
    while len(chosen) < min(k, n):
        near[chosen] = -1.0
        nxt = int(np.argmax(near))
        chosen.append(nxt)
        near = np.minimum(near, [distance(feats[nxt], f) for f in feats])
    return chosen


def calibrate(folder: Path) -> None:
    wavs = sorted(folder.glob("*.wav"))
    if len(wavs) < 3:
        raise SystemExit(f"need at least three renders in {folder}")
    t, m = diversity.distances(wavs)
    iu = np.triu_indices(len(wavs), 1)
    print(f"{len(wavs)} renders: median timbre {np.median(t[iu]):.3g}, median motion {np.median(m[iu]):.3g}")
    print(f"current scale: timbre {TIMBRE_SCALE}, motion {MOTION_SCALE}")
    d = 0.5 * (t / TIMBRE_SCALE + m / MOTION_SCALE)
    print("on the current scale: pairs under", NEAR_DUPLICATE, f"{np.mean(d[iu] < NEAR_DUPLICATE):.1%},",
          "percentiles 1/5/25/50/75:", " ".join(f"{np.percentile(d[iu], q):.2f}" for q in (1, 5, 25, 50, 75)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--calibrate", nargs="?", const=str(diversity.Path(__file__).resolve().parents[1] / "out" / "workbench" / "renders"), metavar="DIR")
    a = ap.parse_args()
    if a.calibrate:
        calibrate(Path(a.calibrate))
    else:
        ap.print_help()
