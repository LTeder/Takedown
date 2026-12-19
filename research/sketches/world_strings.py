"""Breath-bowed string garden: the hum plays a coupled, snarling string instrument.

A sound world (physical modelling, not a palette). The performance is the force:
the hum's pitch sets the string length sample by sample (no note quantisation),
loudness and the take's own audio envelope bow the strings, the breath rasp in
the raw audio roughens the stick-slip, and onset candidates strike the strings
with the actual first 20 ms of the mouth sound. Strings sit on obstacles
(bolt, coin, rubber, a sitar-style grazing bridge) and share one bridge, so a
bank of sympathetic strings tuned to what the hum implies rings along.

Run:  cd research && uv run python sketches/world_strings.py
      (add `quick` for a short stability check of every setting)
Measured, not heard.
"""

from __future__ import annotations

import math
import multiprocessing as mp
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from numba import njit
from scipy import ndimage, signal
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import precheck  # noqa: E402
import render as rnd  # noqa: E402
import world_api  # noqa: E402
from world_api import Knob, WorldSpec  # noqa: E402

ROOT = HERE.parent.parent
BIN = ROOT / "target" / "release" / "takedown"
MAT = ROOT / "research" / "out" / "sketches" / "worlds" / "_material"
OUT = ROOT / "research" / "out" / "sketches" / "worlds" / "strings"
SCRATCH = OUT / "_work"
PNG = OUT / "_png"
GOLD = ROOT / "research" / "data" / "golden"

SR = 48000
OVER = 4
FS = OVER * SR  # the strings run at four times the output rate, so the collisions alias less
FRAME_HZ = 200
NM, NSYM = 4, 12
NS = NM + NSYM

# per-string parameter columns
P_TYPE, P_RATIO, P_POS, P_G, P_FC0, P_FCS, P_AD, P_OBK, P_OBGAP, P_OBE, P_OBPOS, P_EXCG, P_BW, P_SLIDE = range(14)
NP = 14
# scalar columns
S_GB, S_V0, S_PM, S_CB, S_TM = range(5)
# control columns (frame rate)
C_PM, C_REF, C_DEV, C_E, C_BR, C_BREATH, C_VOICED, C_WB, C_WR, C_WP = range(10)
NC = 10

OBST = {  # gap, stiffness, restitution, position from the bridge (fraction)
    "none": (0.0, 0.0, 0.0, 0.5),
    "bolt": (0.05, 70.0, 0.85, 0.31),
    "coin": (0.028, 30.0, 0.55, 0.23),
    "rubber": (0.022, 9.0, 0.05, 0.4),
    "jawari": (0.006, 45.0, 0.3, 0.03),
}


# ------------------------------------------------------------------ kernel


@njit(cache=True, inline="always")
def lag(buf, w, d, mask):
    """4-point Lagrange read d samples back (d >= 2)."""
    di = int(d)
    base = di - 1
    u = d - base
    c0 = -(u - 1.0) * (u - 2.0) * (u - 3.0) / 6.0
    c1 = u * (u - 2.0) * (u - 3.0) / 2.0
    c2 = -u * (u - 1.0) * (u - 3.0) / 2.0
    c3 = u * (u - 1.0) * (u - 2.0) / 6.0
    return (c0 * buf[(w - base) & mask] + c1 * buf[(w - base - 1) & mask]
            + c2 * buf[(w - base - 2) & mask] + c3 * buf[(w - base - 3) & mask])


@njit(cache=True, inline="always")
def rd_lin(buf, w, d, mask):
    di = int(d)
    fr = d - di
    return buf[(w - di) & mask] * (1.0 - fr) + buf[(w - di - 1) & mask] * fr


@njit(cache=True, inline="always")
def add_at(buf, w, d, val, mask):
    di = int(d)
    fr = d - di
    buf[(w - di) & mask] += val * (1.0 - fr)
    buf[(w - di - 1) & mask] += val * fr


@njit(cache=True)
def string_kernel(vbow, exc, C, P, S, fs):
    n_out = vbow.shape[0]
    NB = 16384
    mask = NB - 1
    bufR = np.zeros((NS, NB))
    bufL = np.zeros((NS, NB))
    lp = np.zeros(NS)
    ax1 = np.zeros((NS, 2))
    ay1 = np.zeros((NS, 2))
    yo = np.zeros(NS)
    dl = np.full(NS, 100.0)
    coef = np.zeros(NS)
    om = np.zeros(NS)
    arrR = np.zeros(NS)
    arrL = np.zeros(NS)
    cc = np.zeros(NC)
    out = np.zeros((2, n_out))
    vbs = 0.0
    vm = 0.0
    vsy = 0.0
    lpv = 0.0
    nf = C.shape[0]
    twopi = 2.0 * math.pi
    gb = S[S_GB]
    v0 = S[S_V0]
    pm_scale = S[S_PM]
    cb = S[S_CB]
    tm = S[S_TM]
    for n in range(n_out):
        w = n & mask
        fi = n * (200.0 / fs)
        i0 = int(fi)
        fr = fi - i0
        if i0 >= nf:
            i0 = nf - 1
        i1 = i0 + 1
        if i1 >= nf:
            i1 = nf - 1
        for k in range(NC):
            cc[k] = C[i0, k] * (1.0 - fr) + C[i1, k] * fr
        e = cc[C_E]
        br = cc[C_BR]
        tens = 1.0 - tm * e * e
        lpv += 0.004 * (vbow[n] - lpv)
        mouth_noise = vbow[n] - lpv  # the breath rasp riding on the mouth pressure
        refresh = (n & 15) == 0
        # ---- read arrivals and refresh line lengths
        for i in range(NS):
            t = int(P[i, P_TYPE])
            if refresh:
                if t == 3:
                    f = cc[C_REF] * P[i, P_RATIO] * 2.0 ** (cc[C_DEV] * P[i, P_SLIDE] / 12.0)
                else:
                    f = cc[C_PM] * P[i, P_RATIO] * tens
                fc = P[i, P_FC0] * 2.0 ** (P[i, P_FCS] * br)
                if fc > 0.45 * fs:
                    fc = 0.45 * fs
                coef[i] = math.exp(-twopi * fc / fs)
                if f < 20.0:
                    f = 20.0
                w0 = twopi * f / fs
                if w0 > 2.8:
                    w0 = 2.8
                om[i] = w0
                a = coef[i]
                pd_lp = math.atan2(a * math.sin(w0), 1.0 - a * math.cos(w0)) / w0
                ad = P[i, P_AD]
                num = math.atan2(-math.sin(w0), ad + math.cos(w0))
                den = math.atan2(-ad * math.sin(w0), 1.0 + ad * math.cos(w0))
                pd_ap = -(num - den) / w0
                while pd_ap < -0.5:
                    pd_ap += twopi / w0
                T = fs / f
                if t == 1:
                    T = fs / (2.0 * f)
                d = (T - pd_lp - 2.0 * pd_ap) * 0.5
                if d < 3.0:
                    d = 3.0
                if d > NB - 8.0:
                    d = NB - 8.0
                dl[i] = d
            arrR[i] = lag(bufR[i], w, dl[i], mask)
            arrL[i] = lag(bufL[i], w, dl[i], mask)
        sumA = 0.0
        sumM = 0.0
        for i in range(NS):
            sumA += arrR[i] * P[i, P_BW]
            if i < NM:
                sumM += arrR[i]
        vbs += 0.35 * (sumA - vbs)
        vm += 0.35 * (sumM - vm)
        vsy += 0.35 * ((sumA - sumM) - vsy)
        # ---- nut and bridge ends
        for i in range(NS):
            t = int(P[i, P_TYPE])
            a = coef[i]
            lp[i] = (1.0 - a) * arrL[i] + a * lp[i]
            y = lp[i]
            ad = P[i, P_AD]
            for s in range(2):
                yy = ad * y + ax1[i, s] - ad * ay1[i, s]
                ax1[i, s] = y
                ay1[i, s] = yy
                y = yy
            y *= P[i, P_G]
            if t == 1:
                pm = pm_scale * cc[C_WR] * e * (1.0 + 2.5 * mouth_noise * (0.3 + cc[C_BREATH]))
                pdf = y - pm
                slope = 0.3 * (0.5 + br)
                rho = 0.7 - slope * pdf
                if rho > 1.0:
                    rho = 1.0
                if rho < -1.0:
                    rho = -1.0
                nut = pm + pdf * rho
            else:
                nut = -y
            if nut > 6.0:
                nut = 6.0
            elif nut < -6.0:
                nut = -6.0
            if nut != nut:
                nut = 0.0
            bufR[i, w] = nut
            nl = -arrR[i] + cb * vbs
            if nl > 6.0:
                nl = 6.0
            elif nl < -6.0:
                nl = -6.0
            if nl != nl:
                nl = 0.0
            bufL[i, w] = nl
        # ---- mouth injections (after the writes, at positions along the lines)
        exn = exc[n]
        for i in range(NM):
            t = int(P[i, P_TYPE])
            d = dl[i]
            beta = P[i, P_POS]
            if t == 0:
                wb = cc[C_WB]
                if wb > 1e-4:
                    kR = (1.0 - beta) * d
                    kL = beta * d
                    if kL < 1.0:
                        kL = 1.0
                    vs = rd_lin(bufR[i], w, kR, mask) + rd_lin(bufL[i], w, kL, mask)
                    vr = vbow[n] - vs
                    z = vr / v0
                    mu = z * math.exp(-0.5 * z * z + 0.5)
                    dlt = gb * wb * mu * v0
                    lim = 0.5 * abs(vr)
                    if dlt > lim:
                        dlt = lim
                    elif dlt < -lim:
                        dlt = -lim
                    add_at(bufR[i], w, kR, dlt, mask)
                    add_at(bufL[i], w, kL, dlt, mask)
            if exn != 0.0 and P[i, P_EXCG] > 0.0:
                g = exn * P[i, P_EXCG] * (0.25 + cc[C_WP])
                kR = (1.0 - 0.18 - 0.1 * i) * d
                kL = (0.18 + 0.1 * i) * d
                add_at(bufR[i], w, kR, g, mask)
                add_at(bufL[i], w, kL, g, mask)
        # ---- obstacles
        for i in range(NS):
            K = P[i, P_OBK]
            if K > 0.0:
                d = dl[i]
                op = P[i, P_OBPOS]
                kR = (1.0 - op) * d
                kL = op * d
                if kL < 1.0:
                    kL = 1.0
                v = rd_lin(bufR[i], w, kR, mask) + rd_lin(bufL[i], w, kL, mask)
                wn = om[i]
                yo[i] = yo[i] * (1.0 - 0.1 * wn) + v * wn
                gap = P[i, P_OBGAP] * (1.0 - 0.55 * cc[C_BREATH])
                ya = abs(yo[i])
                pen = ya - gap
                if pen > 0.0:
                    sg = 1.0 if yo[i] > 0.0 else -1.0
                    vs = v * sg
                    if vs > 0.0:
                        F = K * pen * math.sqrt(pen) * 4.0 + 0.5 * vs
                        lim = (1.0 + P[i, P_OBE]) * vs * 0.5
                        if F > lim:
                            F = lim
                        dlt = -F * sg
                        add_at(bufR[i], w, kR, dlt, mask)
                        add_at(bufL[i], w, kL, dlt, mask)
        out[0, n] = vm
        out[1, n] = vsy
    return out


# ------------------------------------------------------------ the control side


def hp_biquad(fc: float, fs: float):
    w = 2 * math.pi * fc / fs
    al = math.sin(w) / (2 * 0.707)
    c = math.cos(w)
    b = np.array([(1 + c) / 2, -(1 + c), (1 + c) / 2])
    a = np.array([1 + al, -2 * c, 1 - al])
    return b / a[0], a / a[0]


def onepole(v, tau, rate):
    a = math.exp(-1 / (rate * tau))
    return signal.lfilter([1 - a], [1, -a], v)


@dataclass
class Controls:
    exc: np.ndarray
    vbow: np.ndarray
    p_log2: np.ndarray  # tracked pitch, log2 Hz per frame, before any mapping
    drone: float
    e: np.ndarray
    br: np.ndarray
    breath: np.ndarray
    voiced: np.ndarray
    dur: float
    info: dict


def prepare(wav: Path) -> Controls:
    sr, x = rnd.read_mono(wav)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    fr, picked = world_api.analysis(wav)
    g = math.gcd(FS, sr)
    xf = signal.resample_poly(x, FS // g, sr // g)
    xf = xf / (np.percentile(np.abs(xf), 99.5) + 1e-9)
    nfr = len(fr)
    loud = fr["loudness_db"]
    lo, hi = np.percentile(loud, 5), np.percentile(loud, 98)
    e = np.clip((loud - lo) / max(hi - lo, 6.0), 0, 1)
    cent = np.clip(np.nan_to_num(fr["centroid_hz"], nan=200.0), 200, 8000)  # frames with no sound have no centroid
    br = np.clip((np.log2(cent) - np.log2(300)) / (np.log2(6000) - np.log2(300)), 0, 1)
    cpp = np.array(fr["cpp_db"], dtype=float)
    good = np.isfinite(cpp)
    cpp[~good] = cpp[good].min() if good.any() else 0.0  # silent frames count as least breathy
    c10, c90 = np.percentile(cpp, 10), np.percentile(cpp, 90)
    breath = 1.0 - np.clip((cpp - c10) / max(c90 - c10, 1.0), 0, 1)
    br = onepole(br, 0.03, FRAME_HZ)
    breath = onepole(breath, 0.08, FRAME_HZ)
    e = onepole(e, 0.012, FRAME_HZ)
    # pitch: voiced f0 where trusted, a slow glide to the drone elsewhere
    f0 = fr["f0_hz"]
    vp = fr["voiced_p"]
    voiced = (vp > 0.5) & (f0 > 50) & (f0 < 900)
    voiced = ndimage.binary_opening(voiced, structure=np.ones(3))
    lf = np.log2(np.maximum(f0, 1.0))
    drone = float(np.median(lf[voiced])) if voiced.sum() > 10 else math.log2(110.0)
    drone = float(np.clip(drone, math.log2(65), math.log2(260)))
    lfm = ndimage.median_filter(np.where(voiced, lf, drone), size=5)
    p = np.zeros(nfr)
    cur = drone
    a_gl = 1 - math.exp(-1 / (FRAME_HZ * 1.6))
    a_tr = 1 - math.exp(-1 / (FRAME_HZ * 0.012))
    for i in range(nfr):
        cur += (a_tr if voiced[i] else a_gl) * ((lfm[i] if voiced[i] else drone) - cur)
        p[i] = cur
    # bow velocity at the audio rate: the take's own envelope plus its rasp
    env = onepole(np.abs(xf), 1 / (2 * math.pi * 30), FS)
    env = np.minimum(env / (np.percentile(env, 95) + 1e-9), 1.6)
    b, a = hp_biquad(1500, FS)
    rasp = signal.lfilter(b, a, xf)
    rasp = rasp / (np.percentile(np.abs(rasp), 99) + 1e-9)
    n = len(xf)
    tt = np.arange(n) / FS
    ft = np.arange(nfr) / FRAME_HZ
    gate = np.interp(tt, ft, np.clip((e - 0.05) / 0.25, 0, 1) ** 1.2)
    br_s = np.interp(tt, ft, breath)
    vbow = gate * (env + 0.2 * (0.4 + 1.6 * br_s) * rasp)
    # strikes: the first 20 ms of the actual mouth sound after each onset candidate
    exc = np.zeros(n)
    bh, ah = hp_biquad(600, FS)
    xh = signal.lfilter(bh, ah, xf)
    L = int(0.020 * FS)
    win = np.exp(-np.arange(L) / (0.006 * FS)) * np.minimum(1.0, np.arange(L) / (0.0008 * FS))
    for row in np.atleast_1d(picked):
        s = int(row["sample"] * FS / sr)
        if s + L >= n:
            continue
        seg = xh[s : s + L] * win
        pk = np.max(np.abs(seg)) + 1e-9
        amp = float(np.clip(row["rise_db"] / 30.0, 0.35, 1.0))
        exc[s : s + L] += seg / pk * amp
    info = {"voiced_share": float(voiced.mean()), "drone_hz": 2 ** drone, "onsets": int(np.atleast_1d(picked).size), "secs": n / FS}
    return Controls(exc, vbow, p, drone, e, br, breath, voiced.astype(float), n / FS, info)


def trim(c: Controls, secs: float) -> Controls:
    n, nf = int(secs * FS), int(secs * FRAME_HZ)
    return Controls(c.exc[:n], c.vbow[:n], c.p_log2[:nf], c.drone, c.e[:nf], c.br[:nf], c.breath[:nf], c.voiced[:nf], secs, c.info)


# ---------------------------------------------------------------- the settings


@dataclass
class Setting:
    name: str
    blurb: str
    types: tuple = (0, 0, 1, 2)
    ratios: tuple = (1.0, 1.0035, 1.0, 1.0)
    w: tuple = (1.0, 0.2, 0.6)  # bow, reed, strike weights
    obst: tuple = ("none", "none", "none", "none")
    B: float = 0.003
    tuning: str = "harmonic"
    melody: float = 1.0  # how much of his melody the strings follow (1 = all, 0.5 = half the intervals, -1 = upside down)
    octave: float = 0.0  # register shift, in octaves
    tm: float = 0.012
    gb: float = 0.8
    pm: float = 0.5
    cb: float = 0.035
    loss: float = 0.9988
    sym_gain: float = 1.0
    sym_mix: float = 2.0
    body: float = 0.35
    strike: float = 1.0
    vgain: float = 0.11
    bright: float = 1.0  # damper brightness scale
    buzz: float = 0.0  # extra obstacle rattle


SETTINGS = {
    "cello": Setting(
        "cello-at-the-edge", "a bowed cello that scrapes when he breathes harder, a rubber strip and a coin under the strings",
        w=(1.0, 0.15, 0.4), obst=("rubber", "none", "none", "coin"), B=0.002, tuning="harmonic", tm=0.012, gb=1.0),
    "reed": Setting(
        "reed-pipe-choir", "blown reed tubes in a chorus (odd harmonics) with a halo of stacked fifths",
        types=(1, 1, 1, 2), ratios=(1.0, 1.0045, 0.5, 1.0), w=(0.2, 1.0, 0.4), obst=("none", "none", "none", "rubber"),
        B=0.0, tuning="fifths", tm=0.004, pm=2.0, loss=0.9990, sym_mix=1.0),
    "sitar": Setting(
        "sitar-buzz-half-scale", "a buzzing jawari wire; his melodies squeezed to half their intervals so they go microtonal",
        w=(0.7, 0.0, 1.0), obst=("jawari", "jawari", "none", "bolt"), B=0.008, tuning="quartal", melody=0.5, tm=0.01,
        gb=0.8, loss=0.9990, strike=1.4),
    "bass": Setting(
        "giant-bass-wire", "an unplayable string a metre too long, an octave down, bell-stiff, a bolt rattling against it",
        ratios=(1.0, 1.003, 1.0, 0.5), w=(1.0, 0.0, 0.8), obst=("bolt", "none", "none", "coin"), B=0.04,
        tuning="stretched", octave=-1.0, tm=0.04, gb=1.1, loss=0.9993, sym_gain=1.3),
    "prepared": Setting(
        "prepared-wire-inverted", "a struck prepared wire with his contour turned upside down: up where he went down",
        types=(2, 2, 0, 2), ratios=(1.0, 2.0, 1.0, 1.5), w=(0.5, 0.0, 1.0), obst=("coin", "rubber", "bolt", "coin"),
        B=0.02, tuning="fifths", melody=-1.0, tm=0.02, loss=0.9986, strike=1.6),
}

NAMES = {k: v.name for k, v in SETTINGS.items()}
KEYS = {v: k for k, v in NAMES.items()}


def sym_ratios(kind: str) -> np.ndarray:
    if kind == "harmonic":
        r = np.arange(1, 13) / 2.0
    elif kind == "fifths":
        r = np.array(sorted((1.5 ** k) / 2 ** math.floor(math.log2(1.5 ** k)) * 0.5 for k in range(-2, 10)))
    elif kind == "quartal":
        r = np.array(sorted(((4 / 3) ** k) / 2 ** math.floor(math.log2((4 / 3) ** k)) * 0.5 for k in range(-2, 10)))
    else:  # stretched: a stiff string's partials
        k = np.arange(1, 13)
        r = 0.5 * k * np.sqrt(1 + 0.03 * k * k)
    return np.clip(r, 0.4, 7.0)


def build_params(s: Setting, seed: int):
    rng = np.random.default_rng(seed)
    P = np.zeros((NS, NP))
    P[:, P_G] = s.loss
    P[:, P_BW] = 1.0
    ad = -min(0.6, s.B * 15.0)
    for i in range(NM):
        P[i, P_TYPE] = s.types[i]
        P[i, P_RATIO] = s.ratios[i]
        P[i, P_POS] = (0.12, 0.17, 0.0, 0.1)[i]
        P[i, P_FC0] = 1600.0 * s.bright
        P[i, P_FCS] = 2.6
        P[i, P_AD] = ad
        P[i, P_EXCG] = (0.35, 0.3, 0.0, 1.0)[i] * s.strike
        gap, K, E, pos = OBST[s.obst[i]]
        if s.buzz > 0.0:
            if K > 0.0:
                K, gap = K * (1.0 + 2.0 * s.buzz), gap * (1.0 - 0.5 * s.buzz)
            else:
                K, gap, E, pos = 40.0 * s.buzz, 0.012, 0.3, 0.05
        P[i, P_OBK], P[i, P_OBGAP], P[i, P_OBE], P[i, P_OBPOS] = K, gap, E, pos
    rat = sym_ratios(s.tuning)
    for j in range(NSYM):
        i = NM + j
        P[i, P_TYPE] = 3
        P[i, P_RATIO] = rat[j]
        P[i, P_G] = 0.9996
        P[i, P_FC0] = 1100.0 * s.bright
        P[i, P_FCS] = 1.4
        P[i, P_AD] = ad
        P[i, P_BW] = 0.55 * s.sym_gain
        P[i, P_SLIDE] = rng.uniform(0.35, 1.0) * rng.choice([-1, 1], p=[0.25, 0.75])
    S = np.array([s.gb, 0.03, s.pm, s.cb, s.tm])
    return P, S


def build_ctrl(s: Setting, ctl: Controls) -> np.ndarray:
    d, p = ctl.drone, ctl.p_log2
    if s.melody == 1.0:
        m = p
    elif s.melody == -1.0:
        m = 2 * d - p
    else:
        m = d + s.melody * (p - d)
    m = m + s.octave
    m = np.clip(m, math.log2(32), math.log2(900))
    n = len(m)
    win = min(401, n - (1 - n % 2))
    med = ndimage.median_filter(m, size=win, mode="nearest")
    ref = 2 ** onepole(med, 0.5, FRAME_HZ)
    dev = onepole((m - med) * 12.0, 0.3, FRAME_HZ)
    C = np.zeros((n, NC))
    C[:, C_PM] = 2 ** m
    C[:, C_REF] = np.clip(ref, 40, 400)
    C[:, C_DEV] = np.clip(dev, -9, 9)
    e, br, brt = ctl.e, ctl.br, ctl.breath
    C[:, C_E], C[:, C_BR], C[:, C_BREATH], C[:, C_VOICED] = e, br, brt, ctl.voiced
    wb, wr, wp = s.w
    C[:, C_WB] = wb * (0.3 + 0.7 * e) * (1.0 - 0.3 * brt)
    C[:, C_WR] = wr * (0.45 + 0.55 * e) * (1.0 - 0.5 * brt)
    C[:, C_WP] = wp
    return C


def body_filter(y: np.ndarray, gain: float) -> np.ndarray:
    """Four wooden-body resonances, mixed in parallel."""
    out = np.zeros_like(y)
    for f, q, g in ((95, 6.0, 0.7), (290, 7.0, 1.0), (520, 8.0, 0.8), (1180, 9.0, 0.5)):
        w0 = 2 * math.pi * f / FS
        al = math.sin(w0) / (2 * q)
        b = np.array([al, 0, -al])
        a = np.array([1 + al, -2 * math.cos(w0), 1 - al])
        out += g * signal.lfilter(b / a[0], a / a[0], y)
    return y + gain * out


# ------------------------------------------------------------------- rendering


SPEC = WorldSpec(
    id="strings",
    name="Strings",
    about="Sixteen strings, four played and twelve ringing in sympathy, bowed by your hum, struck by your hits and buzzing against bolts and coins.",
    knobs=(
        Knob("base", "Instrument", "Which instrument the strings are; the other knobs reshape it.", kind="choice",
             choices=tuple(NAMES[k] for k in ("cello", "reed", "sitar", "bass", "prepared")), default="cello-at-the-edge"),
        Knob("bow", "Bow", "How hard your hum drives the strings. Low is mostly hit and left to ring; high is a forced, rough bow.",
             lo=0.15, hi=2.5, default=1.0),
        Knob("strike", "Hits", "How loudly your mouth hits strike the strings. Zero leaves only the hum.", lo=0.0, hi=3.0, default=1.0),
        Knob("halo", "Sympathy", "How much the idle strings ring along. Low is dry and close; high is a wash of resonance.",
             lo=0.0, hi=3.0, default=1.0),
        Knob("reed", "Breath tone", "How much a blown, reedy voice joins the strings. Zero is strings only.", lo=0.0, hi=1.5, default=0.15),
        Knob("bright", "Brightness", "How bright the strings sound. Low is a muffled, woody tone; high is wiry and glassy.",
             lo=0.3, hi=3.0, default=1.0),
        Knob("buzz", "Buzz", "Extra rattle: bolts and coins pressed against the strings. Zero adds none beyond the instrument's own.",
             lo=0.0, hi=1.0, default=0.0),
        Knob("melody", "Melody size", "How far the strings follow your melody. Half squeezes it microtonal; below zero turns it upside down.",
             lo=-1.0, hi=2.0, default=1.0),
        Knob("octave", "Register", "Shifts every string up or down, in octaves. Low is a huge slack wire.", lo=-1.5, hi=1.0, default=0.0, unit="oct"),
    ),
    starts={
        NAMES[k]: {"base": NAMES[k], "bow": 1.0, "strike": 1.0, "halo": 1.0, "reed": SETTINGS[k].w[1], "bright": 1.0, "buzz": 0.0,
                   "melody": SETTINGS[k].melody, "octave": SETTINGS[k].octave}
        for k in SETTINGS
    },
).tapered(bow="log", bright="log").nearby(bow=2.0, halo=4.0, reed=1.5, melody=0.65, octave=0.62)  # Nearby scales from scan.py (docs/DECISIONS.md, "A knob must earn its place"); unlisted knobs move at 1


SEED_BASE = 7  # the command line's seed; render seed 0 is this one


def knob_setting(knobs) -> Setting:
    """The named setting under the knobs: the base supplies everything the knobs do not."""
    s = SETTINGS[KEYS[knobs["base"]]]
    return replace(
        s, w=(s.w[0] * knobs["bow"], knobs["reed"], s.w[2] * knobs["strike"]), strike=s.strike * knobs["strike"],
        sym_mix=s.sym_mix * knobs["halo"], bright=knobs["bright"],
        buzz=knobs["buzz"], melody=knobs["melody"], octave=knobs["octave"])


def render_core(ctl: Controls, s: Setting, seed) -> tuple[np.ndarray, float]:
    P, S = build_params(s, seed)
    C = build_ctrl(s, ctl)
    both = string_kernel(ctl.vbow * s.vgain, ctl.exc, C, P, S, float(FS))
    bh_, ah_ = hp_biquad(25, FS)
    both = signal.lfilter(bh_, ah_, both, axis=1)
    sym_db = 20 * np.log10((np.std(both[1]) + 1e-12) / (np.std(both[0]) + 1e-12))
    y = both[0] + s.sym_mix * both[1]
    sd = np.std(y) + 1e-12
    slap = body_filter(ctl.exc, 1.0) * sd * 0.5 * (1.0 if s.w[2] > 0.5 else 0.3) * s.strike
    y = y + slap
    sd = np.std(y) + 1e-12
    y = np.tanh(y / (4 * sd)) * 4 * sd  # soft limiter closes the chain
    y = body_filter(y, s.body)
    return signal.resample_poly(y, 1, OVER), float(sym_db)


_CONTROLS: dict[str, Controls] = {}
LAST_SYM_DB = [0.0]  # the sympathetic bank's level in the latest render, for the notes


def controls(wav: Path) -> Controls:
    """The take's controls, prepared once per process per file content."""
    k = world_api.file_key(wav)
    if k not in _CONTROLS:
        if len(_CONTROLS) >= 4:
            _CONTROLS.pop(next(iter(_CONTROLS)))
        _CONTROLS[k] = prepare(wav)
    return _CONTROLS[k]


def render(wav: Path, knobs: Mapping[str, float | str], seed: int = 0) -> tuple[np.ndarray, int]:
    """The strings play the take: unlevelled mono audio at 48 kHz. Seed 0 is the command line's draw of the sympathetic strings."""
    k = SPEC.check(knobs)
    rs = SEED_BASE + seed if isinstance(seed, int) else list(seed)
    y, LAST_SYM_DB[0] = render_core(controls(wav), knob_setting(k), rs)
    return y, SR


def render_job(job):
    key, ex_name, wav = job
    t = time.time()
    y, _ = render(wav, SPEC.start(NAMES[key]), 0)  # every render the command line writes goes through render()
    return key, ex_name, y, time.time() - t, LAST_SYM_DB[0]


def spectral_share(y: np.ndarray, sr: int) -> float:
    f, p = signal.welch(y, sr, nperseg=4096)
    return float(p[f >= 8000].sum() / p.sum())


def logspec(y: np.ndarray, sr: int, bands: int = 48) -> np.ndarray:
    f, t, S = signal.spectrogram(y, sr, nperseg=2048, noverlap=1024)
    edges = np.geomspace(60, 20000, bands + 1)
    out = np.zeros((bands, S.shape[1]))
    for b in range(bands):
        m = (f >= edges[b]) & (f < edges[b + 1])
        out[b] = S[m].sum(0)
    return 10 * np.log10(out + 1e-12)


def distance(a: np.ndarray, b: np.ndarray, sr: int) -> float:
    A, B = logspec(a, sr), logspec(b, sr)
    m = min(A.shape[1], B.shape[1])
    return float(np.sqrt(np.mean((A[:, :m] - B[:, :m]) ** 2)))


EXCERPTS = [
    ("beatbox-steady", "takedown0-65-90"),
    ("hum", "takedown1-28-53"),
    ("breath-abstract", "takedown1-152-180"),
    ("dense-mixed", "takedown0-149-179"),
]
PLAN = {  # which settings each excerpt gets
    "beatbox-steady": ["sitar", "prepared", "bass", "reed"],
    "hum": ["cello", "reed", "sitar", "bass", "prepared"],
    "breath-abstract": ["reed", "sitar", "bass", "prepared"],
    "dense-mixed": ["sitar", "bass", "reed", "prepared"],
}


def write_wav(path: Path, y: np.ndarray):
    wavfile.write(path, SR, (np.clip(y, -1, 1) * 32767).astype(np.int16))


def main():
    quick = "quick" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    PNG.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    P, S = build_params(SETTINGS["cello"], 0)  # compile once so the workers read the cache
    string_kernel(np.zeros(4800), np.zeros(4800), np.zeros((30, NC)), P, S, float(FS))
    ctls = {}
    for kind, stem in EXCERPTS:
        ctls[kind] = prepare(MAT / f"{stem}.wav")
        print(kind, ctls[kind].info, flush=True)
        if quick:
            ctls[kind] = trim(ctls[kind], 6)
    if not quick:
        sr_, xx = rnd.read_mono(GOLD / "takedown1.wav")
        cut = SCRATCH / "takedown1-28-118.wav"
        wavfile.write(cut, sr_, (np.clip(xx[28 * sr_ : 118 * sr_], -1, 1) * 32767).astype(np.int16))
    if quick:  # a short stability check: not written, so it renders the trimmed controls directly
        jobs = [(key, kind, ctls[kind]) for kind, _ in EXCERPTS for key in PLAN[kind]]
    else:
        jobs = [(key, kind, MAT / f"{stem}.wav") for kind, stem in EXCERPTS for key in PLAN[kind]]
        jobs.append(("cello", "long-hum-evolves", cut))
    ctx = mp.get_context("spawn")
    results = {}
    if quick:
        for key, kind, ctl in jobs:
            t = time.time()
            y, sdb = render_core(ctl, knob_setting(SPEC.start(NAMES[key])), SEED_BASE)
            results[(kind, key)] = (y, time.time() - t, sdb)
            print(f"  rendered {kind}/{key}", flush=True)
    else:
        jobs.sort(key=lambda j: -len(j[2].read_bytes()))
        with ctx.Pool(4) as pool:
            for key, kind, y, dt, sdb in pool.imap_unordered(render_job, jobs):
                results[(kind, key)] = (y, dt, sdb)
                print(f"  rendered {kind}/{key}: {dt:.1f}s, sympathetic bank {sdb:+.1f} dB re played strings", flush=True)
    report, tonal = [], {}
    for (kind, key), (y, dt, sdb) in sorted(results.items()):
        s = SETTINGS[key]
        nan = bool(np.isnan(y).any())
        y = np.nan_to_num(y)
        z, gain = rnd.for_listening(y.copy(), SR)
        fname = f"{kind}__{s.name}.wav"
        if not quick:
            write_wav(OUT / fname, z)
        tonal[(kind, key)] = z
        pk = float(np.max(np.abs(z)))
        share = spectral_share(z, SR)
        sil = float(np.mean(np.abs(z) < 1e-4))
        lufs = rnd.lufs(z, SR)
        report.append((kind, key, fname, dt, pk, share, lufs, nan, sil, len(z) / SR, sdb))
        print(f"{fname}: {len(z)/SR:.0f}s render {dt:.1f}s peak {pk:.3f} lufs {lufs:.1f} >8k share {share*100:.3f}% nan {nan} silent {sil*100:.1f}%", flush=True)
    dist_lines = []
    for kind, _ in EXCERPTS:
        keys = PLAN[kind]
        ds = [(keys[i], keys[j], distance(tonal[(kind, keys[i])], tonal[(kind, keys[j])], SR))
              for i in range(len(keys)) for j in range(i + 1, len(keys))]
        dist_lines.append((kind, ds))
        print(kind, "pairwise log-spectral distance (dB rms):", ", ".join(f"{a}/{b} {d:.1f}" for a, b, d in ds), flush=True)
    if quick:
        return
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    shown = {}
    for (kind, key), z in tonal.items():
        if key not in shown and kind != "long-hum-evolves":
            shown[key] = (kind, z)
    for key, (kind, z) in shown.items():
        fig, ax = plt.subplots(figsize=(10, 3))
        f, t, Sx = signal.spectrogram(z, SR, nperseg=2048, noverlap=1536)
        ax.pcolormesh(t, f, 10 * np.log10(Sx + 1e-14), vmin=-120, vmax=-30, shading="auto")
        ax.set_yscale("symlog", linthresh=500)
        ax.set_ylim(40, 24000)
        ax.set_title(f"{SETTINGS[key].name} on {kind}", fontsize=9)
        plt.tight_layout()
        plt.savefig(PNG / f"{key}-{kind}.png", dpi=75)
        plt.close()
    tech = (
        "Technique. Each voice is 16 digital waveguide strings (4 played, 12 sympathetic): two delay lines each, read with a 4-point Lagrange "
        "fractional delay whose length is set from the tracked hum pitch every 16 samples, so pitch glides continuously and is never quantised, with a one-pole "
        "damper (cutoff follows brightness) and a stiffness allpass in the loop. The played strings are driven by a stick-slip bow (friction curve; bow velocity is the "
        "take's low-passed envelope plus 20 percent of its high-passed rasp), a clarinet-style reed (clipped reflection table; mouth pressure follows loudness, stiffness follows brightness), "
        "or a strike that injects the first 20 ms of the actual audio after each onset candidate, and sit on one-sided power-law obstacles (bolt, coin, rubber, jawari) whose impulse is bounded so they cannot blow up. "
        "All strings share a bridge (the summed bridge velocity is fed back into every string's end), so 12 sympathetic strings tuned to the 2 s running median pitch "
        "(harmonic, fifths, quartal or stretched) and shifted by the live sung deviation ring in sympathy; it runs at 192 kHz (four times oversampled) and is decimated to 48 kHz."
    )
    md = ["# Breath-bowed string garden", "", tech, "",
          "Measured, not heard. No grid, no loop, no notes: the take's own timing and pitch drive the strings.", "", "## Settings", ""]
    for s in SETTINGS.values():
        md.append(f"- **{s.name}**: {s.blurb}.")
    md += ["", "## Files", "", "| file | seconds | render s | peak | LUFS | >8 kHz share | silent samples | sympathetic bank dB re played |", "|---|---|---|---|---|---|---|---|"]
    for kind, key, fname, dt, pk, share, lufs, nan, sil, secs, sdb in report:
        md.append(f"| {fname} | {secs:.0f} | {dt:.1f} | {pk:.3f} | {lufs:.1f} | {share*100:.2f}% | {sil*100:.1f}% | {sdb:+.1f} |")
    md += ["", "## Pairwise log-spectral distance between settings of the same excerpt (dB rms, 48 bands)", ""]
    for kind, ds in dist_lines:
        md.append(f"- {kind}: " + ", ".join(f"{a}/{b} {d:.1f}" for a, b, d in ds))
    md += ["", f"Total wall time {time.time()-t_all:.0f} s on 4 processes."]
    (OUT / "notes.md").write_text("\n".join(md) + "\n")
    print("done in", round(time.time() - t_all), "s")


if __name__ == "__main__":
    main()
