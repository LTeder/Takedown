"""How unlike each other are a set of renders? Claude cannot listen, so it measures.

    uv run python sketches/diversity.py DIR_OR_WAV [...] [--pick K] [--skip NAME ...] [--pair A B]

Reads every WAV given (or every WAV in each directory given) and prints a
distance for every pair, each render's nearest neighbour, with `--pick K`
the K renders most unlike each other, and with `--pair A B` the distance
between two named renders (for example a palette's two rolls).

The distance averages two classic music-similarity measures:

- **timbre**: a single Gaussian over 19 MFCCs (c1-c19, so level does not
  count) per 21 ms frame, frames more than 50 dB below the loudest ignored,
  compared by symmetrised Kullback-Leibler divergence (Mandel and Ellis
  2005). Two renders score close when their sounds occupy the same tonal
  region and vary the same way, whatever order they come in.
- **motion**: fluctuation patterns, how loudness in 12 bands moves at 0.5 to
  16 Hz, averaged over 5 s windows and compared by Euclidean distance
  (Pampalk 2006). Two renders score close when the same bands pulse at the
  same rates: the groove and density, not the sounds.

Each is divided by its median over all the pairs given, so 1.0 means a
typical pair in this pool and the numbers move when the pool changes. The
pick is greedy farthest-point: the pair furthest apart, then repeatedly the
render whose nearest already-picked render is furthest away.

None of this says a render is good. It says when a set is samey, before
the founder spends time hearing that.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from scipy.fft import dct
from scipy.io import wavfile

FRAME, HOP = 1024, 512
N_MEL, N_MFCC = 40, 20
FP_BANDS, FP_HOP_S, FP_WIN = 12, 0.01, 512


def read(path: Path) -> tuple[int, np.ndarray]:
    sr, x = wavfile.read(path)
    x = x.astype(float) / (32768.0 if x.dtype == np.int16 else 1.0)
    return sr, x.mean(axis=1) if x.ndim == 2 else x


def mel_bank(sr: int, n_fft: int, n: int, lo: float = 30.0, hi: float = 16000.0) -> np.ndarray:
    mel = lambda f: 2595 * np.log10(1 + f / 700)  # noqa: E731
    hz = lambda m: 700 * (10 ** (m / 2595) - 1)  # noqa: E731
    edges = hz(np.linspace(mel(lo), mel(min(hi, sr / 2)), n + 2))
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    bank = np.zeros((n, len(f)))
    for i in range(n):
        a, c, b = edges[i : i + 3]
        bank[i] = np.clip(np.minimum((f - a) / (c - a), (b - f) / (b - c)), 0, None)
    return bank


def power_frames(x: np.ndarray, frame: int, hop: int) -> np.ndarray:
    n = 1 + max(0, len(x) - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    return np.abs(np.fft.rfft(x[idx] * np.hanning(frame), axis=1)) ** 2


def timbre(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """Mean and covariance of c1-c19 over frames within 50 dB of the loudest."""
    p = power_frames(x, FRAME, HOP)
    logmel = np.log(p @ mel_bank(sr, FRAME, N_MEL).T + 1e-10)
    level = 10 * np.log10(p.sum(axis=1) + 1e-20)
    keep = level > level.max() - 50
    c = dct(logmel[keep], type=2, norm="ortho", axis=1)[:, 1:N_MFCC]
    return c.mean(axis=0), np.cov(c, rowvar=False) + 1e-3 * np.eye(N_MFCC - 1)


def kl_sym(a: tuple, b: tuple) -> float:
    (ma, sa), (mb, sb) = a, b
    ia, ib = np.linalg.inv(sa), np.linalg.inv(sb)
    d = ma - mb
    return 0.5 * float(np.trace(ib @ sa) + np.trace(ia @ sb) + d @ (ia + ib) @ d) - len(ma)


def motion(x: np.ndarray, sr: int) -> np.ndarray:
    """Fluctuation pattern: modulation magnitude per band at 0.5-16 Hz, dB loudness, 4 Hz-weighted."""
    hop = int(sr * FP_HOP_S)
    p = power_frames(x, 2 * hop, hop)
    bank = mel_bank(sr, 2 * hop, FP_BANDS, lo=40.0)
    env = 10 * np.log10(p @ bank.T + 1e-10)  # frames x bands, dB
    env = np.maximum(env, env.max() - 60)
    mf = np.fft.rfftfreq(FP_WIN, FP_HOP_S)
    sel = (mf >= 0.5) & (mf <= 16)
    weight = 1 / (mf[sel] / 4 + 4 / mf[sel])  # fluctuation strength peaks near 4 Hz
    pats = []
    for s in range(0, max(1, env.shape[0] - FP_WIN + 1), FP_WIN // 2):
        w = env[s : s + FP_WIN]
        if len(w) < FP_WIN:
            w = np.pad(w, ((0, FP_WIN - len(w)), (0, 0)), mode="edge")
        w = w - w.mean(axis=0)
        spec = np.abs(np.fft.rfft(w * np.hanning(FP_WIN)[:, None], axis=0))[sel] / FP_WIN
        pats.append(spec * weight[:, None])
    return np.mean(pats, axis=0)


def gather(paths: list[Path], skip: set[str]) -> list[Path]:
    wavs = []
    for p in paths:
        wavs += sorted(p.glob("*.wav")) if p.is_dir() else [p]
    return [w for w in wavs if w.stem not in skip]


def label(w: Path, wavs: list[Path]) -> str:
    """The file stem, prefixed by its folder when two folders are pooled."""
    return w.stem if len({v.parent for v in wavs}) == 1 else f"{w.parent.name[-6:]}/{w.stem}"


def distances(wavs: list[Path]) -> tuple[np.ndarray, np.ndarray]:
    feats = []
    for w in wavs:
        sr, x = read(w)
        feats.append((timbre(x, sr), motion(x, sr)))
    n = len(wavs)
    t, m = np.zeros((n, n)), np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            t[i, j] = t[j, i] = kl_sym(feats[i][0], feats[j][0])
            m[i, j] = m[j, i] = float(np.linalg.norm(feats[i][1] - feats[j][1]))
    return t, m


def combine(t: np.ndarray, m: np.ndarray) -> np.ndarray:
    iu = np.triu_indices(len(t), 1)
    return 0.5 * (t / np.median(t[iu]) + m / np.median(m[iu]))


def pick(d: np.ndarray, k: int) -> list[int]:
    i, j = np.unravel_index(np.argmax(d), d.shape)
    chosen = [int(i), int(j)]
    while len(chosen) < min(k, len(d)):
        rest = [r for r in range(len(d)) if r not in chosen]
        chosen.append(max(rest, key=lambda r: d[r, chosen].min()))
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--pick", type=int, default=0, metavar="K")
    ap.add_argument("--skip", nargs="*", default=[], metavar="NAME")
    ap.add_argument("--pair", nargs=2, metavar=("A", "B"), help="also print the distance between these two renders")
    args = ap.parse_args()
    wavs = gather(args.paths, set(args.skip))
    if len(wavs) < 3:
        raise SystemExit("need at least three renders")
    names = [label(w, wavs) for w in wavs]
    t, m = distances(wavs)
    d = combine(t, m)
    iu = np.triu_indices(len(d), 1)
    w = max(7, *(len(s) for s in names))  # the header's "nearest" is 7 wide
    print(f"{len(wavs)} renders; 1.0 = the median pair. timbre and motion are shown separately, then combined.\n")
    print(f"{'render':{w}s}  nearest{'':{w - 7}s}  dist  timbre motion  mean dist")
    for i, s in enumerate(names):
        o = [j for j in range(len(d)) if j != i]
        j = min(o, key=lambda j: d[i, j])
        print(f"{s:{w}s}  {names[j]:{w}s}  {d[i, j]:4.2f}  {t[i, j] / np.median(t[iu]):5.2f}  {m[i, j] / np.median(m[iu]):5.2f}"
              f"  {d[i, o].mean():5.2f}")
    print(f"\nmean pairwise distance {d[iu].mean():.2f}, closest pair {d[iu].min():.2f}")
    if args.pair:
        idx = []
        for want in args.pair:
            hit = [i for i, w in enumerate(wavs) if want in (w.stem, names[i])]
            if len(hit) != 1:
                raise SystemExit(f"--pair: {want!r} matches {len(hit)} renders; use the folder-prefixed name shown above")
            idx.append(hit[0])
        i, j = idx
        print(f"\n{names[i]} to {names[j]}: {d[i, j]:.2f} (timbre {t[i, j] / np.median(t[iu]):.2f}, motion {m[i, j] / np.median(m[iu]):.2f})")
    if args.pick:
        chosen = pick(d, args.pick)
        sub = d[np.ix_(chosen, chosen)]
        print(f"\nmost unlike each other ({len(chosen)}): " + ", ".join(names[c] for c in chosen))
        print(f"  their closest pair {sub[np.triu_indices(len(sub), 1)].min():.2f}")


if __name__ == "__main__":
    main()
