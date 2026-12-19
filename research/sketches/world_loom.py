"""Loom: a network of coupled feedback strings that the voice tunes and pushes to the edge.

    cd research && uv run python sketches/world_loom.py [--quick]

Six or so digital waveguide loops (cubic-Lagrange fractional delay, one-pole
damping that follows brightness, an allpass chain for stiffness, a memoryless
nonlinearity per loop: tanh, diode, wavefold, integer-hold) are coupled through an
NxN matrix. The hum's pitch (voiced frames only, held otherwise, nudged toward the
key the hum histogram implies) sets every delay length through a ratio family, so
the network is a chord that follows the melody. Each hit of the beatbox kicks the
network with its own transient, bends the pitches, and switches which pair of
loops is coupled hardest for 100 ms. Loudness sets drive and the loop-gain
target; breathiness mixes noise for the take's audio; the take itself, split into
four bands, excites different loops. A slow gain servo (50 ms) pulls each loop's
gain toward a setpoint g*, so the network can hold below howling, on the edge,
or in a bounded limit cycle, and never run away.

Runs at 4x oversampling in numba. Everything is derived from the take's
evidence curves, read by absolute time; there is no grid or loop.
Writes WAVs and notes.md to out/sketches/worlds/loom/.
Measured, not heard.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import world_api  # noqa: E402

ROOT = HERE.parent
BIN = ROOT.parent / "target" / "release" / "takedown"
MATERIAL = ROOT / "out/sketches/worlds/_material"
OUT = ROOT / "out/sketches/worlds/loom"
PNG = OUT / "_png"
WORK = OUT / "_work"
GOLDEN = ROOT / "data/golden"

SR = 48000
OVER = 4
SRI = SR * OVER
GRID = 16 * OVER  # control grid: 3 kHz
CR = SRI / GRID
NMAX = 8
BUF = 8192
MASK = BUF - 1

EXCERPTS = [
    ("takedown0-65-90", "steady beatbox"),
    ("takedown1-28-53", "hum"),
    ("takedown1-152-180", "abstract breath"),
    ("takedown0-149-179", "dense mixed"),
]

RATIOS = {
    "harmonic": [0.5, 1, 2, 3, 4, 5, 6, 8],
    "ji": [0.5, 1, "t", 1.5, 2, "2t", 3, 4],
    "stiff": [0.5, 1, 2, 3, 4, 5, 6, 7],
    "metal": [0.5, 1, 1.593, 2.136, 2.653, 2.756, 3.5, 4.2],
}
TOPOLOGIES = ["ring", "chain", "star", "all", "twocluster", "cascade"]

BASE = dict(
    n=6, ratios="ji", detune=8.0, topology="ring", coupling=0.15, nl=[0] * NMAX,
    gstar=1.0, kp=0.06, stiff=0.0, n_ap=2, glide_ms=120.0, anchor=0.0,
    s_lo=0.3, s_hi=1.0, drive_lo=1.0, drive_hi=3.0, damp=3.0,
    exc="raw", egain=1.0, noise_amt=0.3, hit_gain=4.0, hit_drop=2.0, boost=0.35,
    band_map=[0, 1, 2, 3, 0, 1, 2, 3], vca=0.6,
    bright_pitch=0.0, hit_pitch=0.0, width=1.0,  # pitch from brightness and from the hits (semitones span), chord width (1 = the ratio family as is)
)

_NAMED = {
    "glass-bell-lattice": dict(
        n=7, ratios="metal", detune=14.0, topology="ring", coupling=0.10, nl=[0, 0, 0, 1, 0, 0, 0],
        gstar=0.975, kp=0.04, stiff=0.12, n_ap=2, glide_ms=60.0, s_lo=0.2, s_hi=0.7,
        drive_lo=1.0, drive_hi=1.8, damp=6.0, exc="trans", egain=1.4, hit_gain=14.0, hit_drop=0.5, boost=0.5, noise_amt=0.1, vca=0.7),
    "bowed-wall": dict(
        n=6, ratios="harmonic", detune=6.0, topology="all", coupling=0.14, nl=[0, 2, 0, 2, 1, 0],
        gstar=1.025, kp=0.20, stiff=0.04, n_ap=2, glide_ms=140.0, anchor=0.2, s_lo=0.4, s_hi=1.3,
        drive_lo=1.5, drive_hi=4.5, damp=3.0, exc="hum", egain=1.0, hit_gain=5.0, hit_drop=3.0, boost=0.3, noise_amt=0.2, vca=0.85),
    "pitched-choke": dict(
        n=6, ratios="stiff", detune=10.0, topology="cascade", coupling=0.30, nl=[3, 1, 3, 1, 0, 3],
        gstar=0.93, kp=0.04, stiff=0.55, n_ap=4, glide_ms=40.0, s_lo=0.3, s_hi=1.0,
        drive_lo=1.5, drive_hi=3.5, damp=1.6, exc="raw", egain=1.6, hit_gain=10.0, hit_drop=5.0, boost=0.4, noise_amt=0.5, vca=0.8),
    "edge-howl-drone": dict(
        n=6, ratios="ji", detune=5.0, topology="star", coupling=0.18, nl=[0, 0, 1, 0, 0, 2],
        gstar=1.0, kp=0.15, stiff=0.02, n_ap=1, glide_ms=420.0, anchor=0.5, s_lo=0.25, s_hi=0.8,
        drive_lo=1.0, drive_hi=2.2, damp=2.5, exc="hum", egain=0.7, hit_gain=2.5, hit_drop=0.0, boost=0.15, noise_amt=0.15, vca=0.5),
    "metal-throat": dict(
        n=8, ratios="metal", detune=20.0, topology="twocluster", coupling=0.22, nl=[2, 0, 2, 1, 0, 2, 1, 0],
        gstar=1.015, kp=0.20, stiff=0.25, n_ap=3, glide_ms=35.0, s_lo=0.5, s_hi=1.3,
        drive_lo=2.0, drive_hi=6.0, damp=4.0, exc="raw", egain=1.5, hit_gain=8.0, hit_drop=4.0, boost=0.5, noise_amt=0.35, vca=0.9),
    "tuned-noise-wall": dict(
        n=6, ratios="harmonic", detune=12.0, topology="chain", coupling=0.20, nl=[1, 2, 0, 2, 1, 2],
        gstar=1.03, kp=0.25, stiff=0.18, n_ap=2, glide_ms=200.0, anchor=0.3, s_lo=0.6, s_hi=1.4,
        drive_lo=2.5, drive_hi=7.0, damp=2.2, exc="noise", egain=1.3, hit_gain=3.0, hit_drop=1.0, boost=0.25, noise_amt=1.0, vca=0.85),
}
NAMED = {k: {**BASE, **v, "nl": (v["nl"] + [0] * NMAX)[:NMAX]} for k, v in _NAMED.items()}


def draw_setting(seed: int) -> dict:
    """A seeded draw over the structural dimensions: topology, nonlinearities, g*, ratios, excitation, size."""
    r = np.random.default_rng(1000 + seed)
    s = dict(BASE)
    s["n"] = int(r.integers(4, 9))
    s["ratios"] = str(r.choice(list(RATIOS)))
    s["topology"] = str(r.choice(TOPOLOGIES))
    s["nl"] = [int(v) for v in r.integers(0, 4, NMAX)]
    s["gstar"] = float(r.choice([0.90, 0.95, 0.985, 1.0, 1.015, 1.03]))
    s["coupling"] = float(r.uniform(0.06, 0.32))
    s["detune"] = float(r.uniform(3, 25))
    s["stiff"] = float(r.choice([0.0, 0.1, 0.3, 0.6]))
    s["n_ap"] = int(r.integers(1, 5))
    s["glide_ms"] = float(r.choice([30, 80, 200, 450]))
    s["anchor"] = float(r.choice([0.0, 0.3, 0.7]))
    s["damp"] = float(r.uniform(1.6, 6.0))
    s["drive_lo"] = float(r.uniform(1.0, 2.5))
    s["drive_hi"] = s["drive_lo"] + float(r.uniform(0.5, 4.5))
    s["s_hi"] = float(r.uniform(0.6, 1.3))
    s["kp"] = float(r.uniform(0.04, 0.25))
    s["s_lo"] = s["s_hi"] * float(r.uniform(0.2, 0.5))
    s["exc"] = str(r.choice(["raw", "noise", "trans", "hum"]))
    s["egain"] = float(r.uniform(0.7, 1.8))
    s["hit_gain"] = float(r.uniform(2, 14))
    s["hit_drop"] = float(r.uniform(0, 5))
    s["boost"] = float(r.uniform(0.1, 0.5))
    s["noise_amt"] = float(r.uniform(0.1, 0.8))
    s["band_map"] = [int(v) for v in r.integers(0, 4, NMAX)]
    return s


# ------------------------------------------------------------------ evidence


_EV: dict = {}


def evidence(wav: Path) -> tuple[dict, np.ndarray]:
    """The take's evidence curves and picked onsets, from `takedown analyze` (cached by content in world_api)."""
    key = world_api.file_key(wav)
    if key not in _EV:
        fr, on = world_api.analysis(wav)
        keys = ("time_s", "f0_hz", "voiced", "voiced_p", "loudness_db", "centroid_hz", "cpp_db")
        t_on = np.zeros(len(on), dtype=[("time_s", float)])
        t_on["time_s"] = np.asarray(on["time_s"], float) if len(on) else []
        _EV.clear()
        _EV[key] = ({k: np.asarray(fr[k], float) for k in keys}, t_on)
    return _EV[key]


def key_of(ev: dict) -> tuple[float, str]:
    """Tonic (Hz, folded to 70-140) and third quality from the pitch-class histogram of voiced frames."""
    m = (ev["voiced"] > 0.5) & (ev["voiced_p"] > 0.6) & (ev["f0_hz"] > 50) & (ev["f0_hz"] < 700)
    if m.sum() < 30:
        return 110.0, "major"
    cents = 1200 * np.log2(ev["f0_hz"][m] / 55.0)
    pc = np.mod(np.round(cents / 100.0), 12).astype(int)
    h = np.bincount(pc, minlength=12).astype(float)
    root = int(np.argmax(h))
    dev = cents[pc == root] - 100 * np.round(cents[pc == root] / 100)
    f = 55.0 * 2 ** ((root * 100 + float(np.median(dev))) / 1200)
    while f < 70:
        f *= 2
    while f > 140:
        f /= 2
    third = "minor" if h[(root + 3) % 12] > h[(root + 4) % 12] else "major"
    return f, third


# ------------------------------------------------------------------ controls


def smooth(x: np.ndarray, ms: float, rate: float = 200.0) -> np.ndarray:
    a = 1.0 - math.exp(-1.0 / (ms * 1e-3 * rate))
    return signal.lfilter([a], [1, -(1 - a)], x, zi=[(1 - a) * x[0]])[0] if len(x) else x


def grid_curve(t_frames: np.ndarray, v: np.ndarray, n_grid: int) -> np.ndarray:
    return np.interp(np.arange(n_grid) / CR, t_frames, v)


def build_controls(ev: dict, onsets: np.ndarray, x96: np.ndarray, s: dict, shift_s: float, seed: int) -> dict:
    n = len(x96)
    ng = n // GRID + 2
    tf = ev["time_s"]
    dur = n / SRI
    ln2 = math.log(2)

    # pitch: voiced frames only, median filtered, held; folded into 60..240 Hz; pulled toward the key by `anchor`
    ok = (ev["voiced"] > 0.5) & (ev["voiced_p"] > 0.6) & (ev["f0_hz"] > 50) & (ev["f0_hz"] < 700)
    key_f, third = key_of(ev)
    lf = np.log(np.maximum(ev["f0_hz"], 1.0))
    last = math.log(float(np.median(ev["f0_hz"][ok])) if ok.any() else key_f)
    lfh = np.empty_like(lf)
    for i in range(len(lf)):
        if ok[i]:
            last = lf[i]
        lfh[i] = last
    lfh = signal.medfilt(lfh, 5)
    lo, hi = math.log(60.0), math.log(240.0)
    lfh = np.where(lfh < lo, lfh + np.ceil((lo - lfh) / ln2) * ln2, lfh)
    lfh = np.where(lfh > hi, lfh - np.ceil((lfh - hi) / ln2) * ln2, lfh)
    kl = math.log(key_f) + ln2 * np.round((lfh - math.log(key_f)) / ln2)
    lfh = smooth((1 - s["anchor"]) * lfh + s["anchor"] * kl, s["glide_ms"])

    loud = ev["loudness_db"]
    p10, p95 = np.percentile(loud, [10, 95])
    L = np.sqrt(np.clip(smooth(np.clip((loud - p10) / max(p95 - p10, 6.0), 0, 1), 40.0), 0, 1))
    lfast = smooth(np.clip((loud - p10) / max(p95 - p10, 6.0), 0, 1.2), 8.0) ** 1.5
    bright = smooth(np.clip(ev["centroid_hz"], 150, 9000), 30.0)
    cp = ev["cpp_db"]
    c10, c90 = np.percentile(cp, [15, 85])
    breath = smooth(np.clip((c90 - cp) / max(c90 - c10, 1.0), 0, 1), 60.0)  # low CPP is breathy

    t_on = onsets["time_s"].astype(float) if onsets.size else np.zeros(0)
    t_on = t_on[(t_on > 0.01) & (t_on < dur - 0.05)]
    cents = np.interp(t_on + 0.012, tf, ev["centroid_hz"]) if len(t_on) else np.zeros(0)
    rank = np.argsort(np.argsort(cents)) / max(len(cents) - 1, 1) if len(cents) else cents
    if shift_s < 0:
        rank = np.zeros(0)
    t_use = np.zeros(0) if shift_s < 0 else ((t_on + shift_s) % dur if shift_s else t_on)  # the control moves only the onset-derived structure
    order = np.argsort(t_use)
    t_use, rank = t_use[order], rank[order]
    if s["bright_pitch"] > 0:  # pitch from the take's brightness: a dark moment sinks, a bright one lifts, with no hum needed
        lb = np.log2(np.clip(ev["centroid_hz"], 150, 9000))
        b10, b90 = np.percentile(lb, [10, 90])
        bn = smooth(np.clip((lb - b10) / max(b90 - b10, 0.5), 0, 1), 60.0)
        lfh = lfh + (bn - 0.5) * s["bright_pitch"] / 12 * ln2
    if s["hit_pitch"] > 0 and len(t_use):  # pitch from the hits: each hit moves the chord to a place set by how bright it is, until the next
        hold = np.zeros(len(tf))
        for t, pos in zip(t_use, rank):
            hold[np.searchsorted(tf, t):] = pos - 0.5
        lfh = lfh + smooth(hold, 80.0) * s["hit_pitch"] / 12 * ln2

    drop = np.zeros(ng)
    boost = np.zeros(ng)
    pair_a = np.zeros(ng)
    hitpos = np.full(ng, 0.5)
    inj = np.zeros(n, np.float32)
    nseg = int(0.04 * SRI)
    ek = np.exp(-np.arange(nseg) / (0.008 * SRI))
    for t, pos in zip(t_use, rank):
        i0 = int(t * SRI)
        e1 = min(i0 + nseg, n)
        inj[i0:e1] += (x96[i0:e1] * ek[: e1 - i0]).astype(np.float32)
        g0 = int(t * CR)
        g1 = min(g0 + int(0.4 * CR), ng)
        k = np.arange(g1 - g0) / CR
        drop[g0:g1] = np.maximum(drop[g0:g1], (1 - pos) * s["hit_drop"] * np.exp(-k / 0.06))
        b = np.exp(-k / 0.1)
        upd = b > boost[g0:g1]
        idx = np.arange(g0, g1)[upd]
        boost[idx] = b[upd]
        pair_a[idx] = pos * (s["n"] - 1)
        hitpos[g0:] = pos
    cols = [
        grid_curve(tf, lfh, ng), grid_curve(tf, L, ng), grid_curve(tf, bright, ng), grid_curve(tf, breath, ng),
        drop, boost, pair_a, hitpos, grid_curve(tf, lfast, ng),
    ]
    return dict(ctrl=np.ascontiguousarray(np.vstack(cols)), inj=inj, key=(key_f, third), n_hits=len(t_on))


def exciter_bands(x96: np.ndarray, ev: dict, s: dict, seed: int) -> tuple[np.ndarray, np.ndarray]:
    n = len(x96)
    tf = ev["time_s"]
    t = np.arange(n) / SRI
    loud = smooth(ev["loudness_db"], 100.0)
    ref = np.percentile(ev["loudness_db"], 90)
    x = x96 * 10 ** (np.interp(t, tf, np.clip(0.6 * (ref - loud), -6, 24)) / 20)  # makeup so quiet takes still excite
    edges = [(80, 300), (300, 1000), (1000, 3500), (3500, 10000)]
    bands = np.zeros((4, n), np.float32)
    nb = np.zeros((4, n), np.float32)
    rng = np.random.default_rng(seed)
    env_sos = signal.butter(2, 40, "low", fs=SRI, output="sos")
    gate = np.ones(n)
    if s["exc"] == "hum":
        gate = np.interp(t, tf, smooth(ev["voiced_p"], 40.0))
    elif s["exc"] == "trans":
        rise = np.maximum(0, np.diff(ev["loudness_db"], prepend=ev["loudness_db"][0]))
        g = smooth(np.clip(rise / 4.0, 0, 1), 15.0)
        gate = 0.05 + np.interp(t, tf, g / max(g.max(), 1e-6))
    for b, (lo, hi) in enumerate(edges):
        sos = signal.butter(2, [lo, hi], "bandpass", fs=SRI, output="sos")
        xb = signal.sosfilt(sos, x)
        bands[b] = (xb * (gate * (0.15 if (s["exc"] == "hum" and b >= 2) else 1.0))).astype(np.float32)
        e = np.maximum(signal.sosfilt(env_sos, np.abs(xb)), 0)
        w = signal.sosfilt(sos, rng.standard_normal(n))
        w /= w.std() + 1e-12
        nb[b] = (w * e * 1.25 * (gate if s["exc"] != "noise" else 1.0)).astype(np.float32)
    return bands, nb


def topology_matrix(name: str, n: int) -> np.ndarray:
    c = np.zeros((n, n))
    for k in range(n):
        if name == "ring":
            c[k, (k - 1) % n] = 1
            c[k, (k + 1) % n] = 1
        elif name == "chain":
            if k > 0:
                c[k, k - 1] = 1
            if k < n - 1:
                c[k, k + 1] = 1
        elif name == "star":
            if k == 0:
                c[0, 1:] = 1
            else:
                c[k, 0] = 1
        elif name == "all":
            c[k, :] = 1
            c[k, k] = 0
        elif name == "twocluster":
            h = n // 2
            for j in range(n):
                if j != k:
                    c[k, j] = 1.0 if (j < h) == (k < h) else 0.15
        elif name == "cascade":
            if k > 0:
                c[k, k - 1] = 1
    return c / np.maximum(np.abs(c).sum(1, keepdims=True), 1e-9)


def ratio_list(s: dict, third: str, rng: np.random.Generator) -> np.ndarray:
    t = 1.2 if third == "minor" else 1.25
    r = np.array([{"t": t, "2t": 2 * t}[v] if isinstance(v, str) else v for v in RATIOS[s["ratios"]][: s["n"]]], float)
    if s["width"] != 1.0:
        r = np.exp(np.log(r) * s["width"])
    cents = rng.uniform(-1, 1, len(r)) * s["detune"]
    return np.sort(r * 2 ** (cents / 1200))


# ------------------------------------------------------------------- the net


@njit(cache=True)
def _nl(kind, u):
    if kind == 0:
        return math.tanh(u)
    if kind == 1:  # asymmetric diode, slope normalised to 1
        b = 0.45
        return (math.tanh(u + b) - math.tanh(b)) / (1.0 - math.tanh(b) ** 2)
    if kind == 2:  # wavefold
        return math.sin(u)
    return math.tanh(math.floor(u * 5.0 + 0.5) / 5.0)  # integer hold: a staircase, softly limited


@njit(cache=True)
def run_net(bands, nbands, inj, ctrl, ratios, nlk, band_map, C, par, out, gtrace, stat):
    n_s = bands.shape[1]
    N = ratios.shape[0]
    gstar = par[0]
    kp = par[1]
    s_lo = par[2]
    s_hi = par[3]
    d_lo = par[4]
    d_hi = par[5]
    coup = par[6]
    boostg = par[7]
    egain = par[8]
    hitg = par[9]
    stiff = par[10]
    n_ap = int(par[11])
    damp = par[12]
    noise_amt = par[13]
    force_noise = par[14]
    slew_ms = par[15]
    out_scale = par[16]
    knee = par[17]
    vca = par[18]
    buf = np.zeros((N, BUF))
    ds = np.full(N, 100.0)
    dt = np.full(N, 100.0)
    zap = np.zeros((N, 4))
    lpz = np.zeros(N)
    hpx = np.zeros(N)
    hpy = np.zeros(N)
    env = np.full(N, 0.01)
    yprev = np.zeros(N)
    cin = np.zeros(N)
    cl = np.full(N, 0.5)
    gl = np.ones(N)
    ggs = np.ones(N)
    wk = np.ones(N)
    drive = 2.0
    mix_n = 0.0
    slew = 1.0 / (slew_ms * 1e-3 * SRI)
    a_env = 1.0 / (0.05 * SRI)
    rhp = 1.0 - 2.0 * math.pi * 20.0 / SRI
    a_ap = -stiff
    pair_i = 0
    pair_j = 1
    bst = 0.0
    for n in range(n_s):
        if n % GRID == 0:
            g = n // GRID
            if g >= ctrl.shape[1]:
                g = ctrl.shape[1] - 1
            f0 = math.exp(ctrl[0, g]) * 2.0 ** (ctrl[4, g] / 12.0)
            L = ctrl[1, g]
            br = ctrl[2, g]
            mix_n = ctrl[3, g]
            bst = ctrl[5, g]
            pair_i = min(max(int(ctrl[6, g] + 0.5), 0), N - 1)
            pair_j = (pair_i + 1) % N
            hp_ = ctrl[7, g]
            lfa = ctrl[8, g]
            drive = d_lo + (d_hi - d_lo) * L
            s_set = (s_lo + (s_hi - s_lo) * L) / drive  # depth into the nonlinearity, so the setpoint is always reachable
            for k in range(N):
                f = min(max(f0 * ratios[k], 35.0), 6000.0)
                fc = min(max(br * damp * (1.0 + 0.1 * k), 8.0 * f), 20000.0)
                c = math.exp(-2.0 * math.pi * fc / SRI)
                cl[k] = c
                w = 2.0 * math.pi * f / SRI
                z1r = math.cos(w)
                z1i = -math.sin(w)
                dr = 1.0 - c * z1r  # one-pole lowpass (1-c)/(1-c z^-1)
                di = -c * z1i
                phase = -math.atan2(di, dr)
                mag = (1.0 - c) / math.sqrt(dr * dr + di * di)
                nr = a_ap + z1r  # allpass chain, unit magnitude
                dr2 = 1.0 + a_ap * z1r
                di2 = a_ap * z1i
                phase += n_ap * (math.atan2(z1i, nr) - math.atan2(di2, dr2))
                nr = 1.0 - z1r  # dc blocker (1 - z^-1)/(1 - r z^-1)
                ni = -z1i
                dr3 = 1.0 - rhp * z1r
                di3 = -rhp * z1i
                phase += math.atan2(ni, nr) - math.atan2(di3, dr3)
                mag *= math.sqrt(nr * nr + ni * ni) / math.sqrt(dr3 * dr3 + di3 * di3)
                dt[k] = min(max(SRI / f + phase / w, 5.0), BUF - 8.0)  # phase<0: filters add delay, so shorten the line
                err = (s_set - env[k]) / s_set
                gg = min(max(gstar + kp * err, 0.7), 1.45)
                ggs[k] = gg
                gl[k] = gg / max(mag, 0.5)  # gain is exact at the loop's own pitch
                x = k / max(N - 1, 1) - hp_
                wk[k] = math.exp(-x * x / 0.1)
            if g % 32 == 0:
                gi = g // 32
                if gi < gtrace.shape[1]:
                    for k in range(N):
                        gtrace[k, gi] = ggs[k]
        tot = 0.0
        for k in range(N):
            ds[k] += (dt[k] - ds[k]) * slew
            D = ds[k]
            i = int(D)
            a = D - i
            base = n - i
            x_m1 = buf[k, (base + 1) & MASK]
            x_0 = buf[k, base & MASK]
            x_1 = buf[k, (base - 1) & MASK]
            x_2 = buf[k, (base - 2) & MASK]
            v = (-a * (a - 1.0) * (a - 2.0) / 6.0) * x_m1 + ((a + 1.0) * (a - 1.0) * (a - 2.0) / 2.0) * x_0 \
                - ((a + 1.0) * a * (a - 2.0) / 2.0) * x_1 + ((a + 1.0) * a * (a - 1.0) / 6.0) * x_2
            for j in range(n_ap):
                y = a_ap * v + zap[k, j]
                zap[k, j] = v - a_ap * y
                v = y
            lpz[k] = (1.0 - cl[k]) * v + cl[k] * lpz[k]
            v = lpz[k]
            y = v - hpx[k] + rhp * hpy[k]
            hpx[k] = v
            hpy[k] = y
            e = 0.0
            m = 1.0 if force_noise > 0.5 else noise_amt * mix_n
            for b in range(4):
                if band_map[k] == b:
                    e += (1.0 - m) * bands[b, n] + m * nbands[b, n]
                if band_map[(k + 3) % N] == b:
                    e += 0.5 * ((1.0 - m) * bands[b, n] + m * nbands[b, n])
            s = y * gl[k] + cin[k] + egain * 0.25 * e + hitg * inj[n] * wk[k] * 0.25
            env[k] += (abs(s) - env[k]) * a_env
            yo = _nl(nlk[k], drive * s) / drive
            buf[k, n & MASK] = yo
            yprev[k] = yo
            tot += yo * (0.6 if k == 0 else 1.0)  # the sub-octave loop is felt more than it needs to be heard
        for k in range(N):
            acc = 0.0
            for j in range(N):
                acc += C[k, j] * yprev[j]
            cin[k] = coup * acc
        if bst > 0.001:
            cin[pair_i] += boostg * bst * yprev[pair_j]
            cin[pair_j] += boostg * bst * yprev[pair_i]
        o = tot * out_scale * ((1.0 - vca) + vca * lfa)
        stat[0] += 1.0
        if abs(o) < knee:
            stat[1] += 1.0
        else:
            o = math.copysign(knee + (1.0 - knee) * math.tanh((abs(o) - knee) / (1.0 - knee)), o)
        out[n] = o


_TAKE: dict = {}


def take_audio(wav: Path) -> tuple[np.ndarray, np.ndarray]:
    """The take at 48 kHz and at the oversampled rate, cached by content so a knob move does not redo it."""
    import render as R

    key = world_api.file_key(wav)
    if key not in _TAKE:
        sr, x = R.read_mono(wav)
        if sr != SR:
            x = signal.resample_poly(x, SR, sr)
        _TAKE.clear()
        _TAKE[key] = (x, signal.resample_poly(x, OVER, 1))
    return _TAKE[key]


def synth(wav: Path, s: dict, seed: int, shift_s: float = 0.0) -> dict:
    x, x96 = take_audio(wav)
    ev, on = evidence(wav)
    ctl = build_controls(ev, on, x96, s, shift_s, seed)
    bands, nb = exciter_bands(x96, ev, s, seed)
    ratios = ratio_list(s, ctl["key"][1], np.random.default_rng(seed + 77))
    N = len(ratios)
    par = np.array([
        s["gstar"], s["kp"], s["s_lo"], s["s_hi"], s["drive_lo"], s["drive_hi"], s["coupling"], s["boost"], s["egain"], s["hit_gain"],
        s["stiff"], s["n_ap"], s["damp"], s["noise_amt"], 1.0 if s["exc"] == "noise" else 0.0, 2.0,
        0.3 * s["drive_hi"] / (math.sqrt(N) * s["s_hi"]), 0.7, s["vca"],
    ])
    out = np.zeros(len(x96))
    gtrace = np.zeros((N, len(x96) // GRID // 32 + 2))
    stat = np.zeros(2)
    t0 = time.time()
    run_net(bands, nb, ctl["inj"], ctl["ctrl"], ratios, np.array(s["nl"][:N], np.int64), np.array(s["band_map"][:N], np.int64),
            topology_matrix(s["topology"], N), par, out, gtrace, stat)
    el = time.time() - t0
    sos = signal.butter(6, 9500, "low", fs=SRI, output="sos")  # roll off above 9 kHz, then down to 48 kHz
    y = np.nan_to_num(signal.sosfilt(sos, out)[::OVER])
    return dict(y=y, take=x, secs=el, keep=float(stat[1] / max(stat[0], 1)), gtrace=gtrace, key=ctl["key"], n_hits=ctl["n_hits"], N=N)


# ------------------------------------------------------------------ knobs

WEBS = tuple(NAMED)


def _k(id, label, help, lo, hi, default, **kw):
    return world_api.Knob(id=id, label=label, help=help, lo=lo, hi=hi, default=default, **kw)


KNOBS = (
    world_api.Knob(
        id="base", label="Web", kind="choice", choices=WEBS, default="pitched-choke",
        help="The starting character of the web. It sets everything the knobs below do not touch: how the strings are tuned, joined and pushed.",
    ),
    _k("howl", "Edge of howl", "Low: every note rings and dies away. High: the web holds a note on its own and snarls.", 0.88, 1.05, 0.93),
    _k("tone", "Dark to bright", "Low: muffled and woolly. High: glassy, with the top end ringing on.", 0.3, 3.0, 1.0),
    _k("metal", "Stiffness", "Low: a soft plucked-string tuning. High: the stiff, clanking tuning of struck metal.", 0.0, 0.95, 0.55),
    _k("grit", "Grit", "Low: clean and round. High: pushed hard until it folds, buzzes and spits.", 0.3, 2.5, 1.0),
    _k("width", "Chord width", "Low: the strings crowd into a tight cluster. High: they spread wide apart, from deep sub to high shimmer.", 0.5, 1.5, 1.0),
    _k("steer", "Brightness steers pitch", "Off: the chord stays where the hum puts it. Up: bright moments lift the whole chord and dull ones sink it, so even breath makes a melody (value is the span in semitones).", 0.0, 24.0, 0.0, unit="st"),
    _k("retune", "Hits retune the chord", "Off: the chord stays put. Up: each hit moves the chord to a new place, higher for bright hits and lower for dark ones, until the next hit (value is the span in semitones).", 0.0, 24.0, 0.0, unit="st"),
    _k("links", "Cross-talk", "Low: each string rings on its own. High: the strings feed one another and the whole web moves and howls as one.", 0.2, 2.5, 1.0),
)


def _starts() -> dict:
    out = {}
    for nm, s in NAMED.items():
        out[nm] = dict(base=nm, howl=s["gstar"], tone=1.0, metal=s["stiff"], grit=1.0, width=1.0, steer=0.0, retune=0.0, links=1.0)
    return out


SPEC = world_api.WorldSpec(
    id="loom", name="Feedback web",
    about="A web of ringing strings tuned to your hum and held right at the edge of howling, so the voice plucks, bows and chokes it.",
    knobs=KNOBS, starts=_starts(),
).tapered(tone="log", grit="log", links="log", steer="cube", retune="cube").nearby(width=0.25)  # Nearby scales from scan.py (docs/DECISIONS.md, "A knob must earn its place"); unlisted knobs move at 1


def settings_of(knobs, seed: int = 0) -> tuple[dict, int]:
    """The internal setting dict and random seed for a set of knob values. Seed 0 is the command line's seed for that web."""
    k = SPEC.check(knobs)
    s = dict(NAMED[k["base"]])
    s["gstar"] = k["howl"]
    s["damp"] = s["damp"] * k["tone"]
    s["stiff"] = k["metal"]
    s["drive_lo"] = s["drive_lo"] * k["grit"]
    s["drive_hi"] = s["drive_hi"] * k["grit"]
    s["coupling"] = s["coupling"] * k["links"]
    s["width"] = k["width"]
    s["bright_pitch"] = k["steer"]
    s["hit_pitch"] = k["retune"]
    return s, WEBS.index(k["base"]) + 1000 * int(seed)


def render_full(wav: Path, knobs, seed: int = 0, shift_s: float = 0.0) -> dict:
    s, iseed = settings_of(knobs, seed)
    return synth(Path(wav), s, iseed, shift_s)


def render(wav: Path, knobs, seed: int = 0) -> tuple[np.ndarray, int]:
    """The web on a prepared take, as world_api describes: mono float at 48 kHz, unlevelled. Seed 0 is the command line's render."""
    return render_full(wav, knobs, seed)["y"], SR


# ------------------------------------------------------------------ measures


def frames_env(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    f, t, Z = signal.stft(x, SR, nperseg=1024, noverlap=768)
    p = np.abs(Z) ** 2
    rms = 10 * np.log10(p.sum(0) + 1e-12)
    cent = (f[:, None] * p).sum(0) / (p.sum(0) + 1e-12)
    return rms, cent


def corr(a: np.ndarray, b: np.ndarray) -> float:
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    return float(np.corrcoef(a, b)[0, 1]) if a.std() > 1e-9 and b.std() > 1e-9 else 0.0


def hit_contrast(y: np.ndarray, t_on: np.ndarray) -> float:
    """Mean dB rise from the 60 to 10 ms before each real onset to the 0 to 40 ms after it."""
    e = np.sqrt(np.convolve(y**2, np.ones(96) / 96, "same")) + 1e-9
    out = []
    for t in t_on:
        i = int(t * SR)
        if 3000 < i < len(y) - 3000:
            out.append(20 * np.log10(e[i: i + 1920].max() / e[i - 2880: i - 480].mean()))
    return float(np.mean(out)) if out else 0.0


def job(args: tuple) -> dict:
    import render as R

    path, name, s, seed, shift, dest = args
    if isinstance(s, str):  # a named web: the same call the workbench makes
        r = render_full(Path(path), SPEC.start(s), 0, shift)
    else:
        r = synth(Path(path), s, seed, shift)
    y, gain = R.for_listening(r["y"].copy(), SR)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(dest, SR, y.astype(np.float32))
    f, p = signal.welch(y, SR, nperseg=4096)
    r_a, r_c = frames_env(y)
    t_a, t_c = frames_env(r["take"])
    t_on = evidence(Path(path))[1]["time_s"]
    gt = r["gtrace"]
    gt = gt[:, : max(1, int(len(r["y"]) * OVER / GRID / 32))]
    return dict(
        name=name, file=str(dest), excerpt=Path(path).stem, secs=r["secs"], dur=len(y) / SR, nan=int(np.isnan(y).sum()),
        peak=float(np.abs(y).max()), rms_db=float(20 * np.log10(np.sqrt(np.mean(y**2)) + 1e-12)),
        hf8=float(p[f >= 8000].sum() / p.sum()), bands=[float(p[(f >= lo) & (f < hi)].sum() / p.sum()) for lo, hi in ((0, 100), (100, 1000), (1000, 8000), (8000, 24001))], lufs=R.lufs(y, SR), keep=r["keep"],
        gmin=float(gt.min()), gmax=float(gt.max()), g_over1=float((gt > 1.0).mean()), gmean=float(gt.mean()),
        post_over=float((np.abs(y) > 0.7).mean()), corr_amp=corr(r_a, t_a), corr_cent=corr(r_c, t_c), contrast=hit_contrast(y, t_on), take_contrast=hit_contrast(r["take"], t_on),
        key=r["key"], n_hits=r["n_hits"], N=r["N"], shift=shift, silent=bool(np.abs(y).max() < 1e-3),
    )


def cut_long(src: Path, a: float, b: float, dest: Path) -> Path:
    import render as R

    sr, x = R.read_mono(src)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(dest, sr, x[int(a * sr): int(b * sr)].astype(np.float32))
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--quick", action="store_true", help="one excerpt, two settings, to check it runs")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-draws", action="store_true")
    a = ap.parse_args()
    t_start = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    PNG.mkdir(parents=True, exist_ok=True)
    excerpts = EXCERPTS[:1] if a.quick else EXCERPTS
    names = list(NAMED)[:2] if a.quick else list(NAMED)
    for stem, _ in excerpts:
        evidence(MATERIAL / f"{stem}.wav")  # fills the cache once, in the parent
    jobs = []
    for stem, kind in excerpts:
        wav = MATERIAL / f"{stem}.wav"
        for i, nm in enumerate(names):
            jobs.append((str(wav), nm, nm, i, 0.0, OUT / stem / f"{nm}.wav"))
        if not a.quick and not a.no_draws:
            for d in range(6):
                jobs.append((str(wav), f"draw{d + 1}", draw_setting(d), 50 + d, 0.0, OUT / stem / "draws" / f"draw{d + 1}.wav"))
    # shuffled-hit control: onset-derived structure shifted by a seeded amount, on one preset per excerpt
    ctrl_name = "metal-throat"
    if not a.quick:
        for k, (stem, kind) in enumerate(excerpts):
            wav = MATERIAL / f"{stem}.wav"
            shift = float(np.random.default_rng(900 + k).uniform(0.7, 2.3))
            jobs.append((str(wav), ctrl_name + "+shuffled", ctrl_name, names.index(ctrl_name), shift, OUT / stem / "controls" / f"{ctrl_name}-shuffled.wav"))
            jobs.append((str(wav), ctrl_name + "+no-onsets", ctrl_name, names.index(ctrl_name), -1.0, OUT / stem / "controls" / f"{ctrl_name}-no-onsets.wav"))
        long_src = cut_long(GOLDEN / "takedown1.wav", 20, 110, WORK / "loom-long" / "takedown1-20-110.wav")
        evidence(long_src)
        jobs.append((str(long_src), "bowed-wall-long", "bowed-wall", 1, 0.0, OUT / "long-takedown1-20-110-bowed-wall.wav"))
    print(f"{len(jobs)} renders", flush=True)
    res = []
    with ProcessPoolExecutor(a.workers) as ex:
        for r in ex.map(job, jobs):
            res.append(r)
            print(f"  {r['excerpt']:18s} {r['name']:22s} {r['secs']:5.1f}s render  peak {r['peak']:.3f}  hf8 {100 * r['hf8']:.2f}%  corr_amp {r['corr_amp']:+.2f}", flush=True)
    wall = time.time() - t_start
    report(res, wall, excerpts, a.quick)


def report(res: list[dict], wall: float, excerpts, quick: bool) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import diversity

    lines = []
    lines.append("# Loom: coupled feedback strings tuned and pushed by the voice\n")
    lines.append("Measured, not heard. Every number below comes from the renders; nothing here has been listened to.\n")
    lines.append("## Technique\n")
    lines.append(
        "A network of 4 to 8 digital waveguide loops (cubic-Lagrange fractional delay, one-pole damping that follows the take's brightness, an allpass chain for stiffness, and a per-loop nonlinearity from tanh, diode, wavefold and integer-hold) runs at 4x oversampling in numba, coupled through an NxN matrix (ring, chain, star, all, two-cluster, one-way cascade). "
        "Each loop's delay is sr/(f_hum x r_k): f_hum is the hum's voiced pitch (held when unvoiced, folded to 60-240 Hz, pulled toward the key of the hum's pitch-class histogram by an anchor amount), r_k comes from a ratio family (harmonic, just-intonation chord whose third follows the hum's major or minor lean, stiff string, stretched metal), and filter delays are subtracted analytically so the pitch is exact. "
        "A 50 ms gain servo pulls each loop's gain toward g* (0.90 plucked, 1.00 edge of howl, 1.03 bounded limit cycle) and a soft limiter caps the sum, so it cannot run away. "
        "The take drives it: its four bands excite four different loops, loudness sets drive and the gain setpoint, brightness sets damping, breathiness (low CPP) swaps the audio for noise built on the same band envelopes, and each onset injects the hit's own transient (8 ms decay) into the loops that match its brightness rank, bends the pitch down (more for dark hits) and couples one pair of loops hard for 100 ms.\n"
    )
    lines.append("## Files\n")
    lines.append("Each excerpt folder holds the six named settings, `draws/` (six seeded random draws over topology, nonlinearity, g*, ratios, excitation, size), and `controls/` (the shuffled-hit control). All WAVs are 48 kHz float32 at -16 LUFS via render.for_listening.\n")
    desc = {
        "glass-bell-lattice": "stretched-metal ratios, g* 0.975 (just under howl), transient-only excitation, ring coupling, bright damping",
        "bowed-wall": "harmonic ratios, g* 1.025 (limit cycle), hum-only excitation, all-to-all coupling, fold and diode, high drive",
        "pitched-choke": "stiff-string ratios with strong dispersion, g* 0.93, integer-hold and diode, one-way cascade, dark damping, big pitch drops on hits",
        "edge-howl-drone": "just-intonation chord, g* 1.00, slow glide anchored to the key, hum-only excitation, star coupling",
        "metal-throat": "stretched-metal ratios, 8 loops, g* 1.015, wavefold-heavy, two-cluster coupling, fast glide, raw take excitation",
        "tuned-noise-wall": "harmonic ratios, g* 1.03, noise-only excitation built on the take's band envelopes, chain coupling, hardest drive",
    }
    for nm, d in desc.items():
        lines.append(f"- `{nm}`: {d}")
    lines.append("- `long-takedown1-20-110-bowed-wall.wav`: 90 s of take 1 (20 to 110 s) through bowed-wall, to show how it evolves.\n")
    lines.append("## Per-render measurements\n")
    lines.append("secs = numba render time; hf8 = share of energy above 8 kHz; keep = share of samples below the limiter knee before limiting; g range = loop-gain trace (min..max, share of time above 1.0); corr = Pearson correlation of the render's frame level (amp) and spectral centroid (cent) with the take's.\n")
    lines.append("| excerpt | setting | secs | peak | rms dB | hf8 % | LUFS | keep % | g min..max | g>1 % | amp r | cent r |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in res:
        lines.append(
            f"| {r['excerpt']} | {r['name']} | {r['secs']:.1f} | {r['peak']:.3f} | {r['rms_db']:.1f} | {100 * r['hf8']:.2f} | {r['lufs']:.1f} | {100 * r['keep']:.2f} | "
            f"{r['gmin']:.2f}..{r['gmax']:.2f} | {100 * r['g_over1']:.0f} | {r['corr_amp']:+.2f} | {r['corr_cent']:+.2f} |"
        )
    lines.append("\nSpectral balance (share of energy below 100 Hz / 100 Hz-1 kHz / 1-8 kHz / above 8 kHz), mean over the renders of each setting:\n")
    for nm in list(NAMED) + ["draw"]:
        rs = [r for r in res if (r["name"].startswith("draw") if nm == "draw" else r["name"] == nm)]
        if rs:
            b = np.mean([r["bands"] for r in rs], 0) * 100
            lines.append(f"- {nm}: {b[0]:.0f} / {b[1]:.0f} / {b[2]:.0f} / {b[3]:.2f} %")
    bad = [r for r in res if r["nan"] or r["silent"] or r["peak"] > 0.98]
    lines.append(f"\nSanity: {len(res)} renders, {len(bad)} failing (NaN, silent or peak above 0.98). Total render time {sum(r['secs'] for r in res):.0f} s of CPU, wall clock {wall:.0f} s including analysis.\n")
    lines.append("## Shuffled-hit control\n")
    lines.append("Onset times moved by a seeded circular shift (0.7 to 2.3 s); the onset-derived structure (transient injection, pitch drops, pair coupling, hit-to-loop mapping) moves, the exciting audio and the evidence curves do not.\n")
    lines.append("| excerpt | amp r real | amp r shuffled | drop | amp r no onsets | drop | cent r real | cent r shuffled | drop | cent r no onsets | drop |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for stem, _ in excerpts:
        real = [r for r in res if r["excerpt"] == stem and r["name"] == "metal-throat"]
        sh = [r for r in res if r["excerpt"] == stem and r["name"].endswith("+shuffled")]
        no = [r for r in res if r["excerpt"] == stem and r["name"].endswith("+no-onsets")]
        if real and sh and no:
            R0, S, Z = real[0], sh[0], no[0]
            lines.append(f"| {stem} | {R0['corr_amp']:+.3f} | {S['corr_amp']:+.3f} | {R0['corr_amp'] - S['corr_amp']:+.3f} | {Z['corr_amp']:+.3f} | {R0['corr_amp'] - Z['corr_amp']:+.3f} | {R0['corr_cent']:+.3f} | {S['corr_cent']:+.3f} | {R0['corr_cent'] - S['corr_cent']:+.3f} | {Z['corr_cent']:+.3f} | {R0['corr_cent'] - Z['corr_cent']:+.3f} |")
    lines.append("")
    lines.append("Articulation at the take's real onsets: mean dB rise of the render's level from 60-10 ms before an onset to the peak in the 40 ms after it (higher = hits are articulated).\n")
    lines.append("| excerpt | take | metal-throat | shuffled | no onsets | bell | choke | bowed wall |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for stem, _ in excerpts:
        g = {r["name"]: r for r in res if r["excerpt"] == stem}
        if "metal-throat+shuffled" in g:
            lines.append(f"| {stem} | {g['metal-throat']['take_contrast']:.1f} | {g['metal-throat']['contrast']:.1f} | {g['metal-throat+shuffled']['contrast']:.1f} | {g['metal-throat+no-onsets']['contrast']:.1f} | {g['glass-bell-lattice']['contrast']:.1f} | {g['pitched-choke']['contrast']:.1f} | {g['bowed-wall']['contrast']:.1f} |")
    lines.append("")
    lines.append("## Do the settings really differ?\n")
    for stem, kind in excerpts:
        wavs = [Path(r["file"]) for r in res if r["excerpt"] == stem and "+" not in r["name"]]
        if len(wavs) < 3:
            continue
        t, m = diversity.distances(wavs)
        d = diversity.combine(t, m)
        iu = np.triu_indices(len(d), 1)
        named = [i for i, w in enumerate(wavs) if w.parent.name == stem]
        nn = [(wavs[i].stem, wavs[int(np.argsort(d[i])[1])].stem, float(np.sort(d[i])[1])) for i in range(len(wavs))]
        lines.append(f"**{stem} ({kind})**: {len(wavs)} renders, mean pair distance {d[iu].mean():.2f} (median pair = 1.0), min {d[iu].min():.2f}, max {d[iu].max():.2f}. Nearest-neighbour distances: " + ", ".join(f"{a}->{b} {v:.2f}" for a, b, v in nn) + "\n")
    lines.append("Distance is the repo's diversity.py (MFCC Gaussian KL plus fluctuation patterns, each divided by the pool median). No Prepared or Formula renders of these four excerpts exist on disk, so there is no cross-palette comparison.\n")
    # spectrograms: one render per named setting, rotating the excerpt
    for i, nm in enumerate(NAMED):
        stem = excerpts[i % len(excerpts)][0]
        p = [r for r in res if r["excerpt"] == stem and r["name"] == nm]
        if not p:
            continue
        sr, y = wavfile.read(p[0]["file"])
        f, t, Z = signal.stft(y, sr, nperseg=2048, noverlap=1536)
        plt.figure(figsize=(11, 4))
        plt.pcolormesh(t, f, 20 * np.log10(np.abs(Z) + 1e-7), vmin=-110, vmax=-30, shading="auto")
        plt.yscale("symlog", linthresh=500)
        plt.ylim(0, 20000)
        plt.title(f"{nm} on {stem}")
        plt.colorbar(label="dB")
        plt.tight_layout()
        plt.savefig(PNG / f"{nm}-{stem}.png", dpi=80)
        plt.close()
    (OUT / "notes.md").write_text("\n".join(lines) + "\n")
    print(f"wrote {OUT / 'notes.md'}  (wall {wall:.0f}s)")


if __name__ == "__main__":
    main()
