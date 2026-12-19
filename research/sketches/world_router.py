"""Worlds router: a take re-voiced section by section, in its own timing.

    uv run python sketches/world_router.py [--quick]

The take is cut where it changes (Foote checkerboard novelty on log-mel plus
evidence columns, boundaries snapped to changes in voicing and kept out of
pauses, no section longer than 8 s) and each section is labelled pitched,
onset-dense or noise. A setting fixes which worlds each label gets, in a
fixed rotation, so a setting is recognisable across excerpts; the seed only
moves each world's preparation point. Six engines, all non-causal:

- ModalStrike: soft / mid / hard banks of stiff-string, plate or bar modes
  struck by his own mouth transients (softened by a low-pass and a 1 ms
  rise, on purpose), harder and brighter hits exciting the harder bank, a
  one-sided contact spring, plus a friction layer from his voicing or breath
  level so material that is not a hit still sounds.
- Bow: the same banks excited only by noise shaped by his level, with the
  bank tracking his f0. No part of his waveform is in it.
- FM: 2 to 6 detuned FM voices on his f0 (or per-hit pitches on the scale of
  his key), inharmonic modulator ratios, index from his brightness and level.
  No part of his waveform is in it.
- PartialRemap: up to 150 drifting partials, amplitudes read at k*f0 of his
  spectrum, frequencies re-placed at f0*k**s with s well away from 1.
- ResonatorCloud: phase-randomised audio driving band-passes whose chord
  tones are re-voiced every 2 to 4 s and glide against his f0 contour, with
  Q and gain following his loudness and brightness.
- GrainSwarm: Poisson pulsar grains, density from his level, each rung
  through a small modal ring tuned to his key.

Each section is then tilted so its spectral centroid follows the take's own
(times a per-setting brightness factor), made to follow his RMS envelope
(12 ms attack, 80 ms release), level matched to the take's own section
balance, cross-faded 100-400 ms, and limited. Output length equals input
length; nothing is quantised, looped or turned into notes.
Offline, numpy + numba. Claude cannot hear: everything printed is measured,
not heard.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
import time
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numba
import numpy as np
from numba import njit, prange
from scipy import ndimage, signal
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diversity  # noqa: E402
import precheck  # noqa: E402
import render as audio_render  # noqa: E402
import world_api  # noqa: E402

numba.set_num_threads(4)

ROOT = HERE.parent.parent
BIN = ROOT / "target" / "release" / "takedown"
GOLDEN = HERE.parent / "data" / "golden"
OUT = HERE.parent / "out" / "sketches" / "worlds" / "router"
WORK = OUT / "_work"
SCRATCH = OUT / "_png"
SR = 48000
HOP = 240  # one 200 Hz control frame
TOP_HZ = 12000.0
CAP_S = 8.0  # no section longer than this
CAP_LONG_S = 9.0

EXCERPTS = [
    # name, take, from, to, kind
    ("beatbox-t0-65-90", "takedown0", 65, 90, "steady beatbox"),
    ("hum-t1-28-53", "takedown1", 28, 53, "hum / sung"),
    ("breath-t1-152-180", "takedown1", 152, 180, "abstract / breathy"),
    ("dense-t0-149-179", "takedown0", 149, 179, "dense mixed"),
]
LONG = ("long-t0-60-150", "takedown0", 60, 150, "90 s of the first take")


# ------------------------------------------------------------------ settings
# A setting is a fixed engine rotation per section label, plus the ranges the
# seed draws each world's preparation point from. Engine choice never uses the
# seed: only parameters do.

M = lambda eng, **ov: (eng, ov)

SETTINGS = {
    "iron-lattice": dict(
        desc="bright struck metal: strings, plates and bars hit where his transients fall, bowed metal that follows his pitch, stretched voices, bell FM",
        plan=dict(
            dense=[M("modal", fam="string"), M("fm", mode="hit"), M("modal", fam="plate"), M("grain")],
            pitched=[M("bow", fam="string"), M("partial"), M("bow", fam="bar")],
            noise=[M("modal", fam="bar", fric=0.9), M("cloud"), M("bow", fam="plate")],
        ),
        fam=("string", "plate", "bar"), B=(0.003, 0.02), t60=(0.6, 1.4), kc=(0.6, 2.0), stretch=[(1.14, 1.28)],
        tilt=(-1.0, 1.0), drift=(4, 12), voicing=("quartal", "bell"), glide=(0.5, 1.0), body="metal", gamma=(1.2, 1.6),
        fm=[(1.4142, 2.76), (2.0, 5.4), (3.5, 1.0)], fm_index=(3.0, 6.0), fm_tau=(0.12, 0.35), fm_detune=8, fm_voices=2,
        bright=1.1, ceil=1.0, exc_lp=11000.0, tmod=(1.5, 3.5),
    ),
    "glass-choir": dict(
        desc="dark, smooth, vocal: compressed partial ladders, soft plates, low-index FM choirs, wide fifths resonating on his pitch",
        plan=dict(
            dense=[M("fm", mode="hit"), M("modal", fam="plate"), M("grain")],
            pitched=[M("partial"), M("fm", mode="sustain"), M("bow", fam="plate")],
            noise=[M("cloud"), M("bow", fam="plate"), M("grain")],
        ),
        fam=("plate",), B=(0.0003, 0.002), t60=(0.5, 1.2), kc=(0.0, 0.4), stretch=[(0.76, 0.88)],
        tilt=(-2.5, -0.5), drift=(6, 18), voicing=("fifths", "lydian"), glide=(1.2, 2.0), body="harmonic", gamma=(1.0, 1.3),
        fm=[(1.0, 2.0), (2.0, 3.0), (1.0, 3.0)], fm_index=(0.8, 2.2), fm_tau=(0.25, 0.6), fm_detune=14, fm_voices=3,
        bright=0.65, ceil=0.55, exc_lp=4500.0, tmod=(0.3, 1.0),
    ),
    "swarm-fog": dict(
        desc="grainy and swarming: pulsar swarms, detuned FM swarms on his pitch, dry wooden bars, bowed bars, drifting resonators",
        plan=dict(
            dense=[M("grain"), M("modal", fam="bar"), M("fm", mode="hit", voices=3)],
            pitched=[M("fm", mode="sustain", voices=6), M("grain"), M("bow", fam="bar")],
            noise=[M("grain"), M("cloud"), M("fm", mode="sustain", voices=5)],
        ),
        fam=("bar", "string"), B=(0.0005, 0.005), t60=(0.2, 0.6), kc=(0.0, 1.0), stretch=[(1.3, 1.5)],
        tilt=(0.0, 2.0), drift=(18, 40), voicing=("minor9", "quartal"), glide=(0.8, 1.6), body="fifths", gamma=(1.6, 2.2),
        fm=[(1.0, 1.5), (0.5, 2.01), (1.0, 2.03)], fm_index=(1.5, 4.0), fm_tau=(0.06, 0.2), fm_detune=25, fm_voices=6,
        bright=0.9, ceil=0.8, exc_lp=7000.0, tmod=(1.5, 3.0),
    ),
    "wide-mix": dict(
        desc="one rotation through all six worlds, section after section",
        plan=dict(
            dense=[M("modal", fam="string"), M("grain"), M("fm", mode="hit"), M("modal", fam="plate"), M("cloud")],
            pitched=[M("partial"), M("bow", fam="string"), M("fm", mode="sustain"), M("cloud"), M("bow", fam="plate")],
            noise=[M("cloud"), M("grain"), M("bow", fam="plate"), M("modal", fam="bar", fric=0.9), M("fm", mode="sustain", voices=5)],
        ),
        fam=("string", "plate", "bar"), B=(0.0005, 0.012), t60=(0.4, 1.4), kc=(0.0, 1.5), stretch=[(0.78, 0.88), (1.14, 1.28)],
        tilt=(-2.0, 1.0), drift=(6, 25), voicing=("quartal", "fifths", "lydian", "minor9", "bell"), glide=(0.6, 1.6),
        body="metal", gamma=(1.0, 2.0),
        fm=[(1.4142, 2.76), (1.0, 2.0), (1.0, 1.5), (2.0, 3.0)], fm_index=(1.5, 5.0), fm_tau=(0.08, 0.4), fm_detune=14, fm_voices=3,
        bright=0.9, ceil=1.0, exc_lp=8000.0, tmod=(1.0, 3.0),
    ),
}
SETTINGS_ORDER = list(SETTINGS)
VOICINGS = dict(
    quartal=[0, 5, 10, 15, 20],
    bell=[0, 3, 6, 10, 14, 17],
    fifths=[0, 7, 12, 19, 24],
    lydian=[0, 4, 7, 11, 18],
    minor9=[0, 3, 7, 10, 14],
)
BODIES = dict(metal=[1.0, 2.76, 5.4], harmonic=[1.0, 2.0, 3.0], fifths=[1.0, 1.5, 2.25])
# how much of an engine's own envelope the follower removes before applying his (modal keeps its decays)
BETA = dict(modal=0.8, bow=0.9, fm=0.9, partial=0.9, cloud=0.9, grain=0.9)


# ------------------------------------------------------------------ excerpt


@dataclass
class Take:
    """One whole take, analysed once."""
    name: str
    x: np.ndarray
    fr: np.ndarray
    cand: np.ndarray
    key: float
    floor: float


@dataclass
class Excerpt:
    name: str
    kind: str
    t0: float
    x: np.ndarray
    fr: np.ndarray
    cand: np.ndarray  # onset candidates: time (s, excerpt-relative), strength, picked
    key: float
    n: int = 0
    nf: int = 0
    f0f: np.ndarray = None  # filled f0 per frame
    vp: np.ndarray = None
    L: np.ndarray = None  # 0..1 level
    anchor: np.ndarray = None  # per-frame pitch anchor in Hz
    breath: np.ndarray = None
    lcf: np.ndarray = None  # log2 centroid per frame
    hb: np.ndarray = None  # brightness 0..1 per frame
    lf: np.ndarray = None  # log2 of the pitch he is at (f0 where voiced, anchor elsewhere), per frame
    real: np.ndarray = None  # onset candidates that are real hits (picked and clearly above the take's floor)
    env_db: np.ndarray = None  # his RMS envelope per sample, dB
    env_top: float = 0.0
    cent_t: np.ndarray = None  # his spectral centroid per STFT frame (Hz), smoothed
    logc_lo: float = 0.0
    logc_hi: float = 1.0
    bed: np.ndarray = None
    bounds: list = field(default_factory=list)
    labels: list = field(default_factory=list)
    seg_note: str = ""
    mag: np.ndarray = None  # log-mel source STFT, kept for re-segmenting
    base: "Excerpt" = None  # a segmented copy points at the excerpt it was cut from (shares the noise bed)
    segs: dict = field(default_factory=dict)

    def at(self, c: np.ndarray, a: int, b: int) -> np.ndarray:
        """A per-frame curve at every sample of [a, b)."""
        return np.interp(np.arange(a, b) / HOP, np.arange(len(c)), c)

    def at_blk(self, c: np.ndarray, a: int, b: int, blk: int) -> np.ndarray:
        return np.interp((a + np.arange(0, b - a, blk) + blk / 2) / HOP, np.arange(len(c)), c)


def fold(f: float, lo: float, hi: float) -> float:
    while f < lo:
        f *= 2
    while f >= hi:
        f /= 2
    return f


def load_take(name: str) -> Take:
    WORK.mkdir(parents=True, exist_ok=True)
    wav = GOLDEN / f"{name}.wav"
    sr, x = audio_render.read_mono(wav)
    assert sr == SR
    fr, _ = precheck.analyze(BIN, wav, WORK)
    on = np.atleast_1d(np.genfromtxt(WORK / f"{name}.onsets.csv", delimiter=",", names=True))
    loud = fr["loudness_db"]
    floor = np.percentile(loud, 10)
    m = (fr["voiced_p"] >= 0.6) & (loud > floor + 12)
    key = fold(float(np.median(fr["f0_hz"][m])) if m.sum() > 50 else 110.0, 70, 140)
    return Take(name, x, fr, on, key, float(floor))


@njit(fastmath=True)
def env_follow(x, att, rel):
    """RMS envelope with separate attack and release one-poles on the squared signal."""
    out = np.empty(x.size)
    s = 0.0
    for i in range(x.size):
        v = x[i] * x[i]
        c = att if v > s else rel
        s += c * (v - s)
        out[i] = s
    return np.sqrt(out)


def env_db_of(y: np.ndarray) -> np.ndarray:
    att = 1 - np.exp(-1 / (0.012 * SR))
    rel = 1 - np.exp(-1 / (0.080 * SR))
    return 20 * np.log10(env_follow(np.ascontiguousarray(y, dtype=np.float64), att, rel) + 1e-9)


def stft_pow(x: np.ndarray):
    f, _, Z = signal.stft(x, SR, nperseg=1024, noverlap=768)
    return f, Z


def make_excerpt(t: Take, name: str, a_s: float, b_s: float, kind: str) -> Excerpt:
    a, b = int(a_s * SR), int(b_s * SR)
    i0, i1 = int(a_s * 200), int(b_s * 200)
    fr = t.fr[i0:i1]
    c = t.cand
    sel = (c["time_s"] >= a_s) & (c["time_s"] < b_s - 0.05)
    cand = np.zeros(sel.sum(), dtype=[("t", float), ("strength", float), ("picked", float)])
    cand["t"], cand["strength"], cand["picked"] = c["time_s"][sel] - a_s, c["strength"][sel], c["picked"][sel]
    ex = Excerpt(name, kind, a_s, t.x[a:b].copy(), fr, cand, t.key)
    ex.n, ex.nf = len(ex.x), len(fr)
    loud = fr["loudness_db"]
    floor = np.percentile(loud, 10)
    top = np.percentile(loud, 96)
    ex.L = np.clip(ndimage.uniform_filter1d(np.clip((loud - floor - 2.0) / max(top - floor - 2.0, 6.0), 0, 1), 5), 0.0, 1.0)
    ex.vp = ndimage.uniform_filter1d(fr["voiced_p"].astype(float), 5)
    # f0 only where tracked (voiced_p gate); filled in log domain, held at the edges
    f0 = fr["f0_hz"].astype(float).copy()
    ok = (fr["voiced_p"] >= 0.3) & (loud > floor + 8) & (f0 > 40) & (f0 < 800)
    ok &= np.r_[False, np.abs(np.diff(np.log2(np.maximum(f0, 1e-3)))) < 0.5]  # no octave jumps in one frame
    if ok.sum() > 10:
        lf = np.log2(np.maximum(f0, 1e-3))
        lf[~ok] = np.interp(np.flatnonzero(~ok), np.flatnonzero(ok), lf[ok])
        f0 = 2 ** ndimage.median_filter(lf, 5)
    else:
        f0 = np.full(ex.nf, ex.key)
    ex.f0f = f0
    # pitch anchor: median of tracked f0 within +-2 s when there is enough of it, else the take's key
    anchor = np.full(ex.nf, t.key)
    idx = np.flatnonzero(ok)
    for i in range(0, ex.nf, 10):
        j = idx[(idx >= i - 400) & (idx <= i + 400)]
        if len(j) >= 40:
            anchor[i : i + 10] = np.median(f0[j])
    ex.anchor = ndimage.uniform_filter1d(anchor, 200)
    w = np.clip(ex.vp * 1.5, 0, 1)
    ex.lf = ndimage.uniform_filter1d(w * np.log2(ex.f0f) + (1 - w) * np.log2(ex.anchor), 7)
    cpp = fr["cpp_db"].astype(float)
    ex.breath = np.clip(ndimage.uniform_filter1d(np.clip((np.percentile(cpp, 70) - cpp) / 6.0, 0, 1), 15), 0, 1) * 0.8
    lc = np.log2(np.maximum(fr["centroid_hz"].astype(float), 100.0))
    ex.lcf = lc
    ex.logc_lo, ex.logc_hi = np.percentile(lc, 10), np.percentile(lc, 90)
    ex.hb = ndimage.uniform_filter1d(np.clip((lc - ex.logc_lo) / (ex.logc_hi - ex.logc_lo + 1e-9), 0, 1), 5)
    # real hits: picked, and a peak clearly above the take's own floor (a breath click is not a hit)
    pk = np.array([np.max(loud[int(tt * 200) : int(tt * 200) + 6]) if int(tt * 200) < ex.nf else -99 for tt in cand["t"]])
    stand = np.array([pk[j] - np.percentile(loud[max(0, int(tt * 200) - 300) : int(tt * 200) + 300], 20) if int(tt * 200) < ex.nf else 0
                      for j, tt in enumerate(cand["t"])])
    ex.real = (cand["picked"] == 1) & (pk > t.floor + 18) & (stand > 16)  # stands out of its own 3 s neighbourhood
    # his RMS envelope and his centroid track, for the follower and the tilt
    ex.env_db = env_db_of(ex.x)
    ex.env_top = float(np.percentile(ex.env_db, 99))
    f, Z = stft_pow(ex.x)
    P = np.abs(Z) ** 2
    fk = np.maximum(f, 50.0)[:, None]
    num = ndimage.uniform_filter1d((fk * P).sum(0), 150, mode="nearest")
    den = ndimage.uniform_filter1d(P.sum(0), 150, mode="nearest")
    ex.cent_t = num / (den + 1e-30)
    return ex


# -------------------------------------------------------------- segmentation


def mel_filters(n_mels=64, nfft=2048, lo=40.0, hi=12000.0) -> np.ndarray:
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = imel(np.linspace(mel(lo), mel(hi), n_mels + 2))
    bins = np.fft.rfftfreq(nfft, 1 / SR)
    fb = np.zeros((n_mels, len(bins)))
    for i in range(n_mels):
        l, c, r = pts[i : i + 3]
        fb[i] = np.clip(np.minimum((bins - l) / (c - l), (r - bins) / (r - c)), 0, None)
    return fb


def frames_of(x: np.ndarray, win: int, hop: int, nfft: int, chunk: int = 2000) -> np.ndarray:
    """Magnitude STFT (frames, bins), frame i centred on sample i*hop."""
    w = np.hanning(win)
    xp = np.pad(x, (win // 2, win))
    nfr = len(x) // hop + 1
    out = np.empty((nfr, nfft // 2 + 1), np.float32)
    for s in range(0, nfr, chunk):
        e = min(nfr, s + chunk)
        ix = (np.arange(s, e)[:, None] * hop) + np.arange(win)[None, :]
        out[s:e] = np.abs(np.fft.rfft(xp[ix] * w, nfft, axis=1))
    return out


def snap_frame(ex: Excerpt, i: int, rad: int, cv: np.ndarray, cl: np.ndarray, Ls: np.ndarray, w: int = 100) -> int:
    """Move a boundary (control frame i) within +-rad frames to where voicing changes most, never into a pause."""
    nf = ex.nf
    lo, hi = max(w, i - rad), min(nf - w, i + rad)
    if hi <= lo:
        return int(np.clip(i, 1, nf - 1))
    c = np.arange(lo, hi)
    vb, va = (cv[c] - cv[c - w]) / w, (cv[c + w] - cv[c]) / w
    cb, ca = (cl[c] - cl[c - w]) / w, (cl[c + w] - cl[c]) / w
    sc = np.abs(va - vb) + 0.1 * np.abs(ca - cb) - 1.0 * (Ls[c] < 0.12) - 0.3 * np.abs(c - i) / rad
    return int(c[np.argmax(sc)])


def segment(ex: Excerpt, min_len: float, max_secs: int, cap_s: float, per_s: float = 12.0, scale: float = 1.0) -> None:
    """Foote novelty on log-mel + evidence; sets ex.bounds (sample indices, including 0 and n)."""
    src = ex.base if ex.base is not None else ex
    if src.mag is None:
        src.mag = frames_of(ex.x, 1200, HOP, 2048)
    mag = src.mag
    mel = 10 * np.log10(mag.astype(np.float64) ** 2 @ mel_filters().T + 1e-10)
    nf = min(len(mel), ex.nf)
    fr = ex.fr[:nf]
    dens = np.convolve(np.isin(np.arange(nf), (ex.cand["t"][ex.real] * 200).astype(int)).astype(float), np.ones(200), "same")
    cols = np.stack([fr["loudness_db"], fr["cpp_db"], np.log2(np.maximum(fr["centroid_hz"], 100)), fr["voiced_p"], dens], 1)
    z = lambda a: (a - a.mean(0)) / (a.std(0) + 1e-9)
    feat = np.hstack([z(mel[:nf]), 2.5 * z(cols)])
    pool = 10  # 20 Hz
    m = nf // pool
    feat = feat[: m * pool].reshape(m, pool, -1).mean(1)
    feat = feat - feat.mean(0)
    feat /= np.linalg.norm(feat, axis=1, keepdims=True) + 1e-9
    ssm = feat @ feat.T
    half = int(round(40 * float(np.clip(scale, 0.35, 1.5))))  # 4 s kernel at 20 Hz
    g = np.exp(-0.5 * (np.arange(-half, half) / (half * 0.6)) ** 2)
    kern = np.outer(g, g) * np.outer(np.sign(np.arange(-half, half) + 0.5), np.sign(np.arange(-half, half) + 0.5))
    p = np.pad(ssm, half, mode="reflect")
    nov = np.array([np.sum(p[t : t + 2 * half, t : t + 2 * half] * kern) for t in range(m)])
    Lm = ex.L[: m * pool].reshape(m, pool).mean(1)
    nov = np.maximum(nov, 0) * (0.3 + 0.7 * np.clip(Lm / 0.5, 0, 1))  # a pause is a poor place to cut
    edge = int(min_len * 20)
    nov[:edge] = 0
    nov[m - edge :] = 0
    pk, _ = signal.find_peaks(nov, distance=edge)
    order = pk[np.argsort(-nov[pk])]
    thr = nov[pk].mean() - 0.25 * nov[pk].std() if len(pk) else 0
    dur = ex.n / SR
    min_b = max(2, int(dur / per_s))  # about one boundary per 12 s
    chosen: list[int] = []
    for p_ in order:
        if len(chosen) >= max_secs - 1:
            break
        if nov[p_] < thr and len(chosen) >= min_b:
            break
        if all(abs(p_ - c) >= edge for c in chosen):
            chosen.append(p_)
    note = "novelty peaks"
    while len(chosen) < min_b:  # top up at the middle of the longest stretch
        pts = [0] + sorted(chosen) + [m]
        gaps = np.diff(pts)
        k = int(np.argmax(gaps))
        chosen.append(pts[k] + int(gaps[k] // 2))
        note = "novelty peaks plus even top-up"
    # snap to voicing changes (control frames)
    cv = np.r_[0.0, np.cumsum(ex.vp)]
    cl = np.r_[0.0, np.cumsum(ex.lcf)]
    Ls = ndimage.uniform_filter1d(ex.L, 60)
    cuts = sorted(snap_frame(ex, int(c * pool), 240, cv, cl, Ls) for c in chosen)

    guard = int(400 * float(np.clip(scale, 0.3, 1.5)))

    def clean(cs: list[int], mind: int = guard) -> list[int]:
        out: list[int] = []
        for c in sorted(cs):
            if c > guard and ex.nf - c > guard and all(abs(c - o) >= mind for o in out):
                out.append(c)
        return out

    cuts = clean(cuts)
    n_split = 0
    capf = int(cap_s * 200)
    extra: list[int] = []
    pts = [0] + cuts + [ex.nf]
    for s, e in zip(pts[:-1], pts[1:]):
        if e - s > capf:
            parts = int(np.ceil((e - s) / capf))
            for k in range(1, parts):
                extra.append(snap_frame(ex, s + (e - s) * k // parts, 200, cv, cl, Ls))
                n_split += 1
    cuts = clean(cuts + extra)
    ex.seg_note = f"{note}; snapped to voicing changes; {n_split} cuts added by the {cap_s:.0f} s cap"
    ex.bounds = [0] + [c * HOP for c in cuts] + [ex.n]
    # labels: voiced share, hit rate (real hits only), flatness
    ex.labels = []
    flat = np.exp(np.mean(np.log(mag[:, 4:200] + 1e-6), 1)) / (np.mean(mag[:, 4:200], 1) + 1e-9)
    for s, e in zip(ex.bounds[:-1], ex.bounds[1:]):
        f0_, f1_ = s // HOP, min(e // HOP, ex.nf)
        voiced = float(np.mean((ex.fr["voiced_p"][f0_:f1_] >= 0.5) & (ex.L[f0_:f1_] > 0.15)))
        rate = float(np.sum(ex.real & (ex.cand["t"] * SR >= s) & (ex.cand["t"] * SR < e)) / ((e - s) / SR))
        label = "pitched" if voiced >= 0.4 else ("dense" if rate >= 1.5 else "noise")
        ex.labels.append(dict(label=label, voiced=voiced, rate=rate, flat=float(np.mean(flat[f0_:f1_])),
                              loud=float(np.mean(ex.fr["loudness_db"][f0_:f1_]))))


# ------------------------------------------------------------- modal / bow


@njit(fastmath=True)
def bank(e, starts, fr_hz, r_base, gain, fscale, dscale, kc, gap, blk):
    M_ = fr_hz.size
    n = e.shape[1]
    y1 = np.zeros(M_)
    y2 = np.zeros(M_)
    a1 = np.zeros(M_)
    a2 = np.zeros(M_)
    g = np.zeros(M_)
    out = np.zeros(n)
    prev = 0.0
    fsm = 0.0
    nblk = (n + blk - 1) // blk
    for b in range(nblk):
        for m in range(M_):
            w = 2 * np.pi * fr_hz[m] * fscale[b] / 48000.0
            r = r_base[m] ** dscale[b]
            a1[m] = 2 * r * np.cos(w)
            a2[m] = -r * r
            g[m] = gain[m] * np.sin(w)
            if abs(y1[m]) < 1e-20 and abs(y2[m]) < 1e-20:  # flush denormals: a decayed mode is silent
                y1[m] = 0.0
                y2[m] = 0.0
        for i in range(b * blk, min(n, (b + 1) * blk)):
            f = 0.0
            if kc > 0.0 and prev > gap:
                f = min(kc * (prev - gap) ** 2, 3.0)
            fsm += 0.5 * (f - fsm)  # the contact force is smoothed (about 5 kHz) so the spring does not spray broadband clicks
            f = fsm
            s = 0.0
            for k in range(3):
                x = e[k, i] - f
                for m in range(starts[k], starts[k + 1]):
                    y0 = a1[m] * y1[m] + a2[m] * y2[m] + g[m] * x
                    y2[m] = y1[m]
                    y1[m] = y0
                    s += y0
            out[i] = s
            prev = s
    return out


def mode_set(fam: str, f_base: float, rng, B: float, alpha: float, ceiling: float, t60_0: float, d: float,
             xpos: float, knee: float, nmax: int = 420):
    """Frequencies, per-sample decay factors and gains of one material."""
    if fam == "string":
        idx = np.arange(1, 500)
        ratio = idx * np.sqrt(1 + B * idx**2)
        comb = np.abs(np.sin(np.pi * idx * xpos))
    elif fam == "bar":
        idx = np.arange(1, 80)
        beta = np.where(idx == 1, 1.506, idx + 0.5)
        ratio = (beta / 1.506) ** 2
        comb = np.abs(np.sin(np.pi * idx * xpos + 0.7))
    else:
        mm, nn = np.meshgrid(np.arange(1, 41), np.arange(1, 41))
        v = (mm**2 + (alpha * nn) ** 2).ravel()
        o = np.argsort(v)
        ratio = v[o] / v[o][0]
        comb = np.abs(np.sin(np.pi * mm.ravel()[o] * xpos) * np.sin(np.pi * nn.ravel()[o] * (xpos * 0.7 + 0.15)))
    f = f_base * ratio
    ok = f < ceiling
    f, comb, ratio = f[ok], comb[ok], ratio[ok]
    # every mode doubled with a small detune (two polarisations): density and beating, not sparse lines
    f0_, c0_ = f, comb
    f, comb = [f0_], [c0_]
    for _ in range(2):
        f.append(f0_ * (1 + rng.uniform(0.0015, 0.008, f0_.size) * rng.choice([-1, 1], f0_.size)))
        comb.append(c0_ * rng.uniform(0.4, 1.0, f0_.size))
    f, comb = np.concatenate(f), np.concatenate(comb)
    keep = np.argsort(f)[:nmax]
    f, comb = f[keep], comb[keep]
    t60 = np.maximum(0.012, t60_0 * np.clip((f_base / f) ** d, 0.03, 1.0))
    r = np.exp(-6.908 / (t60 * SR))
    gain = (0.06 + comb) * (f / f_base) ** -0.35 / (1 + (f / knee) ** 2) * rng.uniform(0.7, 1.0, f.size)
    return f, r, gain


def pick_strikes(ex: Excerpt, a: int, b: int, amt: float = 1.0) -> np.ndarray:
    """Onset sample indices in [a, b): the picked ones, plus the strongest others so a hum still gets struck."""
    c = ex.cand
    inside = (c["t"] * SR >= a) & (c["t"] * SR < b - 2000)
    ci = c[inside]
    take = ci["picked"] == 1
    if amt < 1.0 and take.any():  # fewer hits strike it: only the strongest picked ones stay
        pi = np.flatnonzero(take)
        take[pi[np.argsort(ci["strength"][pi])[: pi.size - int(np.ceil(amt * pi.size))]]] = False
    need = max(0, int(1.5 * (b - a) / SR * amt) - take.sum())
    rest = np.flatnonzero(~take)
    if need and rest.size:
        take[rest[np.argsort(-ci["strength"][rest])[:need]]] = True
    t = np.sort(ci["t"][take])
    keep = [t[0]] if t.size else []
    for v in t[1:]:
        if v - keep[-1] > 0.05:
            keep.append(v)
    return (np.array(keep) * SR).astype(int)


def hardness_w(ex: Excerpt, a: int, b: int) -> np.ndarray:
    """(3, n) weights of the soft / mid / hard banks from his brightness, per sample."""
    h = ex.at(ex.hb, a, b)
    w = np.stack([(1 - h) ** 2, 4 * h * (1 - h), h**2])
    return w / (np.sqrt(np.sum(w**2, 0)) + 1e-9)


def strike_excitation(ex: Excerpt, a: int, b: int, P: dict) -> tuple[np.ndarray, int]:
    """His own mouth transients as hammers. Softened on purpose: a low-pass at the setting's exc_lp and a 1 ms rise,
    so the raw click does not ride on the bank, only its weight and brightness do."""
    n = b - a
    e = np.zeros((3, n))
    strikes = pick_strikes(ex, a, b, P["hits"]) - a
    loud = ex.fr["loudness_db"]
    peaks = np.array([np.max(loud[i // HOP : i // HOP + 6]) for i in (strikes + a)]) if strikes.size else np.zeros(0)
    ref = np.percentile(loud, 97)
    lp = signal.butter(2, min(P["exc_lp"], 20000) / (SR / 2), "low")
    L_, W = 96, 1920
    for s, pk in zip(strikes, peaks):
        s0 = a + s
        seg = ex.x[max(0, s0 - L_) : s0 + W].copy()
        if seg.size < 200:
            continue
        cent = float(np.mean(ex.fr["centroid_hz"][s0 // HOP : s0 // HOP + 4]))
        hp = signal.butter(1, np.clip(0.15 * cent, 100, 3000) / (SR / 2), "high")
        seg = signal.lfilter(*lp, signal.lfilter(*hp, seg))
        env = np.ones(seg.size)
        rise = min(48, seg.size // 2)
        env[:rise] = np.linspace(0, 1, rise)
        tail = int(seg.size * 0.6)
        env[-tail:] = 0.5 * (1 + np.cos(np.pi * np.arange(tail) / tail))
        seg *= env
        seg /= np.max(np.abs(seg)) + 1e-9
        amp = float(np.clip(10 ** ((pk - ref) / 20 * 0.7), 0.05, 1.0))
        h = float(np.clip((np.log2(max(cent, 100)) - ex.logc_lo) / (ex.logc_hi - ex.logc_lo + 1e-9), 0, 1))
        w = np.array([(1 - h) ** 2, 2 * h * (1 - h) * 2, h**2])
        w /= np.sqrt(np.sum(w**2)) + 1e-9
        for k in range(3):
            e[k, s : s + seg.size] += w[k] * amp * seg[: n - s]
    return e, int(strikes.size)


def friction_excitation(ex: Excerpt, a: int, b: int, P: dict, rng, weight: np.ndarray) -> np.ndarray:
    """Bowing: noise with a slow stick-slip wobble, scaled by `weight` (his level). No part of his waveform."""
    n = b - a
    z = rng.standard_normal(n)
    lpf = signal.butter(2, min(P["exc_lp"], 20000) / (SR / 2), "low")
    z = signal.lfilter(*lpf, z)
    lp = np.exp(-2 * np.pi * 6 / SR)
    m = signal.lfilter([1 - lp], [1, -lp], rng.standard_normal(n))
    m /= m.std() + 1e-9
    amp = weight * np.clip(1 + 0.35 * m, 0.2, None)
    return hardness_w(ex, a, b) * (z * amp)[None, :]


def eng_modal(ex: Excerpt, a: int, b: int, P: dict, rng, bowed: bool = False) -> np.ndarray:
    n = b - a
    blk = 48
    # tuning: the bank sits on his key; a bowed bank follows his f0 contour
    lf_b = ex.at_blk(ex.lf, a, b, blk)
    med_f = float(2 ** np.median(lf_b))
    tune = med_f if bowed else float(np.median(ex.anchor[a // HOP : b // HOP + 1]))
    rngs = dict(string=(82, 165), plate=(110, 220), bar=(55, 110)) if bowed else dict(string=(55, 110), plate=(90, 200), bar=(40, 80))
    base = fold(tune, *rngs[P["fam"]])
    cm = P["ceil"]
    fs, rs, gs, starts = [], [], [], [0]
    for ceil, tm, bm, knee in [(3500, 0.25, 0.5, 3500), (8000, 0.7, 1.0, 7500), (TOP_HZ, 1.6, 1.6, 12000)]:
        f, r, g = mode_set(P["fam"], base, rng, P["B"] * bm, P["alpha"], ceil * cm, P["t60"] * tm * (1.6 if bowed else 1.0),
                           P["d"], P["xpos"], knee * cm)
        fs.append(f), rs.append(r), gs.append(g)
        starts.append(starts[-1] + f.size)
    fr_hz, r_base, gain = np.concatenate(fs), np.concatenate(rs), np.concatenate(gs)
    starts = np.array(starts, np.int64)
    L = ex.at(ex.L, a, b)
    vp = ex.at(ex.vp, a, b)
    dscale = 2 ** (-(ex.at_blk(ex.L, a, b, blk) - 0.5) * 1.2)
    if bowed:
        fscale = np.clip(2 ** (lf_b) / med_f, 0.5, 1.6) * 2 ** ((ex.at_blk(ex.hb, a, b, blk) - 0.5) * P["tmod"] * 0.5 / 12)
        e = friction_excitation(ex, a, b, P, rng, L ** P["gam"])
        if P["hits"] > 1:  # asked for more of his hits: they strike the bowed bank too, up to 2.5 times the bow's own level
            es, nstr = strike_excitation(ex, a, b, P)
            if nstr:
                rb = np.sqrt(np.mean(bank(e, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk) ** 2)) + 1e-12
                rs_ = np.sqrt(np.mean(bank(es, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk) ** 2)) + 1e-12
                e = e + es * ((P["hits"] - 1) * 2.5 * rb / rs_)
        y = bank(e, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk)
        P["modes"] = int(fr_hz.size)
        return y
    f0c = np.log2(ex.f0f) - ndimage.uniform_filter1d(np.log2(ex.f0f), 400)
    cents = np.clip(f0c * 1200, -25, 25) * ex.vp
    # tension modulation: the whole bank bends with his brightness (a few semitones peak to peak), so no fixed comb sits under him
    fscale = 2 ** (ex.at_blk(cents, a, b, blk) * P["microtune"] / 1200 + (ex.at_blk(ex.hb, a, b, blk) - 0.5) * P["tmod"] / 12)
    e, nstr = strike_excitation(ex, a, b, P)
    if P["fric"] > 0:
        # a continuous layer so material that is not a hit still sounds: friction at his voicing (dense) or breath (noise) level
        wt = (0.3 + 0.7 * np.clip(vp * 1.5, 0, 1)) * L if P["label"] == "dense" else L ** 1.2
        ef = friction_excitation(ex, a, b, P, rng, wt)
        ys = bank(e, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk) if nstr else np.zeros(n)
        yf = bank(ef, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk)
        rs_, rf_ = np.sqrt(np.mean(ys**2)), np.sqrt(np.mean(yf**2)) + 1e-12
        e = e + ef * (P["fric"] * rs_ / rf_ if rs_ > 1e-9 else 1.0)
    if P["kc"] > 0:
        dry = bank(e, starts, fr_hz, r_base, gain, fscale, dscale, 0.0, 0.0, blk)
        e = e / (np.max(np.abs(dry)) + 1e-9)
    y = bank(e, starts, fr_hz, r_base, gain, fscale, dscale, P["kc"], P["gap"], blk)
    P["modes"] = int(fr_hz.size)
    P["strikes"] = nstr
    return y


def eng_bow(ex, a, b, P, rng):
    return eng_modal(ex, a, b, P, rng, bowed=True)


# ---------------------------------------------------------------------- FM


def eng_fm(ex: Excerpt, a: int, b: int, P: dict, rng) -> np.ndarray:
    n = b - a
    L = ex.at(ex.L, a, b)
    h = ex.at(ex.hb, a, b)
    r1, r2 = P["ratios"]
    V = int(P["voices"])
    if P["mode"] == "hit":
        strikes = pick_strikes(ex, a, b, P["hits"]) - a
        loud = ex.fr["loudness_db"]
        ref = np.percentile(loud, 97)
        env = np.zeros(n)
        f = np.full(n, fold(float(np.median(ex.anchor[a // HOP : b // HOP + 1])), 110, 220))
        semis = np.array(VOICINGS[P["voicing"]], float)
        base = fold(float(np.median(ex.anchor[a // HOP : b // HOP + 1])), 110, 220)
        tau = P["tau"]
        t_ = np.arange(int(tau * 8 * SR)) / SR
        shape = (1 - np.exp(-t_ / 0.001)) * np.exp(-t_ / tau)
        for s in strikes:
            pk = np.max(loud[(a + s) // HOP : (a + s) // HOP + 6])
            amp = float(np.clip(10 ** ((pk - ref) / 20 * 0.7), 0.05, 1.0))
            m_ = min(shape.size, n - s)
            env[s : s + m_] += amp * shape[:m_]
            f[s:] = base * 2 ** (rng.choice(semis) / 12 + rng.choice([0, 0, 1]))
        env = np.minimum(env, 1.5)
        amp_t = env + 0.10 * (0.2 + L)  # a faint sustained tone under the hits so the gaps are not empty
        idx_t = P["index"] * (0.25 + 0.75 * np.minimum(env, 1.0)) * (0.5 + 0.5 * h)
        f_t = f
    else:
        # his f0 where he is voiced; where he is not, the pitch wanders over the scale degrees of the voicing (new target every
        # 2-4 s, glided), so a breath or noise stretch is not a fixed drone under the take
        semis = np.array(VOICINGS[P["voicing"]], float)
        nblk = (n + 255) // 256
        tgt = np.zeros(nblk)
        pos = 0
        while pos < nblk:
            ln = int(rng.uniform(2.0, 4.0) * SR / 256)
            tgt[pos : pos + ln] = rng.choice(semis) % 12 - 5
            pos += ln
        ag = np.exp(-256 / SR / 0.7)
        wander = signal.lfilter([1 - ag], [1, -ag], tgt, zi=[tgt[0] * ag])[0]
        wander = np.interp(np.arange(n) / 256, np.arange(nblk), wander)
        wv = np.clip(ex.at(ex.vp, a, b) * 1.5, 0, 1)
        f_t = 2 ** (ex.at(ex.lf, a, b) + (1 - wv) * wander / 12)
        amp_t = L**1.2
        idx_t = P["index"] * (0.35 + 0.65 * h) * (0.3 + 0.7 * L)
    # keep the highest sideband under TOP_HZ so the FM does not alias into a sheen
    cap = np.clip(TOP_HZ / (max(r1, r2) * f_t * 1.0) - 1.0, 0.0, None)
    idx_t = np.minimum(idx_t, cap)
    y = np.zeros(n)
    wob = signal.lfilter([1 - np.exp(-2 * np.pi * 0.6 / SR)], [1, -np.exp(-2 * np.pi * 0.6 / SR)], rng.standard_normal(n))
    for v in range(V):
        det = rng.uniform(-1, 1) * P["detune"] if V > 1 else 0.0
        wb = signal.lfilter([1 - np.exp(-2 * np.pi * 0.6 / SR)], [1, -np.exp(-2 * np.pi * 0.6 / SR)], rng.standard_normal(n))
        wb = wb / (wb.std() + 1e-12)
        fv = f_t * 2 ** ((det + wb * P["detune"] * 0.25) / 1200)
        ph = np.cumsum(2 * np.pi * fv / SR)
        y += np.sin(ph + idx_t * np.sin(r1 * ph) + 0.5 * idx_t * np.sin(r2 * ph + rng.uniform(0, 6.28))) / np.sqrt(V)
    del wob
    return y * amp_t


# ---------------------------------------------------------- partial remap


@njit(parallel=True, fastmath=True)
def additive(fq, am, ph0, hop):
    F, K = fq.shape
    out = np.zeros((F - 1) * hop)
    for i in prange(F - 1):
        for k in range(K):
            a0, a1 = am[i, k], am[i + 1, k]
            if a0 < 1e-7 and a1 < 1e-7:
                continue
            f0, f1 = fq[i, k], fq[i + 1, k]
            for j in range(hop):
                ph = ph0[i, k] + 2 * np.pi / 48000.0 * (f0 * j + 0.5 * (f1 - f0) / hop * j * j)
                out[i * hop + j] += (a0 + (a1 - a0) * j / hop) * np.sin(ph)
    return out


def bed_of(ex: Excerpt) -> np.ndarray:
    """Phase-randomised STFT of the whole excerpt: magnitudes (its spectral movement) kept, waveform gone."""
    if ex.base is not None:
        return bed_of(ex.base)
    if ex.bed is None:
        rng = np.random.default_rng(7)
        _, _, Z = signal.stft(ex.x, SR, nperseg=2048, noverlap=1536)
        Z = np.abs(Z) * np.exp(1j * rng.uniform(0, 2 * np.pi, Z.shape))
        _, y = signal.istft(Z, SR, nperseg=2048, noverlap=1536)
        y = y[: ex.n]
        ex.bed = np.pad(y, (0, ex.n - y.size))
    return ex.bed


def eng_partial(ex: Excerpt, a: int, b: int, P: dict, rng) -> np.ndarray:
    fa = a // HOP
    fb = min(ex.nf, b // HOP + 2)
    F = fb - fa
    K = P["K"]
    f0 = ex.f0f[fa:fb] * 2 ** (np.clip((np.log2(ex.f0f[fa:fb]) - ndimage.uniform_filter1d(np.log2(ex.f0f), 400)[fa:fb]) * 1200, -30, 30)
                               * P["microtune"] / 1200)
    win = np.hanning(4096)
    pad = 2048
    xp = np.pad(ex.x, (pad, pad + 4096))
    mags = np.empty((F, 2049), np.float32)
    for s in range(0, F, 800):
        e_ = min(F, s + 800)
        ix = ((np.arange(fa + s, fa + e_)[:, None] * HOP) + np.arange(4096)[None, :])
        mags[s:e_] = np.abs(np.fft.rfft(xp[ix] * win, axis=1))
    mags *= 2.0 / win.sum()
    k = np.arange(1, K + 1)
    binpos = np.rint(f0[:, None] * k[None, :] / (SR / 4096)).astype(int)[..., None] + np.arange(-2, 3)
    binpos = np.clip(binpos, 0, 2048)
    amp = np.max(mags[np.arange(F)[:, None, None], binpos], axis=-1)
    amp = ndimage.uniform_filter1d(amp, 3, axis=0)
    amp *= (k[None, :] ** (P["tilt"] / 6.02))
    gate = np.clip(ex.vp[fa:fb] * 1.5, P["gate_floor"], 1.0) * (ex.L[fa:fb] > 0.02)
    amp *= ndimage.uniform_filter1d(gate, 5)[:, None]
    # stretched or compressed ladder, with independent drift per partial
    fmap = f0[:, None] * k[None, :] ** P["s"]
    noise = rng.standard_normal((F, K))
    lp = np.exp(-2 * np.pi * 2.5 / 200)
    drift = signal.lfilter([1 - lp], [1, -lp], noise, axis=0)
    drift /= drift.std() + 1e-9
    fmap = fmap * 2 ** (drift * P["drift"] * (0.4 + 0.6 * np.sqrt(k / K))[None, :] / 1200)
    amp = amp / (1 + (fmap / 9000.0) ** 4)
    amp[fmap > 0.45 * SR] = 0
    amp[fmap > TOP_HZ + 1500] = 0
    P["active_partials"] = float(np.mean(np.sum(amp > 1e-3 * amp.max(), axis=1)))
    ph = np.zeros((F, K))
    ph[0] = rng.uniform(0, 2 * np.pi, K)
    ph[1:] = ph[0] + np.cumsum(2 * np.pi * HOP * 0.5 * (fmap[:-1] + fmap[1:]) / SR, axis=0)
    y = additive(np.ascontiguousarray(fmap), np.ascontiguousarray(amp), np.ascontiguousarray(ph), HOP)
    y = y[a - fa * HOP : b - fa * HOP]
    if y.size < b - a:
        y = np.pad(y, (0, b - a - y.size))
    # breathiness: a share of the section's own noise bed
    bs = ex.at(ex.breath, a, b)
    y = y * (1 - 0.5 * bs) + P["noise_mix"] * bs * bed_of(ex)[a:b]
    return y


# -------------------------------------------------------- resonator cloud


@njit(fastmath=True)
def svf_bank(x, F, Q, G, blk):
    nb, R = F.shape
    n = x.size
    ic1 = np.zeros(R)
    ic2 = np.zeros(R)
    a1 = np.zeros(R)
    a2 = np.zeros(R)
    a3 = np.zeros(R)
    kk = np.zeros(R)
    gg = np.zeros(R)
    out = np.zeros(n)
    for b in range(nb):
        for r in range(R):
            fr = F[b, r]
            on = min(1.0, max(0.0, (11500.0 - fr) / 1500.0))
            g = np.tan(np.pi * min(fr, 11500.0) / 48000.0)
            kk[r] = 1.0 / Q[b, r]
            a1[r] = 1.0 / (1.0 + g * (g + kk[r]))
            a2[r] = g * a1[r]
            a3[r] = g * a2[r]
            gg[r] = on * G[b, r] * kk[r]
        for i in range(b * blk, min(n, (b + 1) * blk)):
            s = 0.0
            v0 = x[i]
            for r in range(R):
                v3 = v0 - ic2[r]
                v1 = a1[r] * ic1[r] + a2[r] * v3
                v2 = ic2[r] + a2[r] * ic1[r] + a3[r] * v3
                ic1[r] = 2 * v1 - ic1[r]
                ic2[r] = 2 * v2 - ic2[r]
                s += gg[r] * v1
            out[i] = s
    return out


def eng_cloud(ex: Excerpt, a: int, b: int, P: dict, rng) -> np.ndarray:
    """Chord tones re-voiced every 2-4 s, each resonator gliding to its next tone; the whole cloud rides his f0 contour;
    Q follows his loudness, the gain of the upper tones his brightness."""
    blk = 64
    n = b - a
    nb = (n + blk - 1) // blk
    bed = bed_of(ex)[a:b].copy()
    bed *= ex.at(ex.L, a, b) ** 0.6 * 0.95 + 0.05
    # root: his pitch contour (gated blend with the anchor), heavily glided, in the 60-120 Hz octave
    lr = ex.at_blk(ex.lf, a, b, blk)
    al = np.exp(-blk / SR / 0.4)
    lr = signal.lfilter([1 - al], [1, -al], lr, zi=[lr[0] * al])[0]
    root = 2 ** (lr - np.round(np.median(lr) - np.log2(90)))
    R = int(P["R"])
    semis = np.array(VOICINGS[P["voicing"]], float)
    # segments of 2-4 s
    edges = [0]
    while edges[-1] < nb:
        edges.append(edges[-1] + int(rng.uniform(2.0, 4.0) * SR / blk))
    T = np.zeros((nb, R))
    prev_semis = None
    voicings = list(P["voicings"])
    for s0, s1 in zip(edges[:-1], edges[1:]):
        vname = str(rng.choice([v for v in voicings if v != prev_semis] or voicings))
        prev_semis = vname
        sm = np.array(VOICINGS[vname], float) + float(rng.choice([0, 0, 2, 5, 7, -2]))
        cand = np.sort(np.array([s / 12 + o for s in sm for o in range(0, 7) if 90 * 2 ** (s / 12 + o) < 9500]))
        pos = np.clip(np.linspace(0, cand.size - 1, R) + rng.uniform(-0.8, 0.8, R), 0, cand.size - 1)
        T[s0:s1] = cand[np.rint(pos).astype(int)][None, :]
    ag = np.exp(-blk / SR / P["glide"])
    Ts = signal.lfilter([1 - ag], [1, -ag], T, axis=0, zi=(T[:1] * ag))[0]
    F = root[:, None] * 2 ** Ts
    Lb = ex.at_blk(ex.L, a, b, blk)
    hb = ex.at_blk(ex.hb, a, b, blk)
    rat = 2 ** Ts
    jit = rng.uniform(0.8, 1.25, R)[None, :]
    Q = np.clip(P["q"] * (0.45 + 1.1 * Lb)[:, None] * rat**0.15 * jit, 8, 260)
    G = rat**-0.35 * rng.uniform(0.7, 1.0, R)[None, :] * (1 + (rat > 4) * (-0.6 + 1.6 * hb)[:, None])
    P["resonators"] = R
    P["revoices"] = len(edges) - 1
    return svf_bank(bed, np.ascontiguousarray(F), np.ascontiguousarray(Q), np.ascontiguousarray(np.clip(G, 0, None)), blk)


# ------------------------------------------------------------ grain swarm


@njit(fastmath=True)
def place(n, rate, fc, level, groups, ngroups, seed, dmin, dmax, gamma_amp):
    np.random.seed(seed)
    trains = np.zeros((ngroups, n))
    t = 0.0
    cnt = 0
    while True:
        i = int(t)
        if i >= n - 400:
            break
        lam = max(rate[i], 1.0)
        t += -np.log(1 - np.random.random()) / lam * 48000.0
        i = int(t)
        if i >= n - 400:
            break
        d = int((dmin + (dmax - dmin) * np.random.random()) * 48.0)
        f = fc[i] * (0.8 + 0.45 * np.random.random())
        g = np.random.randint(0, ngroups)
        a = (0.15 + 0.85 * level[i]) ** gamma_amp * (0.5 + 0.5 * np.random.random())
        ph = 2 * np.pi * np.random.random()
        for j in range(d):
            w = 0.5 - 0.5 * np.cos(2 * np.pi * j / d)
            trains[g, i + j] += a * w * np.sin(ph + 2 * np.pi * f * j / 48000.0)
        cnt += 1
    return trains, cnt


def eng_grain(ex: Excerpt, a: int, b: int, P: dict, rng) -> np.ndarray:
    n = b - a
    L = ex.at(ex.L, a, b)
    rate = 25 + 600 * L ** P["gamma"]
    fc = np.clip(ex.at(ex.fr["centroid_hz"].astype(float), a, b) * P["fc_mul"], 500, 9000)
    ng = 7
    seed = int(rng.integers(1, 2**31 - 1))
    trains, cnt = place(n, rate, fc, L, ng, ng, seed, 3.0, 8.0, 0.7)
    anchor = float(np.median(ex.anchor[a // HOP : b // HOP + 1]))
    ratios = BODIES[P["body"]]
    y = 0.35 * trains.sum(0)
    for g in range(ng):
        for m, r in enumerate(ratios):
            f = fold(anchor * r * rng.choice([1, 2, 3, 4]), 120, 4200)
            t60 = rng.uniform(0.02, 0.08) * P["ring"]
            rr = np.exp(-6.908 / (t60 * SR))
            w = 2 * np.pi * f / SR
            amp = [0.6, 0.3, 0.15][m]
            y += amp * signal.lfilter([2 * (1 - rr) * np.sin(w)], [1, -2 * rr * np.cos(w), rr * rr], trains[g])  # unit peak gain: a ring, not an amplifier
    P["grains"] = int(cnt)
    return y


ENGINES = dict(modal=eng_modal, bow=eng_bow, fm=eng_fm, partial=eng_partial, cloud=eng_cloud, grain=eng_grain)


# ---------------------------------------------------------------- the router


def prep(engine: str, S: dict, rng, ov: dict, label: str, o: dict) -> dict:
    u = lambda lo_hi: float(rng.uniform(*lo_hi))
    if engine in ("modal", "bow"):
        P = dict(fam=str(rng.choice(S["fam"])), B=float(np.exp(rng.uniform(*np.log(S["B"])))), alpha=float(rng.uniform(0.6, 1.0)),
                 t60=u(S["t60"]), d=float(rng.uniform(0.3, 1.0)), xpos=float(rng.uniform(0.1, 0.5)),
                 kc=u(S["kc"]) if S["kc"][1] else 0.0, gap=float(rng.uniform(0.15, 0.4)), microtune=float(rng.uniform(0.5, 1.0)),
                 ceil=S["ceil"], exc_lp=S["exc_lp"], tmod=u(S["tmod"]), gam=float(rng.uniform(1.0, 1.6)), label=label,
                 fric=0.4 if label == "dense" else 0.9)
        if engine == "bow":  # a bow needs a bright-ish string and no contact spring
            P["B"] = float(np.exp(rng.uniform(np.log(0.003), np.log(0.03))))
    elif engine == "partial":
        lo, hi = S["stretch"][int(rng.integers(len(S["stretch"])))]
        s = u((lo, hi))
        assert abs(s - 1) >= 0.08
        P = dict(K=int(rng.integers(60, 151)), s=s, tilt=u(S["tilt"]), drift=u(S["drift"]), microtune=1.0, gate_floor=0.35, noise_mix=0.3)
    elif engine == "cloud":
        P = dict(voicings=S["voicing"], voicing=str(rng.choice(S["voicing"])), glide=u(S["glide"]), q=float(rng.uniform(40, 140)),
                 R=int(rng.integers(18, 25)))
    elif engine == "fm":
        P = dict(ratios=S["fm"][int(rng.integers(len(S["fm"])))], index=u(S["fm_index"]), tau=u(S["fm_tau"]), detune=float(S["fm_detune"]),
                 voices=S["fm_voices"], voicing=str(rng.choice(S["voicing"])), mode="sustain")
    else:
        P = dict(gamma=u(S["gamma"]), body=S["body"], fc_mul=float(rng.uniform(0.9, 1.6)))
    P.update(ov)
    P["hits"], P["ring"] = o["hits"], o["ring"]
    ring, k = o["ring"], o["strange"]
    if engine in ("modal", "bow"):
        if ring != 1:
            P["t60"] *= ring
        if k != 1:
            P["B"] *= k * k
            P["alpha"] = float(np.clip(1 - (1 - P["alpha"]) * k, 0.3, 1.6))
        if o["hits"] != 1:
            P["fric"] = P["fric"] / max(o["hits"], 0.25)
    elif engine == "partial":
        if k != 1:
            P["s"] = 1 + (P["s"] - 1) * k
    elif engine == "cloud":
        if ring != 1:
            P["q"] *= ring
    elif engine == "fm":
        if k != 1:
            P["index"] *= k
        if ring != 1:
            P["tau"] *= ring
    return P


def swap(eng: str, ov: dict, bias: float, S: dict) -> tuple:
    """Nudge an engine toward struck (bias < 0) or sustained (bias > 0)."""
    if bias > 0:
        if eng == "modal":
            return "bow", {k: v for k, v in ov.items() if k == "fam"}
        if eng == "grain":
            return "cloud", {}
        if eng == "fm" and ov.get("mode") == "hit":
            return eng, {**ov, "mode": "sustain"}
    else:
        if eng == "bow":
            return "modal", {k: v for k, v in ov.items() if k == "fam"}
        if eng == "partial":
            return "modal", {"fam": "plate"}
        if eng == "cloud":
            return "grain", {}
        if eng == "fm" and ov.get("mode") != "hit":
            return eng, {**ov, "mode": "hit"}
    return eng, ov


def route(labels: list, S: dict, seed: int, ex_i: int, s_i: int, o: dict) -> list:
    """A fixed rotation per label from the setting's plan (never a dice roll); the seed tree only sets preparation points."""
    ss = np.random.SeedSequence([seed, ex_i, s_i])  # a seed tree: one child per section, plus one per boundary
    kids = ss.spawn(len(labels) + 2)
    plan, prev = [], None
    bias = o["bias"]
    urng = np.random.default_rng(kids[len(labels)]) if bias != 0 else None
    us = urng.uniform(size=len(labels)) if urng is not None else None
    for i, lab in enumerate(labels):
        rng = np.random.default_rng(kids[i])
        lst = S["plan"][lab["label"]]
        k = i % len(lst)
        if lst[k] == prev:  # never the same world twice running
            k = (k + 1) % len(lst)
        eng, ov = lst[k]
        if us is not None and us[i] < abs(bias):
            eng, ov = swap(eng, ov, bias, S)
        plan.append(dict(engine=eng, P=prep(eng, S, rng, ov, lab["label"], o), rng=rng))
        prev = lst[k]
    return plan


def tilt_match(ex: Excerpt, y: np.ndarray, a: int, bright: float) -> np.ndarray:
    """Per STFT frame, the spectral tilt (gain ~ f**t about 1 kHz, t in [-3, 1]) that puts the section's centroid on
    the take's own centroid times `bright`. Smoothed over time."""
    f, _, Z = signal.stft(y, SR, nperseg=1024, noverlap=768)
    P = np.abs(Z) ** 2
    fk = np.maximum(f, 50.0)
    nfr = Z.shape[1]
    tgt = np.interp((a + np.arange(nfr) * 256) / 256.0, np.arange(len(ex.cent_t)), ex.cent_t) * bright
    tgt = np.clip(tgt, 150, 9000)
    lg = np.log10(fk / 1000.0)[:, None]
    lo, hi = np.full(nfr, -3.0), np.full(nfr, 1.0)
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        gp = 10 ** (2 * mid[None, :] * lg)
        c = (fk[:, None] * P * gp).sum(0) / ((P * gp).sum(0) + 1e-30)
        up = c < tgt
        lo = np.where(up, mid, lo)
        hi = np.where(up, hi, mid)
    tt = ndimage.uniform_filter1d(0.5 * (lo + hi), 25, mode="nearest")
    Z = Z * 10 ** (tt[None, :] * lg)
    _, out = signal.istft(Z, SR, nperseg=1024, noverlap=768)
    out = out[: y.size]
    return np.pad(out, (0, y.size - out.size))


def follow(ex: Excerpt, y: np.ndarray, a: int, b: int, beta: float, amount: float = 1.0) -> np.ndarray:
    """Give the section his RMS envelope: his dB curve (30 dB range) minus `beta` of the engine's own, applied as a
    smoothed gain."""
    own = env_db_of(y)
    own = np.maximum(own, own.max() - 60)
    tgt = np.maximum(ex.env_db[a:b], ex.env_top - 32)
    g = (tgt - tgt.mean()) - beta * (own - own.mean())
    if amount != 1.0:
        g = g * amount
    g = np.clip(g, -30, 30)
    lp = np.exp(-1 / (0.008 * SR))
    g = signal.lfilter([1 - lp], [1, -lp], g, zi=[g[0] * lp])[0]
    return y * 10 ** (g / 20)


def render_piece(ex: Excerpt, S: dict, seed: int, ex_i: int, s_i: int, name: str, log, o: dict) -> tuple[np.ndarray, list]:
    plan = route(ex.labels, S, seed, ex_i, s_i, o)
    brng = np.random.default_rng(np.random.SeedSequence([seed, ex_i, s_i, 99]))
    n = ex.n
    out = np.zeros(n)
    nsec = len(plan)
    xf = [int(brng.uniform(0.1, 0.4) * SR) for _ in range(nsec - 1)]
    meanloud = np.mean([l["loud"] for l in ex.labels])
    c = o["contrast"]
    if c > 1:  # more contrast: each section also gets its own brightness and level, alternating in sign
        crng = np.random.default_rng(np.random.SeedSequence([seed, ex_i, s_i, 98]))
        sgn = np.where(np.arange(nsec) % 2 == 0, 1.0, -1.0)
        bmul = 2 ** (sgn * crng.uniform(0.5, 1.0, nsec) * (c - 1) * 0.9)
        lvl = sgn * crng.uniform(-1.0, 1.0, nsec) * (c - 1) * 6.0
    info = []
    for i, (p, lab) in enumerate(zip(plan, ex.labels)):
        s, e = ex.bounds[i], ex.bounds[i + 1]
        lx = xf[i - 1] // 2 if i > 0 else 0
        rx = xf[i] // 2 if i < nsec - 1 else 0
        a, b = max(0, s - lx - 2400), min(n, e + rx + 2400)
        t_ = time.time()
        y = np.nan_to_num(ENGINES[p["engine"]](ex, a, b, p["P"], p["rng"]))
        y = tilt_match(ex, y, a, S["bright"] * (float(bmul[i]) if c > 1 else 1.0))
        y = follow(ex, y, a, b, BETA[p["engine"]], o["follow"])
        dt = time.time() - t_
        # level: the take's own balance between sections (up to 12 dB), his envelope already inside the section
        core = y[s - a : e - a]
        rms = np.sqrt(np.mean(core**2) + 1e-14)
        rel = float(np.clip(lab["loud"] - meanloud, -12, 12))
        if c != 1:
            rel = float(np.clip(rel * c, -12 * max(c, 1), 12 * max(c, 1)))
        if c > 1:
            rel += float(lvl[i])
        y *= 10 ** ((-20 + rel) / 20) / rms
        win = np.ones(b - a)
        if i > 0:  # equal-power fade-in centred on the boundary
            t = np.clip((np.arange(a, b) - (s - xf[i - 1] / 2)) / xf[i - 1], 0, 1)
            win *= np.sin(0.5 * np.pi * t)
        if i < nsec - 1:
            t = np.clip((np.arange(a, b) - (e - xf[i] / 2)) / xf[i], 0, 1)
            win *= np.cos(0.5 * np.pi * t)
        out[a:b] += y * win
        ps = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in p["P"].items() if k not in ("voicings", "label", "hits", "ring")}
        info.append(dict(t0=s / SR, t1=e / SR, label=lab["label"], engine=p["engine"], P=ps, secs=dt))
        log(f"    {s / SR:6.1f}-{e / SR:6.1f}s {lab['label']:8s} -> {p['engine']:7s} {dt:5.1f}s {ps}")
    out = signal.sosfilt(signal.butter(2, 30, "high", fs=SR, output="sos"), out)
    out = signal.sosfilt(signal.butter(2, 15500, "low", fs=SR, output="sos"), out)
    return out, info


def limit(y: np.ndarray, thr: float, look: int = 240) -> np.ndarray:
    """Look-ahead peak limiter: gain is the running minimum of thr/|y| over `look` samples, smoothed by the same window."""
    need = np.minimum(1.0, thr / (np.abs(y) + 1e-12))
    g = ndimage.minimum_filter1d(need, 2 * look + 1)
    g = ndimage.uniform_filter1d(g, 2 * look + 1)
    return y * np.minimum(g, need)


def finish(y: np.ndarray) -> np.ndarray:
    """To -16 LUFS without ever reaching audio_render.for_listening's soft clip: limit first, so peaks do not make HF clicks."""
    for _ in range(5):
        y = limit(y * 10 ** ((audio_render.TARGET_LUFS - audio_render.lufs(y, SR)) / 20), 0.62)
    return y


# ------------------------------------------------------------------ the world's knobs and one render call

SPEC = world_api.WorldSpec(
    id="router",
    name="Section worlds",
    about="Cuts your take where it changes and gives each stretch its own sound world: struck metal, bowed glass, bell tones, stretched voices, chord clouds or grain swarms.",
    knobs=(
        world_api.Knob("base", "Palette", "Which family of sounds the sections draw from; it sets everything the other knobs leave alone.",
                       default="glass-choir", kind="choice", choices=tuple(SETTINGS_ORDER)),
        world_api.Knob("section_len", "Section length", "How long one sound world lasts: short means it changes every second or two, long means a few big movements.",
                       lo=0.4, hi=2.5, default=1.0, unit="x"),
        world_api.Knob("contrast", "Contrast between sections", "How different neighbouring sections are in loudness and brightness: none is one even wash, high is loud against quiet and dull against bright.",
                       lo=0.0, hi=2.0, default=1.0, unit="x"),
        world_api.Knob("bias", "Struck or sustained", "Pushes the sounds toward struck, short, hit-like voices (left) or held, bowed, drifting ones (right).",
                       lo=-1.0, hi=1.0, default=0.0),
        world_api.Knob("bright", "Brightness", "How bright the result is compared with your take: dark and woolly on the left, glittering and airy on the right.",
                       lo=0.35, hi=1.8, default=0.65, unit="x"),
        world_api.Knob("hits", "Your hits strike it", "How many of your own mouth hits strike the metal and bells: none leaves them ringing on their own, a lot makes every click and pop land.",
                       lo=0.0, hi=2.0, default=1.0, unit="x"),
        world_api.Knob("follow", "Follows your dynamics", "How closely the sound swells and dips with your loudness: none lets each sound keep its own shape, high exaggerates your every breath.",
                       lo=0.0, hi=1.5, default=1.0, unit="x"),
        world_api.Knob("ring", "Ring length", "How long the metal, glass and resonators keep ringing after they are excited: short is dry and tight, long is washy.",
                       lo=0.25, hi=3.0, default=1.0, unit="x"),
        world_api.Knob("strange", "Strangeness", "How far the tones stray from a normal harmonic sound: none is pure and in tune, high is stretched, clangorous and detuned.",
                       lo=0.0, hi=2.0, default=1.0, unit="x"),
    ),
    starts={n: dict(base=n, section_len=1.0, contrast=1.0, bias=0.0, bright=SETTINGS[n]["bright"], hits=1.0, follow=1.0, ring=1.0, strange=1.0)
            for n in SETTINGS_ORDER},
).tapered(section_len="log", bright="log", ring="log").nearby(
    section_len=0.25, contrast=1.3, bias=2.0, hits=0.39, ring=2.1, strange=0.52)  # Nearby scales from scan.py (docs/DECISIONS.md, "A knob must earn its place"); unlisted knobs move at 1

LAST: dict = {}  # the last render's sections (for the command line's notes)
_EX: dict = {}  # prepared excerpts by content key, newest last


def prepared(wav: Path) -> Excerpt:
    """The whole prepared take as one excerpt, analysed once per file content (world_api's cached `takedown analyze`)."""
    key = world_api.file_key(wav)
    if key in _EX:
        return _EX[key]
    fr, _ = world_api.analysis(wav)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        on = np.atleast_1d(np.genfromtxt(world_api.analysis_dir(wav) / "take.onsets.csv", delimiter=",", names=True))
    if not on.dtype.names:  # a header-only file
        on = np.zeros(0, dtype=[("time_s", float), ("strength", float), ("picked", float)])
    sr, x = audio_render.read_mono(wav)
    if sr != SR:
        raise ValueError(f"{wav}: the router wants {SR} Hz, got {sr}")
    loud = fr["loudness_db"]
    floor = float(np.percentile(loud, 10))
    m = (fr["voiced_p"] >= 0.6) & (loud > floor + 12)
    kf = fold(float(np.median(fr["f0_hz"][m])) if m.sum() > 50 else 110.0, 70, 140)
    t = Take(wav.stem, x, fr, on, kf, floor)
    ex = make_excerpt(t, wav.stem, 0.0, (len(x) + 0.5) / SR, "")
    while len(_EX) >= 4:
        _EX.pop(next(iter(_EX)))
    _EX[key] = ex
    return ex


def segmented(ex0: Excerpt, scale: float) -> Excerpt:
    """`ex0` cut into labelled sections; `scale` stretches the section length (1.0 is the command line's)."""
    key = round(float(scale), 4)
    if key not in ex0.segs:
        ex = dataclasses.replace(ex0, base=ex0, segs={}, bounds=[], labels=[], seg_note="")
        long_ = ex.n / SR > 60
        sc = float(scale)
        segment(ex, min_len=max(1.0, (4.0 if long_ else 3.0) * sc), max_secs=max(2, int(round((14 if long_ else 7) / sc))),
                cap_s=(CAP_LONG_S if long_ else CAP_S) * sc, per_s=12.0 * sc, scale=sc)
        while len(ex0.segs) >= 8:
            ex0.segs.pop(next(iter(ex0.segs)))
        ex0.segs[key] = ex
    return ex0.segs[key]


def render(wav: Path, knobs: Mapping[str, float | str], seed: int | tuple = 0, *, _ex: Excerpt | None = None, _log=None) -> tuple[np.ndarray, int]:
    """Re-voice a prepared take section by section. Returns (audio, sample rate), unlevelled.

    `seed` is an int (the app's dice) or (seed, excerpt index, setting index), which is what the command line passes.
    `_ex` is the command line's excerpt of a whole golden take, used in place of analysing `wav`; `_log` prints per-section lines.
    """
    k = SPEC.check(knobs)
    base = str(k["base"])
    sd = tuple(int(v) for v in seed) if isinstance(seed, (tuple, list)) else (int(seed), 0, SETTINGS_ORDER.index(base))
    ex = segmented(_ex if _ex is not None else prepared(Path(wav)), float(k["section_len"]))
    S = dict(SETTINGS[base])
    ratio = float(k["bright"]) / S["bright"]
    if ratio != 1.0:  # a brighter ask also opens the materials' top end and the hits' low-pass
        S["ceil"] = min(S["ceil"] * ratio**0.5, 1.4)
        S["exc_lp"] = min(S["exc_lp"] * ratio**0.5, 16000.0)
    S["bright"] = float(k["bright"])
    o = dict(contrast=float(k["contrast"]), bias=float(k["bias"]), hits=float(k["hits"]), follow=float(k["follow"]),
             ring=float(k["ring"]), strange=float(k["strange"]))
    y, info = render_piece(ex, S, sd[0], sd[1], sd[2], ex.name, _log or (lambda s: None), o)
    LAST.update(info=info, ex=ex)
    return y, SR


# -------------------------------------------------------------- measurements


def hf_share(y: np.ndarray, lo: float = 8000.0) -> float:
    f, p = signal.welch(y, SR, nperseg=4096)
    return float(p[f >= lo].sum() / p.sum())


def win_db(y: np.ndarray, w: int = 4800) -> np.ndarray:
    n = len(y) // w
    return 10 * np.log10(np.mean(y[: n * w].reshape(n, w) ** 2, 1) + 1e-12)


def win_cent(y: np.ndarray, w: int = 4800) -> np.ndarray:
    n = len(y) // w
    fr = y[: n * w].reshape(n, w) * np.hanning(w)
    P = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    f = np.fft.rfftfreq(w, 1 / SR)
    return (P * f).sum(1) / (P.sum(1) + 1e-30)


def hf_clicks(y: np.ndarray) -> float:
    """Frames per minute where 12-16 kHz energy jumps more than 15 dB over its recent median (a click riding on the render)."""
    f, _, Z = signal.stft(y, SR, nperseg=1024, noverlap=768)
    band = 10 * np.log10(np.sum(np.abs(Z[(f >= 12000) & (f < 16000)]) ** 2, 0) + 1e-14)
    med = ndimage.median_filter(band, 11, mode="nearest")
    tot = 10 * np.log10(np.sum(np.abs(Z) ** 2, 0) + 1e-14)
    hit = (band - med > 15) & (tot > tot.max() - 50) & (band > tot - 40)
    return float(hit.sum() / (y.size / SR / 60))


def ev_windows(wav: Path) -> tuple[np.ndarray, np.ndarray]:
    """takedown analyze on a file: loudness (dB) and centroid (Hz) averaged over 100 ms (20 control frames)."""
    fr, _ = precheck.analyze(BIN, wav, WORK)
    k = len(fr) // 20
    loud = fr["loudness_db"][: k * 20].reshape(k, 20).mean(1)
    cent = np.exp(np.log(np.maximum(fr["centroid_hz"][: k * 20].astype(float), 50)).reshape(k, 20).mean(1))
    return loud, cent


def metrics(orig: np.ndarray, ren: np.ndarray, orig_wav: Path, ren_wav: Path) -> dict:
    n = min(orig.size, ren.size)
    o, r = orig[:n], ren[:n]
    do, dr = win_db(o), win_db(r)
    dead = float(np.mean((dr < np.median(dr) - 25) & (do > np.median(do) - 15)))
    lo_, co = ev_windows(orig_wav)
    lr_, cr = ev_windows(ren_wav)
    k = min(lo_.size, lr_.size)
    lo_, co, lr_, cr = lo_[:k], co[:k], lr_[:k], cr[:k]
    ok = (lo_ > lo_.max() - 40) & (lr_ > lr_.max() - 40) & np.isfinite(co) & np.isfinite(cr)
    return dict(dyn_r=float(np.corrcoef(do, dr)[0, 1]), ev_loud_r=float(np.corrcoef(lo_, lr_)[0, 1]),
                cent_r=float(np.corrcoef(np.log(co[ok]), np.log(cr[ok]))[0, 1]), cent_ratio=float(np.median(cr[ok] / co[ok])),
                cent_take=float(np.median(co[ok])), cent_ren=float(np.median(cr[ok])), dead=dead,
                hf12=hf_share(r, 12000.0), clicks=hf_clicks(r), clicks_take=hf_clicks(o))


def spectrogram_png(y: np.ndarray, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 3.6))
    ax.specgram(y, NFFT=2048, Fs=SR, noverlap=1536, cmap="magma", vmin=-130, vmax=-30)
    ax.set_ylim(0, 16000)
    ax.set_title(title)
    ax.set_xlabel("s")
    ax.set_ylabel("Hz")
    fig.tight_layout()
    fig.savefig(path, dpi=80)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="first excerpt, first setting only")
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    T0 = time.time()
    WORK.mkdir(parents=True, exist_ok=True)
    logf = open(WORK / "run.log", "w")

    def log(s: str) -> None:
        print(s, flush=True)
        logf.write(s + "\n")
        logf.flush()

    takes = {n: load_take(n) for n in ("takedown0", "takedown1")}
    log(f"analysed takes ({time.time() - T0:.1f}s); keys {{{', '.join(f'{k}: {v.key:.1f} Hz' for k, v in takes.items())}}}")
    jobs = [(e, ["iron-lattice", "glass-choir", "swarm-fog"]) for e in EXCERPTS]
    jobs.append((LONG, ["wide-mix"]))
    if args.quick:
        jobs = jobs[:1]
    results: list[dict] = []
    paths: dict[str, list[Path]] = {}
    seg_notes: dict[str, str] = {}
    for ex_i, ((name, take, a_s, b_s, kind), settings) in enumerate(jobs):
        ex0 = make_excerpt(takes[take], name, a_s, b_s, kind)
        ex = ex0
        is_long = name.startswith("long")
        t_ = time.time()
        ex = segmented(ex0, 1.0)
        seg_notes[name] = ex.seg_note
        log(f"\n{name} ({kind}, {ex.n / SR:.0f}s): {len(ex.labels)} sections, {ex.seg_note} ({time.time() - t_:.1f}s)")
        for i, l in enumerate(ex.labels):
            log(f"  section {i}: {ex.bounds[i] / SR:6.1f}-{ex.bounds[i + 1] / SR:6.1f}s {l['label']:8s} voiced {l['voiced']:.2f} hits/s {l['rate']:.1f} flat {l['flat']:.2f}")
        orig, _ = audio_render.for_listening(ex.x.copy(), SR)
        orig_wav = WORK / f"{name}.orig.wav"
        wavfile.write(orig_wav, SR, orig.astype(np.float32))
        for sname in (settings if not args.quick else settings[:1]):
            t_ = time.time()
            log(f"  render {sname}")
            y, _ = render(GOLDEN / f"{take}.wav", SPEC.start(sname), (args.seed, ex_i, SETTINGS_ORDER.index(sname)), _ex=ex0, _log=log)
            info = LAST["info"]
            dt = time.time() - t_
            wav, gain = audio_render.for_listening(finish(y), SR)
            peak = float(np.max(np.abs(wav)))
            p = OUT / f"{name}__{sname}.wav"
            wavfile.write(p, SR, wav.astype(np.float32))
            paths.setdefault(name, []).append(p)
            mt = metrics(orig, wav, orig_wav, p)
            res = dict(file=p.name, setting=sname, excerpt=name, secs=dt, peak=peak, nan=bool(np.isnan(wav).any()),
                       lufs=audio_render.lufs(wav, SR), hf8=hf_share(wav), sections=info, n=ex.n, **mt)
            results.append(res)
            log(f"  -> {p.name}: {dt:.1f}s, peak {peak:.3f}, LUFS {res['lufs']:.1f}, >8k {res['hf8'] * 100:.2f}%, >12k {mt['hf12'] * 100:.3f}%, "
                f"loudness r {mt['dyn_r']:.2f} (evidence {mt['ev_loud_r']:.2f}), centroid r {mt['cent_r']:.2f}, centroid {mt['cent_ren']:.0f} Hz vs take {mt['cent_take']:.0f} (x{mt['cent_ratio']:.2f}), dead {mt['dead'] * 100:.0f}%, "
                f"12-16k clicks/min {mt['clicks']:.1f} (take {mt['clicks_take']:.1f})")
            spectrogram_png(wav, SCRATCH / f"{name}__{sname}.png", f"{name} / {sname}")
        if not is_long:
            log(f"  take itself >8k share {hf_share(orig) * 100:.2f}%, >12k {hf_share(orig, 12000.0) * 100:.3f}%")
            res_take = hf_share(orig)
            for r in results:
                if r["excerpt"] == name:
                    r["hf8_take"] = res_take
    # distinctness
    log("\ndistinctness (diversity.py over all non-long renders; 1.0 = typical pair in the pool)")
    dist_lines = []
    pool = [p for n, ps in paths.items() if not n.startswith("long") for p in ps]
    if len(pool) > 2:
        t, m = diversity.distances(pool)
        d = diversity.combine(t, m)
        for i in range(len(pool)):
            for j in range(i + 1, len(pool)):
                if pool[i].name.split("__")[0] == pool[j].name.split("__")[0]:
                    line = (f"  {pool[i].name.split('__')[0]}: {pool[i].stem.split('__')[1]} vs {pool[j].stem.split('__')[1]}: "
                            f"timbre {t[i, j]:.2f} motion {m[i, j]:.2f} combined {d[i, j]:.2f}")
                    log(line)
                    dist_lines.append(line)
        cross = [d[i, j] for i in range(len(pool)) for j in range(i + 1, len(pool)) if pool[i].name.split("__")[0] != pool[j].name.split("__")[0]]
        same = [d[i, j] for i in range(len(pool)) for j in range(i + 1, len(pool)) if pool[i].name.split("__")[0] == pool[j].name.split("__")[0]]
        line = f"  pool of {len(pool)} renders: same-excerpt pairs mean {np.mean(same):.2f} (min {np.min(same):.2f}, max {np.max(same):.2f}), different-excerpt pairs mean {np.mean(cross):.2f}"
        log(line)
        dist_lines.append(line)
        # recognisability: does a setting sit closer to itself on other excerpts than to the other settings?
        by_set = lambda p: p.stem.split("__")[1]
        ss = [d[i, j] for i in range(len(pool)) for j in range(i + 1, len(pool))
              if by_set(pool[i]) == by_set(pool[j]) and pool[i].name.split("__")[0] != pool[j].name.split("__")[0]]
        sd = [d[i, j] for i in range(len(pool)) for j in range(i + 1, len(pool))
              if by_set(pool[i]) != by_set(pool[j]) and pool[i].name.split("__")[0] != pool[j].name.split("__")[0]]
        line = f"  across excerpts: same setting mean {np.mean(ss):.2f}, different setting mean {np.mean(sd):.2f}"
        log(line)
        dist_lines.append(line)
    log("long-term spectrum distance (dB rms over 32 mel bands, level-matched)")
    spec_lines = []
    for name, ps in paths.items():
        if len(ps) < 2:
            continue
        sp = []
        for p in ps:
            _, y = wavfile.read(p)
            m = np.mean(frames_of(y.astype(np.float64), 2048, 1024, 2048) ** 2, 0) @ mel_filters(32).T
            sp.append(10 * np.log10(m + 1e-12))
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                line = f"  {name}: {ps[i].stem.split('__')[1]} vs {ps[j].stem.split('__')[1]}: {np.sqrt(np.mean((sp[i] - sp[j]) ** 2)):.1f} dB"
                log(line)
                spec_lines.append(line)
    write_notes(results, dist_lines, spec_lines, seg_notes, time.time() - T0)
    log(f"\ntotal {time.time() - T0:.0f}s")


def write_notes(results: list, dist_lines: list, spec_lines: list, seg_notes: dict, total: float) -> None:
    L = ["# Worlds router", "",
         "Each file is one excerpt re-voiced section by section in its own timing (output length equals input length; no grid, no loop, no notes). Everything below about sound is measured, not heard.",
         "", "## Technique", "",
         "The excerpt is cut where it changes (a 4 s Foote checkerboard on log-mel plus loudness, CPP, centroid, voicing and hit density; pauses are penalised, cuts snap to the nearest change in voicing, at least one cut per 12 s, no section over 8 s), and each section is labelled pitched, hit-dense or noise.",
         "A setting fixes which worlds each label gets, in a fixed rotation (never a dice roll), so a setting keeps its character across excerpts; the seed only moves each world's preparation point (material, stiffness, damping slope, partial exponent, FM ratios and index, chord voicing and glide, grain law).",
         "Six engines: ModalStrike (his own transients, low-passed and given a 1 ms rise, strike soft, mid and hard banks of string, plate or bar modes up to 12 kHz, with a friction layer so material that is not a hit still sounds), Bow (the same banks excited by noise shaped by his level and tracking his f0, none of his waveform), FM (detuned inharmonic FM voices on his f0 or per-hit pitches, index from his brightness and level, none of his waveform), PartialRemap (partials re-placed at f0 times k to the s, with s at least 0.08 from 1), ResonatorCloud (chord tones re-voiced every 2 to 4 s, gliding against his f0, Q and gain following his loudness and brightness) and GrainSwarm (pulsar grains, density from his level, modal body).",
         "Each section is tilted so its spectral centroid follows the take's own times a per-setting brightness factor, given his RMS envelope (12 ms attack, 80 ms release, 30 dB range), level matched to the take's own section balance (within 12 dB), cross-faded 100 to 400 ms, then look-ahead limited before the -16 LUFS gain, so the listening soft clip never touches it.",
         "", "### Decision on the take's raw transient", "",
         "The hammer in ModalStrike is his own mouth transient, kept on purpose because it is what makes each strike unique, but softened: a 2-pole low-pass at the setting's exc_lp (11 kHz iron-lattice, 4.5 kHz glass-choir, 7 kHz swarm-fog), a 1 ms rise, and no limiter distortion on peaks. Bow and FM never contain his waveform. 12-16 kHz click counts are measured below against the take's own.",
         "", "## Settings", ""]
    for k, v in SETTINGS.items():
        L.append(f"- **{k}** (brightness x{v['bright']} of the take's centroid): {v['desc']}.")
    L += ["", "## Segmentation", ""] + [f"- {k}: {v}" for k, v in seg_notes.items()]
    L += ["", "## Files", "",
          "| file | render s | LUFS | peak | >8 kHz (take) | >12 kHz | loudness r (evidence) | centroid r | centroid Hz vs take | dead 100 ms windows | 12-16 kHz clicks per min (take) | sections |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        secs = "<br>".join(f"{s['t0']:.0f}-{s['t1']:.0f}s {s['label']} to {s['engine']}" + (
            f" ({s['P'].get('fam', s['P'].get('voicing', ''))}{', s=' + str(s['P']['s']) if 's' in s['P'] else ''}{', mode ' + s['P']['mode'] if s['P'].get('mode') else ''})")
                           for s in r["sections"])
        tk = f" ({r['hf8_take'] * 100:.2f}%)" if "hf8_take" in r else ""
        L.append(f"| {r['file']} | {r['secs']:.0f} | {r['lufs']:.1f} | {r['peak']:.3f} | {r['hf8'] * 100:.2f}%{tk} | {r['hf12'] * 100:.3f}% | "
                 f"{r['dyn_r']:.2f} ({r['ev_loud_r']:.2f}) | {r['cent_r']:.2f} | {r['cent_ren']:.0f} vs {r['cent_take']:.0f} (x{r['cent_ratio']:.2f}) | {r['dead'] * 100:.0f}% | {r['clicks']:.1f} ({r['clicks_take']:.1f}) | {secs} |")
    def score(r: dict) -> float:
        return r["ev_loud_r"] + max(r["cent_r"], 0) - 2 * r["dead"] - 0.5 * abs(np.log(r["cent_ratio"] / SETTINGS[r["setting"]]["bright"]))

    held = ("hum-t1-28-53__iron-lattice.wav",)
    cand = [r for r in results if not r["excerpt"].startswith("long") and r["file"] not in held]
    rank = sorted(cand, key=score, reverse=True)
    L += ["", "## Measured ranking (loudness follow, centroid follow, dead windows, centroid near its setting's target; not a taste ranking)", ""]
    L += [f"{i + 1}. {r['file']} score {score(r):.2f}" for i, r in enumerate(rank[:6])]
    L += ["", "Held back from the founder until re-checked by ear: hum-t1-28-53__iron-lattice.wav and long-t0-60-150__wide-mix.wav (the long one is a whole-take audition, not a candidate)."]
    L += ["", "## Distinctness (measured)", ""] + dist_lines + [""] + spec_lines
    L += ["", "## Caveats (measured, not heard)", "",
          "- diversity.py cannot say which renders are musical, and no check here measures whether the seams work as a piece or as a playlist of worlds.",
          "- The centroid tilt follows the take's centroid, which for a beatbox is mostly hat and snare noise; where the engine has no energy up there the tilt saturates and the render stays darker than the take.",
          "- PartialRemap amplitudes are read at harmonics of the tracked f0; where the tracker is wrong the ladder is wrong.",
          "- Bow follows the f0 contour with a block-rate glide; fast portamento can smear."]
    L += ["", "## Timing", "", f"Whole run {total:.0f} s on 4 threads; per-file render times are in the table.", ""]
    (OUT / "notes.md").write_text("\n".join(L))


if __name__ == "__main__":
    main()
