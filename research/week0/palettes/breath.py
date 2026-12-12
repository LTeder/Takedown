"""Breath: the take's own noise becomes a sung, pumping bed, and the drums are carved out of it.

The founder's breaths, the room, the fan and the noisy passages of the take are found by
spectral flatness and loudness, grouped into a few colours, and re-synthesised as a
continuous bed (frozen magnitudes, fresh random phases, circular overlap-add so it loops).
The bed is run through a bank of resonators that follow the hum's bass note and its
diatonic chord (the noise sings A-minor chords and glides when the hum moves). The groove
is the bed's own envelope: it ducks hard on every heavy kick (starting a hair early, so
the hit lands in a hole), swells back, pulses on every 16th with accents taken from the
founder's pattern, and opens its brightness and bandwidth on snares. Hits are carved out
of it: the kick is the bed's own bottom band read back at a collapsing rate, folded and octave-divided into a thump, the snare is the
bed's mids bursting plus the chord's upper partials pinged, the hat is a short slice of
the take's hiss run through a comb tuned to the chord (and sample-and-held, on purpose
aliased). Light kicks and snares are quiet ghosts that mostly just pull and open the bed. Roll 1 plays the performance as it was; later rolls play it in half-time or double-time with a different chord shape, colour path, pump and kick. Bars 5-8: the chord grows
(sevenths, ninths, detuned doubles, higher octaves) and the end of the loop breaks into
granular stutters of the bed.
"""

from __future__ import annotations

import copy
import sys
import zlib
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import uniform_filter1d

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402

TAU = 2 * np.pi
NFFT, HOP = 2048, 512
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
MINOR, MAJOR = (0, 2, 3, 5, 7, 8, 10), (0, 2, 4, 5, 7, 9, 11)


# ------------------------------------------------------------------ small helpers


def mhz(m):
    return 440.0 * 2.0 ** ((np.asarray(m, float) - 69.0) / 12.0)


def vel_gain(v: float) -> float:
    return 10 ** ((v - 1) * 20 / 20)


def fade_out(y: np.ndarray, n: int) -> np.ndarray:
    n = min(n, len(y))
    if n > 0:
        y[-n:] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
    return y


def dc_block(x: np.ndarray, sr: int, fc: float = 25.0) -> np.ndarray:
    a = np.exp(-TAU * fc / sr)
    return signal.lfilter([1, -1], [1, -a], x)


def parse_key(key: str) -> tuple[int, tuple]:
    name, mode = key.split()[0], key.split()[1].lower()
    tonic = NAMES.index(name) if name in NAMES else 9
    return tonic, (MAJOR if mode.startswith("maj") else MINOR)


# ------------------------------------------------------------------ the take's noise


_CORPUS: dict = {}


def corpus(take: np.ndarray, sr: int, k: int = 5) -> dict:
    """Colours of the take's noise: room tone, breath and noisy passages grouped by brightness.

    Returns log-magnitude spectra (k, bins) sorted dark to bright, plus the loudness of each."""
    key = (len(take), float(take[len(take) // 3]), sr)
    if key in _CORPUS:
        return _CORPUS[key]
    f, _, Z = signal.stft(take, sr, window="hann", nperseg=NFFT, noverlap=NFFT - HOP, boundary=None, padded=False)
    M = np.abs(Z) + 1e-9
    P = M**2
    band = (f >= 200) & (f <= 10000)
    flat = np.exp(np.mean(np.log(P[band]), 0)) / P[band].mean(0)
    edb = 10 * np.log10(P.sum(0) + 1e-12)
    live = edb > np.percentile(edb, 2) + 3  # not digital silence
    quiet = (edb <= np.percentile(edb[live], 20)) & live & (flat > np.median(flat))
    thr = max(0.1, np.percentile(flat[live], 70))
    noisy = (flat >= thr) & live & (edb > np.percentile(edb[live], 25))
    if noisy.sum() < 300:
        noisy = (flat >= np.percentile(flat[live], 80)) & live
    idx = np.flatnonzero(noisy)
    L = np.log(M[:, idx])
    L -= L.mean(0, keepdims=True)  # colour only; loudness is set later
    cen = (f[:, None] * M[:, idx]).sum(0) / M[:, idx].sum(0)
    order = np.argsort(cen)
    cents = np.array([cen[order[int((i + 0.5) * len(order) / k)]] for i in range(k)])
    for _ in range(12):  # 1-D k-means on the centroid, seeded by quantiles
        lab = np.argmin(np.abs(cen[:, None] - cents[None]), 1)
        for j in range(k):
            if (lab == j).any():
                cents[j] = cen[lab == j].mean()
    lab = np.argmin(np.abs(cen[:, None] - cents[None]), 1)
    spec, loud = [], []
    for j in np.argsort(cents):
        sel = lab == j
        if sel.sum() < 5:
            continue
        s = L[:, sel].mean(1)
        s = signal.convolve(np.pad(s, 6, mode="edge"), signal.windows.hann(13) / 6.0, mode="same")[6:-6]
        spec.append(s)
        loud.append(float(edb[idx][sel].mean()))
    qs = np.log(M[:, quiet]).mean(1) if quiet.sum() > 5 else np.log(M[:, live]).mean(1)
    qs = qs - qs.mean()
    qs = signal.convolve(np.pad(qs, 6, mode="edge"), signal.windows.hann(13) / 6.0, mode="same")[6:-6]
    out = {"f": f, "colors": np.array([qs] + spec), "n_noisy": int(noisy.sum()), "n_quiet": int(quiet.sum()),
           "cent": np.array([0.0] + sorted(cents.tolist())), "loud": np.array([float(edb[quiet].mean()) if quiet.any() else -60.0] + loud)}
    _CORPUS[key] = out
    return out


def synth_bed(logspec: np.ndarray, w: np.ndarray, n: int, rng, jitter: float = 0.3) -> np.ndarray:
    """Circular STFT resynthesis: per-frame magnitudes blended from `logspec` (K, bins) by weights `w`
    (frames, K), random phases, Hann overlap-add wrapped around n samples so the loop is seamless."""
    T = n // HOP
    B = logspec.shape[1]
    mag = np.exp(w @ logspec)  # (T, B)
    mag *= np.exp(jitter * rng.standard_normal(mag.shape))
    ph = rng.uniform(0, TAU, mag.shape)
    fr = np.fft.irfft(mag * np.exp(1j * ph), NFFT, axis=1) * signal.windows.hann(NFFT, sym=False)[None]
    out = np.zeros((T, HOP))
    for j in range(NFFT // HOP):
        out += np.roll(fr[:, j * HOP : (j + 1) * HOP], j, axis=0)
    y = out.reshape(-1)
    return y / (np.sqrt(np.mean(y**2)) + 1e-12)


# ------------------------------------------------------------------ resonators


@njit
def bank(x, tgt, seg_t, fm, qm, amps, q0, det, ext, thick, gl, sr):
    """Parallel TPT state-variable band-passes whose centres glide to the per-segment targets (log2 Hz).
    fm: global frequency multiplier per sample (the kick's collapse), qm: Q multiplier (snare opens it)."""
    n_s = len(x)
    K = tgt.shape[1]
    S = tgt.shape[0]
    y = np.zeros(n_s)
    lf = tgt[0].copy()
    ic1 = np.zeros(K)
    ic2 = np.zeros(K)
    seg = 0
    lim = 0.45 * sr
    for n in range(n_s):
        while seg + 1 < S and n >= seg_t[seg + 1]:
            seg += 1
        xn = x[n]
        acc = 0.0
        for k in range(K):
            lf[k] += gl * (tgt[seg, k] - lf[k])
            f = 2.0 ** lf[k] * det[k] * fm[n]
            if f > lim:
                f = lim
            g = np.tan(np.pi * f / sr)
            kk = 1.0 / (q0[k] * qm[n])
            a1 = 1.0 / (1.0 + g * (g + kk))
            a2 = g * a1
            a3 = g * a2
            v3 = xn - ic2[k]
            v1 = a1 * ic1[k] + a2 * v3
            v2 = ic2[k] + a2 * ic1[k] + a3 * v3
            ic1[k] = 2.0 * v1 - ic1[k]
            ic2[k] = 2.0 * v2 - ic2[k]
            a = amps[k]
            if ext[k]:
                a *= thick[n]
            acc += a * kk * v1 / np.sqrt(f / 200.0)
        y[n] = acc
    return y


@njit
def svf_bp(x, f, q, sr):
    """One band-pass resonator with a per-sample centre frequency."""
    y = np.zeros(len(x))
    ic1 = 0.0
    ic2 = 0.0
    kk = 1.0 / q
    for n in range(len(x)):
        g = np.tan(np.pi * min(f[n], 0.45 * sr) / sr)
        a1 = 1.0 / (1.0 + g * (g + kk))
        a2 = g * a1
        a3 = g * a2
        v3 = x[n] - ic2
        v1 = a1 * ic1 + a2 * v3
        v2 = ic2 + a2 * ic1 + a3 * v3
        ic1 = 2.0 * v1 - ic1
        ic2 = 2.0 * v2 - ic2
        y[n] = kk * v1
    return y


@njit
def lp_pump(x, fc, sr):
    """Two one-pole low-passes in series whose cutoff follows fc per sample (the bed's brightness)."""
    y = np.zeros(len(x))
    s1 = 0.0
    s2 = 0.0
    for n in range(len(x)):
        a = 1.0 - np.exp(-TAU * min(fc[n], 0.45 * sr) / sr)
        s1 += a * (x[n] - s1)
        s2 += a * (s1 - s2)
        y[n] = s2
    return y


# ------------------------------------------------------------------ harmony


def chord_intervals(root_pc: int, tonic: int, scale: tuple, sus: bool = False) -> dict:
    """Diatonic triad (+7th, 9th) on a bass pitch class: semitone offsets from the root."""
    deg = [(tonic + s) % 12 for s in scale]
    if root_pc in deg:
        i = deg.index(root_pc)
    else:
        i = int(np.argmin([min((root_pc - d) % 12, (d - root_pc) % 12) for d in deg]))
    third = (deg[(i + 2) % 7] - root_pc) % 12
    fifth = (deg[(i + 4) % 7] - root_pc) % 12
    sev = (deg[(i + 6) % 7] - root_pc) % 12
    nine = (deg[(i + 1) % 7] - root_pc) % 12
    if sus:
        third = (deg[(i + 3) % 7] - root_pc) % 12  # a fourth above: open, unresolved
    return {"t": third, "f": fifth, "s": sev, "n": nine + 12}


def fold_root(m: int, lo: int = 33, hi: int = 44) -> int:
    while m > hi:
        m -= 12
    while m < lo:
        m += 12
    return m


# (name, octave offset above the folded root, interval key, gain, base Q, detune cents, extra)
VOICING = [
    ("sub", 0, None, 0.75, 30.0, 0.0, False),
    ("r1", 12, None, 1.0, 34.0, 0.0, False),
    ("f1", 12, "f", 0.8, 34.0, 0.0, False),
    ("r2", 24, None, 0.95, 40.0, 0.0, False),
    ("t2", 24, "t", 0.8, 40.0, 0.0, False),
    ("f2", 24, "f", 0.75, 40.0, 0.0, False),
    ("r3", 36, None, 0.55, 38.0, 0.0, False),
    ("t3", 36, "t", 0.5, 38.0, 0.0, False),
    ("t1", 12, "t", 0.6, 34.0, 0.0, True),
    ("s2", 24, "s", 0.7, 44.0, 0.0, True),
    ("f3", 36, "f", 0.5, 40.0, 0.0, True),
    ("n3", 36, "n", 0.45, 42.0, 0.0, True),
    ("r4", 48, None, 0.28, 36.0, 0.0, True),
    ("d1", 12, None, 0.8, 50.0, 17.0, True),
    ("d2", 24, None, 0.75, 55.0, -14.0, True),
    ("d3", 24, "t", 0.6, 55.0, 11.0, True),
]


# Variant B's bank is hollow and open: fifths, octaves and a ninth, no thirds until the chord grows.
VOICING_B = [
    ("sub", 0, None, 0.85, 36.0, 0.0, False),
    ("f0", 0, "f", 0.55, 36.0, 0.0, False),
    ("r1", 12, None, 1.0, 44.0, 0.0, False),
    ("f1", 12, "f", 0.9, 44.0, 0.0, False),
    ("r2", 24, None, 0.9, 52.0, 0.0, False),
    ("f2", 24, "f", 0.85, 52.0, 0.0, False),
    ("n2", 12, "n", 0.55, 48.0, 0.0, False),
    ("r3", 36, None, 0.5, 46.0, 0.0, False),
    ("t2", 24, "t", 0.65, 52.0, 0.0, True),
    ("s2", 24, "s", 0.7, 52.0, 0.0, True),
    ("f3", 36, "f", 0.5, 46.0, 0.0, True),
    ("d1", 12, None, 0.8, 60.0, 23.0, True),
    ("d2", 24, None, 0.8, 66.0, -19.0, True),
    ("d3", 24, "f", 0.6, 66.0, 15.0, True),
]
# Variant C's bank is dense and airy: thirds everywhere, detuned doubles from the start, low Q so it hisses.
VOICING_C = [
    ("sub", 0, None, 0.7, 20.0, 0.0, False),
    ("r1", 12, None, 0.95, 22.0, 0.0, False),
    ("t1", 12, "t", 0.85, 22.0, 0.0, False),
    ("f1", 12, "f", 0.7, 22.0, 0.0, False),
    ("r2", 24, None, 0.9, 26.0, 0.0, False),
    ("t2", 24, "t", 0.85, 26.0, 0.0, False),
    ("s2", 24, "s", 0.7, 26.0, 0.0, False),
    ("d1", 12, None, 0.8, 30.0, 21.0, False),
    ("d2", 24, None, 0.75, 32.0, -18.0, False),
    ("r3", 36, None, 0.6, 28.0, 0.0, False),
    ("t3", 36, "t", 0.6, 28.0, 0.0, False),
    ("n3", 36, "n", 0.5, 30.0, 0.0, True),
    ("f3", 36, "f", 0.55, 30.0, 0.0, True),
    ("r4", 48, None, 0.4, 28.0, 0.0, True),
    ("d3", 36, None, 0.5, 34.0, 14.0, True),
]


# ------------------------------------------------------------------ params


VARIANTS = ("asperformed", "halftime", "doubletime")


def params(rng) -> dict:
    """Roll 1 is the bed playing the performance as it was. Any other roll picks one of two designed
    readings of the same idea (the performance in half-time or in double-time), each with its own
    bank topology, colour path, pump and kick settings, then jitters within it."""
    d = dict(variant="asperformed", voicing=VOICING, color_phase=0.0, color_span=1.0, color_base=1.2, color_period=4.0,
             q_mul=1.0, res_mix=1.0, dry_mix=0.30, duck=0.94, duck_tau=0.10, pre=0.018, ripple=0.55, pump_tau=0.075,
             pump_div=1, dive=1.2, dive_tau=0.035, kick_q=12.0, kick_drive=2.2, kick_fold=1.0, kick_lp=150.0,
             snare_ring=0.9, snare_noise=1.0, hat_comb_oct=0.0, hat_hold=3, hat_len=1.0, sus=False, thick_bar=4.0,
             stutter=0, bed_level=1.0, glide=0.035, jitter=0.3, late_gain=0.0, late_ramp=0.15, late_drums=0.8,
             hat_tilt=1.0, snare_shift=0, kick_tail=0.07, snare_len=1.0, snare_open=1.0, dry_open=1.0, top_drop=0)
    if rng is None:
        return d
    u = rng.random()
    v = VARIANTS[1] if u < 0.5 else VARIANTS[2]
    d["variant"] = v
    common = dict(color_phase=rng.uniform(0, 2 * np.pi), stutter=int(rng.integers(1, 3)), jitter=rng.uniform(0.2, 0.5),
                  hat_hold=int(rng.integers(2, 6)), thick_bar=float(rng.choice([4.0, 4.5])))
    d.update(common)
    if v == "halftime":  # hollow open fifths that sing, a slow wide pump, a long collapsing kick
        d.update(voicing=VOICING_B, color_base=0.7, color_period=2.0, color_span=rng.uniform(0.9, 1.4),
                 q_mul=rng.uniform(1.2, 1.8), res_mix=1.0, dry_mix=rng.uniform(0.08, 0.2), duck=rng.uniform(0.9, 0.97),
                 duck_tau=rng.uniform(0.17, 0.26), pre=0.03, ripple=rng.uniform(0.6, 0.95), pump_tau=0.14, pump_div=2,
                 dive=rng.uniform(1.6, 2.4), dive_tau=rng.uniform(0.05, 0.08), kick_fold=rng.uniform(1.3, 1.9),
                 kick_lp=130.0, snare_ring=rng.uniform(1.1, 1.6), snare_noise=0.8, hat_comb_oct=1.0, hat_len=rng.uniform(1.4, 1.8), hat_hold=int(rng.integers(5, 7)),
                 sus=True, glide=rng.uniform(0.07, 0.14), jitter=0.2, late_gain=0.0, late_ramp=0.15, late_drums=0.8,
                 bed_level=rng.uniform(0.95, 1.25), hat_tilt=0.8, snare_shift=-12, snare_open=0.7, dry_open=0.8, top_drop=12, kick_tail=rng.uniform(0.08, 0.11), snare_len=1.6)
    else:  # dense airy thirds, a tight fast pump, a short hard kick
        d.update(voicing=VOICING_C, color_base=1.6, color_period=1.0, color_span=rng.uniform(1.1, 1.8),
                 q_mul=rng.uniform(0.5, 0.8), res_mix=1.0, dry_mix=rng.uniform(0.2, 0.3), duck=rng.uniform(0.92, 0.97),
                 duck_tau=rng.uniform(0.045, 0.07), pre=0.014, ripple=rng.uniform(1.0, 1.3), pump_tau=0.03,
                 dive=rng.uniform(0.6, 1.0), dive_tau=rng.uniform(0.015, 0.025), kick_fold=rng.uniform(2.0, 2.8),
                 kick_lp=200.0, snare_ring=rng.uniform(0.4, 0.7), snare_noise=1.2, hat_comb_oct=-1.0, hat_hold=2,
                 hat_len=rng.uniform(0.35, 0.5), sus=False, glide=rng.uniform(0.015, 0.03), jitter=0.45, late_gain=0.0, late_ramp=0.15, late_drums=0.8,
                 bed_level=rng.uniform(1.1, 1.3), hat_tilt=1.15, snare_shift=5, snare_open=1.3, dry_open=1.3, top_drop=0, kick_tail=rng.uniform(0.035, 0.05), snare_len=0.4)
    return d


def retime(hits, variant: str, loop):
    """The performance as the variant reads it. Half-time stretches bars 1-3.5 over the loop and keeps the
    performed last bar as the break; double-time squeezes the whole performance into the first half and
    plays it again, thinned, in the second. Each hit lands on the swung grid slot its new position names
    (plus its own micro-timing, scaled), so the bed's pump stays locked to the drums."""
    grid = Grid(loop)
    half = loop.n // 2
    out = []

    def moved(h, new_slot: float, scale: float):
        g = copy.copy(h)
        g.sample = (grid.slot(new_slot) + int(round((h.sample - grid.slot(h.slot)) * scale))) % loop.n
        g.slot = int(np.floor(new_slot + 1e-9))
        return g

    if variant == "halftime":
        for h in hits:
            if h.slot >= 112:
                out.append(h)
            elif h.slot < 56:
                out.append(moved(h, 2.0 * h.slot, 2.0))
    elif variant == "doubletime":
        hat_n = 0
        for h in hits:
            g = moved(h, h.slot / 2.0, 0.5)
            out.append(g)
            c = copy.copy(g)
            c.sample, c.slot = g.sample + half, g.slot + 64
            if h.role == "hat":
                hat_n += 1
                if hat_n % 2 == 0:
                    continue
            if h.role == "snare" and h.vel < 0.7:
                continue
            out.append(c)
    else:
        out = list(hits)
    return sorted(out, key=lambda h: h.sample)


# ------------------------------------------------------------------ the loop


class Grid:
    def __init__(self, loop):
        self.six, self.sw, self.sr = loop.sixteenth, loop.swing, loop.sr

    def slot(self, i: float) -> int:
        i0 = int(np.floor(i + 1e-9))
        a = (i0 + self.sw * (i0 % 2)) * self.six * self.sr
        b = (i0 + 1 + self.sw * ((i0 + 1) % 2)) * self.six * self.sr
        return int(round(a + (b - a) * (i - i0)))


def add_wrapped(dst: np.ndarray, start: int, seg: np.ndarray) -> None:
    """Add seg into dst at start; whatever passes the end wraps to the front (the loop repeats)."""
    n = len(dst)
    start %= n
    m = min(len(seg), n - start)
    dst[start : start + m] += seg[:m]
    rest = seg[m:]
    while len(rest):
        k = min(len(rest), n)
        dst[:k] += rest[:k]
        rest = rest[k:]


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    sr, N = loop.sr, loop.n
    rng = np.random.default_rng([roll, zlib.crc32(b"breath")])
    grid = Grid(loop)
    tonic, scale = parse_key(loop.key)
    six = loop.sixteenth * sr
    bar = 16
    hits = retime(sorted(loop.hits, key=lambda h: h.sample), p["variant"], loop)
    col = corpus(loop.take, sr)
    colors = col["colors"]
    K = len(colors)

    # ---------------- the bass note at every moment
    notes = sorted(loop.bass, key=lambda b: b.start)
    seg_t = np.array([0] + [b.start for b in notes[1:]] if notes else [0], dtype=np.int64)
    seg_m = [fold_root(b.midi) for b in notes] if notes else [fold_root(45)]

    def root_at(s: int) -> int:
        i = int(np.searchsorted(seg_t, s % N, side="right")) - 1
        return seg_m[max(i, 0)]

    # ---------------- the bed: take noise, coloured by a slow path through the colours
    T = N // HOP
    tt = (np.arange(T) * HOP / sr) / (loop.sixteenth * 4)  # in beats
    bars_f = tt / 4.0
    base = p["color_base"] + 0.7 * np.sin(TAU * bars_f / p["color_period"] + p["color_phase"]) * p["color_span"] + 1.2 * np.clip((bars_f - 4) / 1.0, 0, 1)
    pos = np.clip(base, 0, K - 1.0)
    pos[bars_f >= 4] = np.clip(pos[bars_f >= 4], 0, K - 1.0)
    w = np.exp(-((pos[:, None] - np.arange(K)[None]) ** 2) / 0.5)
    w /= w.sum(1, keepdims=True)
    bed = synth_bed(colors, w, N, rng, p["jitter"])
    hiss_w = np.zeros((T, K))
    hiss_w[:, K - 1] = 1.0
    hiss_w[:, K - 2] = 0.6
    hiss = synth_bed(colors, hiss_w, N, np.random.default_rng([roll, 3]), 0.35)

    # ---------------- envelopes: duck, ripple, open, collapse, thickness
    duck = np.ones(N)
    opn = np.zeros(N)
    fm = np.ones(N)
    pre = int(p["pre"] * sr)

    def circ(arr, start, seg, op="mul"):
        idx = (start + np.arange(len(seg))) % N
        if op == "mul":
            arr[idx] *= seg
        else:
            arr[idx] += seg

    def notch(start, d, lead, tau, fall=0.005):
        """Gain dip: falls (raised cosine) from `lead` seconds before `start`, holds to the hit, recovers as 1 - d e^(-t/tau)."""
        nl, nf = int(lead * sr), int(fall * sr)
        L = int(5 * tau * sr)
        t = np.arange(L) / sr
        f = 1 - d * 0.5 * (1 - np.cos(np.linspace(0, np.pi, nf)))
        circ(duck, start - nl, np.concatenate([f, np.full(max(0, nl - nf), 1 - d), 1 - d * np.exp(-t / tau)]))

    for h in hits:
        s = h.sample
        if h.role == "kick":
            heavy = h.vel >= 0.62
            d = p["duck"] * (1.0 if heavy else 0.55) * (0.75 + 0.25 * h.vel)
            notch(s, d, p["pre"], p["duck_tau"] * (1.0 if heavy else 0.6))
            dl = int(5 * p["dive_tau"] * sr)
            tdv = np.arange(dl) / sr
            circ(fm, s, 1 + (p["dive"] * (0.5 + 0.5 * h.vel) if heavy else 0.4) * np.exp(-tdv / p["dive_tau"]) * (1 + 0.4 * h.bright), "mul")
        elif h.role == "snare":
            heavy = h.vel >= 0.55
            L = int(0.5 * sr)
            t = np.arange(L) / sr
            circ(opn, s, (1.0 if heavy else 0.5) * (0.5 + 0.5 * h.vel) * np.exp(-t / 0.11), "add")
            notch(s, 0.85 if heavy else 0.45, p["pre"] * 0.8, 0.05)
        else:
            notch(s, 0.8 * h.vel + 0.2, 0.012, 0.03, fall=0.004)
    # the 16th ripple: every slot pulses, accents come from the pattern
    role_at = {}
    for h in hits:
        role_at.setdefault(h.slot, []).append(h)
    ripple = np.ones(N)
    for i in range(8 * bar):
        a = grid.slot(i)
        pulse_t = np.arange(grid.slot(i + 1) - a) / sr  # the pulse fills its own (swung) slot: no gaps, no overlaps
        hs = role_at.get(i, [])
        depth = (0.10 + (0.08 if i % 2 == 0 else 0.0) + (0.08 if i % 4 == 0 else 0.0))
        if p["pump_div"] == 2 and i % 2:
            depth *= 0.3
        for h in hs:
            if h.role == "hat":
                depth += 0.35 * h.vel
            elif h.role == "snare":
                depth += 0.15 * h.vel
        depth = min(depth * p["ripple"] * 1.3, 0.85)
        pu = np.minimum(1.0, pulse_t / 0.010) * np.exp(-pulse_t / p["pump_tau"])
        circ(ripple, a, 1 - depth + depth * pu)
    ripple = uniform_filter1d(ripple, int(0.003 * sr), mode="wrap")  # no gain steps at slot edges
    # thickness ramps in at the second half
    thick = np.clip((np.arange(N) / (six * bar) - p["thick_bar"] + 0.5) / 0.5, 0, 1) ** 1.5
    # ---------------- the bank
    names = p["voicing"]
    Kr = len(names)
    nseg = len(seg_t)
    tgt = np.zeros((nseg, Kr))
    for si in range(nseg):
        r = seg_m[si]
        iv = chord_intervals(r % 12, tonic, scale, sus=p["sus"] and (si % 5 == 2))
        for k, (nm, octv, key, g, q, det, ext) in enumerate(names):
            m = r + (octv - p["top_drop"] if octv >= 24 else octv) + (iv[key] if key else 0)
            tgt[si, k] = np.log2(mhz(m))
    amps = np.array([v[3] for v in names])
    q0 = np.array([v[4] for v in names]) * p["q_mul"]
    det = np.array([2.0 ** (v[5] / 1200.0) for v in names])
    ext = np.array([v[6] for v in names])
    qm = 1.0 / (1.0 + 1.8 * np.clip(opn, 0, 1.5))
    gl = 1.0 - np.exp(-1.0 / (p["glide"] * sr))
    # run two laps and keep the second, so the resonators are already ringing at the top of the loop and
    # whatever rings at the end carries over the seam (the bank is circular like the bed)
    res = bank(np.tile(bed, 2), np.vstack([tgt, tgt]), np.concatenate([seg_t, seg_t + N]).astype(np.int64), np.tile(fm, 2),
               np.tile(qm, 2), amps, q0, det, ext, np.tile(thick, 2), gl, float(sr))[N:]
    res /= np.sqrt(np.mean(res**2)) + 1e-12
    res = np.tanh(1.5 * res) / np.tanh(1.5) * 0.9  # the bed saturates: intermodulation between the chord tones
    res /= np.sqrt(np.mean(res**2)) + 1e-12
    lowbed = signal.sosfilt(signal.butter(2, p["kick_lp"], "lp", fs=sr, output="sos"), res)  # the bed's own bottom, before it is ducked
    dry = lp_pump(bed, p["dry_open"] * (260.0 + 2600.0 * np.clip(opn, 0, 1.6) + 900.0 * (1 - ripple) + 150.0 * (1 - duck)), float(sr))
    dry /= np.sqrt(np.mean(dry**2)) + 1e-12
    # the bed swells as it thickens and again into the break, so the second half is never the quieter one
    late = 1.0 + p["late_gain"] * thick + p["late_ramp"] * np.clip((np.arange(N) / (six * bar) - 6.0) / 1.0, 0, 1)
    bedsig = (p["res_mix"] * res + p["dry_mix"] * dry) * duck * ripple * late

    # ---------------- stutters: the bed buffer-repeats (granular), inside the voice
    f1 = int(0.002 * sr)
    if p["stutter"] == 1:  # (start slot, slots per repeat, pitch ladder in semitones, one entry per repeat)
        stut = [(6 * bar + 12, 2.0, [0, 0]), (7 * bar + 4, 2.0, [0, 0]), (7 * bar + 8, 1.0, [0, 0, 0, 0]),
                (7 * bar + 12, 1.0, [0, 0, 3, 7])]  # every ladder ends by slot 128: nothing is cut at the loop end
    else:
        stut = [(5 * bar + 8, 2.0, [0, -5]), (6 * bar + 8, 2.0, [0, 0, 7, 12]), (7 * bar + 4, 2.0, [0, 0]),
                (7 * bar + 12, 1.0, [0, 0, 0, 0])]
    orig = bedsig.copy()
    for start, win, ladder in stut:
        a = grid.slot(start)
        wl = grid.slot(start + win) - a
        srcseg = orig[a : a + wl]
        for j, semi in enumerate(ladder):
            d0 = a + j * wl
            d1 = min(N, d0 + wl)
            if d1 <= d0:
                break
            rate = 2.0 ** (semi / 12.0)
            seg = np.interp(np.arange(d1 - d0) * rate, np.arange(len(srcseg)), srcseg, right=0.0)
            seg[:f1] *= np.linspace(0, 1, f1)
            seg = fade_out(seg, f1)
            bedsig[d0:d1] = seg
    # ---------------- hits carved from the bed
    out = np.zeros(N + 2 * sr)
    out[:N] += bedsig * 0.085 * p["bed_level"]
    drums = np.zeros(N + 2 * sr)

    hiss_big = np.concatenate([hiss, hiss[: 2 * sr]])
    for h in hits:
        s = h.sample
        v = h.vel
        if h.role == "kick":
            heavy = v >= 0.62
            y = kick_voice(h, root_at(s), lowbed, bed, p, sr, heavy)
            g = (0.95 if heavy else 0.40) * vel_gain(v)
        elif h.role == "snare":
            heavy = v >= 0.55
            r = root_at(s)
            iv = chord_intervals(r % 12, tonic, scale)
            y = snare_voice(h, r, iv, bed, p, sr, heavy, thick_on=s >= p["thick_bar"] * bar * six)
            g = (0.78 if heavy else 0.30) * vel_gain(v)
        else:
            r = root_at(s)
            y = hat_voice(h, r, chord_intervals(r % 12, tonic, scale), hiss_big, p, sr)
            g = 1.0 * vel_gain(v)
        if s >= p["thick_bar"] * bar * six:  # the thicker half plays its quiet hits louder, so it is never the thinner half
            g *= 1.0 + p["late_drums"] * (1.0 if (h.role == "hat" or v < 0.62) else 0.25) * (1.0 + 0.9 * min(1.0, max(0.0, s / (six * bar) - 6.0)))
        drums_seg = y * g
        k = len(drums_seg)
        if s + k > len(drums):
            drums_seg = drums_seg[: len(drums) - s]
        drums[s : s + len(drums_seg)] += drums_seg
    out += drums
    return dc_block(out, sr, 22.0) * 0.85


# ------------------------------------------------------------------ voices


def kick_voice(h, root_midi, lowbed, bed, p, sr, heavy):
    """The bed collapsing: its own bottom band, read from the moment of the hit at a rate that falls from a
    few times too fast to normal (every ringing resonator slides down at once), then folded back on itself so
    the band's partials pile up into a thump. A crack of the bed's highs and the take's own click ride on top."""
    n = int(0.45 * sr)
    t = np.arange(n) / sr
    N = len(lowbed)
    f0 = float(mhz(root_midi))
    if f0 < 52:
        f0 *= 2
    s0 = h.sample % N
    w = np.take(lowbed, np.arange(s0, s0 + int(1.2 * sr / f0)), mode="wrap")
    s0 = (s0 + int(np.argmax(w))) % N  # start on a crest of the band so the hit is struck, not faded in
    rate = 1.0 + (1.6 + 1.4 * h.bright) * p["dive"] * np.exp(-t / p["dive_tau"])
    ridx = np.cumsum(rate) - rate[0]
    base = np.floor(ridx).astype(np.int64)
    fr = ridx - base
    a0 = np.take(lowbed, s0 + base, mode="wrap")
    a1 = np.take(lowbed, s0 + base + 1, mode="wrap")
    body = a0 + fr * (a1 - a0)
    body /= np.sqrt(np.mean(body[: int(0.05 * sr)] ** 2)) + 1e-9
    body *= 1.0 / 1.4
    # an octave-down divider on the band's own zero crossings: the thump under the collapse
    up = (body[1:] > 0) & (body[:-1] <= 0)
    flip = np.cumsum(np.concatenate([[0], up])) % 2
    div = signal.lfilter([1 - np.exp(-TAU * 70.0 / sr)], [1, -np.exp(-TAU * 70.0 / sr)], 2.0 * flip - 1.0)
    div = signal.lfilter([1 - np.exp(-TAU * 70.0 / sr)], [1, -np.exp(-TAU * 70.0 / sr)], div)
    drive = p["kick_fold"] * (0.9 + 0.7 * h.vel + 1.6 * h.bright)
    y = 0.7 * np.tanh(1.3 * body) + 0.6 * np.sin(drive * 1.6 * body) + 1.6 * div  # the band, plus the band folded over itself
    y *= np.minimum(1.0, t / 0.0012) * np.exp(-t / (p["kick_tail"] + 0.04 * h.vel))
    nb = int(0.006 * sr)
    pos = (h.src * 7 + 12345) % (len(bed) - nb)
    m = h.mouth[: int(0.012 * sr)] if len(h.mouth) else np.zeros(1)
    m = sketch.filt(m, "lp", 900.0, 0.7, sr) if len(m) > 8 else m
    clk = np.zeros(n)
    clk[:nb] = bed[pos : pos + nb] * np.hanning(2 * nb)[nb:] * 0.6
    clk[: len(m)] += 1.4 * m
    clk[:24] += (h.bright**1.5) * 14.0 * np.hanning(48)[24:] * bed[pos : pos + 24] / (np.abs(bed[pos : pos + 24]).max() + 1e-9)
    clk[0] += 3.0 + 3.0 * h.vel
    y = y / (np.abs(y).max() + 1e-9) + (0.3 + 1.4 * h.bright) * clk / (np.abs(clk).max() + 1e-9) * np.exp(-t / 0.004)
    sn = svf_bp(np.take(bed, np.arange(pos + nb, pos + nb + n), mode="wrap"), np.full(n, 1800.0 + 1800.0 * h.bright), 1.3, float(sr))
    y += 1.6 * h.bright**2 * sn / (np.abs(sn).max() + 1e-9) * np.exp(-t / 0.007)
    y = np.tanh(1.5 * y)
    y *= np.minimum(1.0, t / 0.0015)
    y = sketch.filt(y, "hp", 32.0, 0.7, sr)
    y = np.tanh(y / (2.4 * np.sqrt(np.mean(y[: int(0.03 * sr)] ** 2)) + 1e-9))  # level by the first 30 ms, so a long sub never shrinks the strike
    y = y / (np.abs(y).max() + 1e-9)
    return fade_out(y, int(0.02 * sr))


def snare_voice(h, root_midi, iv, bed, p, sr, heavy, thick_on):
    """Mids of the bed bursting, with the chord's upper partials pinged."""
    n = int((0.30 if heavy else 0.14) * p["snare_len"] * sr)
    t = np.arange(n) / sr
    pos = (h.src * 13 + 777) % (len(bed) - n)
    noise = bed[pos : pos + n].copy()
    b = h.bright
    # a band of the bed sweeping up through the mids
    fc = 700.0 * p["snare_open"] ** 0.5 + (500.0 + 5000.0 * b**1.2) * p["snare_open"] * (1 - np.exp(-t / 0.03))
    burst = svf_bp(noise, fc, 1.6, float(sr))
    burst *= np.minimum(1.0, t / 0.0008) * np.exp(-t / (0.040 + 0.05 * h.dur))
    # the chord's partials in the mids, struck
    ex = np.zeros(n)
    ex[:24] = noise[:24] * 2.0
    ex += burst * 0.5
    rings = np.zeros(n)
    oct0 = (36 if b < 0.5 else 48) + p["snare_shift"]
    parts = [0, iv["f"], iv["t"] + 12, 12, iv["f"] + 12]
    if thick_on:
        parts += [iv["s"] + 12, iv["n"], 24]
    for j, o in enumerate(parts):
        f = float(mhz(root_midi + oct0 + o - 12)) * (1 + 0.012 * (j % 3 - 1))
        f = min(f, 7000.0)
        fa = np.full(n, f) * (1 + 0.08 * np.exp(-t / 0.01))
        rings += svf_bp(ex, fa, 55.0 + 10 * j, float(sr)) * 10 ** ((j - 2) * (b - 0.5) * 0.9) * (0.9 ** j)
    rings /= np.abs(rings).max() + 1e-9
    burst /= np.abs(burst).max() + 1e-9
    m = h.mouth[: int(0.03 * sr)]
    mt = np.zeros(n)
    if len(m) > 8:
        mt[: len(m)] = sketch.filt(m, "hp", 600.0, 0.7, sr)
    y = p["snare_noise"] * burst + p["snare_ring"] * rings * np.exp(-t / 0.06) + 0.35 * mt / (np.abs(mt).max() + 1e-9)
    y = np.tanh(2.0 * y / (np.abs(y).max() + 1e-9))
    y = sketch.filt(y, "hp", 160.0, 0.7, sr)
    y *= np.minimum(1.0, t / 0.0006)
    y = y / (np.abs(y).max() + 1e-9)
    return fade_out(y, int(0.01 * sr))


def hat_voice(h, root_midi, iv, hiss, p, sr):
    """A short slice of the take's hiss through a comb tuned to the chord, sample-and-held."""
    b, v = h.bright, h.vel
    n = int((0.012 + 0.03 * (0.4 + v) * p["hat_len"] + 0.02 * h.dur) * sr)
    t = np.arange(n) / sr
    pos = (h.src * 31 + 99) % (len(hiss) - n)
    g = hiss[pos : pos + n].copy()
    m = h.mouth[: n] if len(h.mouth) else np.zeros(1)
    if len(m) > 8:
        g[: len(m)] += 0.3 * m
    # comb tuned to the chord: the partial of the bass pitch class nearest a target that rises with brightness
    target = 2600.0 * 2.0 ** (1.5 * b + p["hat_comb_oct"] * 0.5)
    tones = np.array([0.0, iv["t"], iv["f"], iv["s"]])  # the actual diatonic chord on the bass note
    cands = np.concatenate([mhz(root_midi % 12 + 12 * o + tones) for o in range(4, 9)])
    f = float(cands[np.argmin(np.abs(np.log2(cands / target)))])
    y = sketch.comb(g, f, 0.012, sr, 0.15)
    y = y + 0.4 * g
    y = sketch.filt(y, "hp", (1500.0 + 2500.0 * b) * p["hat_tilt"], 0.7, sr)
    y = sketch.filt(y, "lp", min(18000.0, 4500.0 * 2.0 ** (1.7 * b) * p["hat_tilt"]), 0.7, sr)
    k = int(p["hat_hold"])
    idx = (np.arange(n) // max(1, k)) * max(1, k)
    y = y[idx]
    y = np.tanh(1.6 * y / (np.abs(y).max() + 1e-9))
    y *= np.minimum(1.0, t / 0.0004) * np.exp(-t / (0.006 + 0.01 * v))
    y = y / (np.abs(y).max() + 1e-9)
    return fade_out(y, int(0.003 * sr))


# ------------------------------------------------------------------ fallbacks (render_loop does the real work)


def _hit(h, p, rng, sr):
    n = int(0.05 * sr)
    return np.tanh(3 * rng.standard_normal(n)) * np.exp(-np.arange(n) / (0.01 * sr))


def _phrase(c, p, rng, sr):
    return np.sin(sketch.phase_of(c.f, sr)) * c.amp


PALETTE = sketch.Palette(
    name="breath",
    blurb="Your breath and room noise become a bed that sings chords and pumps with the beat, drums carved out of it. Roll 2 is double-time.",
    hits={"kick": _hit, "snare": _hit, "hat": _hit},
    phrase=_phrase,
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
