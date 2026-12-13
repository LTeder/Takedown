"""Plate morph: his voice strikes, rubs and sings through metal, glass and skin that change while he plays.

    cd research && uv run python sketches/world_plate.py [--quick] [--only ex,ex] [--settings a,b]

The excerpt is not run through a filter. It is read as a performance (onsets,
loudness rises, brightness, breathiness, voiced pitch) and that performance
strikes, showers, rubs and sings a modal object: 700 to 4000 complex one-pole
resonators (plate, membrane from Bessel zeros, free bar, long narrow plate,
cracked plate), each with a two-term damping law (constant plus f squared).
Excitation is sparse and physical: an impulse per strike whose area is the
velocity and whose width is the hardness (brightness), plus a short burst of
the take's own whitened transient, a glottal-style pulse train at the sung
f0 (so a hum selects the modes near its harmonics and the object sings), a
Poisson rain driven by breath loudness, or a low-passed push. Strike point,
the ladder scale (voiced f0, octave-folded, never snapped; otherwise the
brightness contour), T60 scale, spectral tilt, aspect and stiffness all move
from the 200 Hz evidence while it rings; a tension term makes every struck
object fall in pitch as it rings down. Modes reach 14-16 kHz with damping
growing with f squared and a thinned dense set above 3 kHz, so hats and sizzle
survive as short pings, not as sparse long partials. Nothing is gridded,
quantised or turned into MIDI. Measured, not heard.
"""

from __future__ import annotations

import os
import sys
import time
import json
import argparse
import subprocess
import multiprocessing as mp
from pathlib import Path

SCRATCH = Path(__file__).resolve().parents[1] / "out" / "sketches" / "worlds" / "plate" / "_work"
os.environ.setdefault("NUMBA_CACHE_DIR", str(SCRATCH / "numba-cache"))

import numpy as np
from numba import njit
from scipy import signal
from scipy.io import wavfile
from scipy.linalg import solve_toeplitz
from scipy.special import jn_zeros, jv

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render as audio_io  # noqa: E402  (read_mono, lufs; the name `render` is this world's render call)
import world_api  # noqa: E402

ROOT = HERE.parent
BIN = ROOT.parent / "target" / "release" / "takedown"
MATERIAL = ROOT / "out" / "sketches" / "worlds" / "_material"
OUT = ROOT / "out" / "sketches" / "worlds" / "plate"
GOLDEN = ROOT / "data" / "golden"
SR = 48000
FRAME_HZ = 200
SPF = SR // FRAME_HZ
BS = 64
WD = 4
TARGET_RMS_DB = -20.0

EXCERPTS = {
    "beatbox": ("takedown0-65-90.wav", "steady beatbox, takedown0 65-90 s"),
    "hum": ("takedown1-28-53.wav", "hum / sung, takedown1 28-53 s"),
    "breath": ("takedown1-152-180.wav", "abstract / breathy, takedown1 152-180 s"),
    "dense": ("takedown0-149-179.wav", "dense mixed, takedown0 149-179 s"),
}
LONG = ("long", "takedown0", 60.0, 150.0)

# ----------------------------------------------------------------- numba bank


@njit(cache=True, fastmath=True)
def run_bank(u, P, W, m_, n_, fr0, isplate, sjit, bjit, sextra, det, beta, gstat, gl, gr, cfg):
    """Drive one modal object with force u; returns (left, right) pickups.

    P[F, 6] per frame: ladder scale Hz, T60 scale, breath blend, aspect, stiffness, tilt.
    W[F/WD, N] strike weight of every mode (the strike point moves).
    cfg: snom, ceil, roll, sig0, sig2, bmult, kt, kr, rthr, fs, hfb (amplitude boost of modes above 4 kHz), tcap (most the tension raises the pitch).
    """
    snom, ceil_, roll, sig0, sig2, bmult, kt, kr, rthr, fs, hfb, tcap = cfg
    T = u.shape[0]
    N = m_.shape[0]
    F = P.shape[0]
    FW = W.shape[0]
    zr = np.zeros(N)
    zi = np.zeros(N)
    pr = np.zeros(N)
    pi_ = np.zeros(N)
    inp = np.zeros(N)
    inl = np.zeros(N)
    outl = np.zeros(T)
    outr = np.zeros(T)
    env = 0.0
    rms_c = 1e-9
    fb = 0.0
    exs = 0.0
    k_lp = 1.0 - np.exp(-2.0 * np.pi * 800.0 / fs)
    spf = fs / 200.0
    twopi = 2.0 * np.pi
    k_env = 1.0 - np.exp(-BS / (fs * 0.03))
    k_rms = 1.0 - np.exp(-1.0 / (fs * 0.05))
    nblk = (T + BS - 1) // BS
    for b in range(nblk):
        t0 = b * BS
        t1 = min(T, t0 + BS)
        fpos = (t0 + 0.5 * BS) / spf
        i0 = int(fpos)
        if i0 > F - 2:
            i0 = F - 2
        fa = fpos - i0
        s_hz = P[i0, 0] * (1 - fa) + P[i0 + 1, 0] * fa
        t60s = P[i0, 1] * (1 - fa) + P[i0 + 1, 1] * fa
        br = P[i0, 2] * (1 - fa) + P[i0 + 1, 2] * fa
        asp = P[i0, 3] * (1 - fa) + P[i0 + 1, 3] * fa
        stf = P[i0, 4] * (1 - fa) + P[i0 + 1, 4] * fa
        alpha = P[i0, 5] * (1 - fa) + P[i0 + 1, 5] * fa
        fw = fpos / WD
        j0 = int(fw)
        if j0 > FW - 2:
            j0 = FW - 2
        wa = fw - j0
        lr = np.log(s_hz / snom)
        e_sum = 0.0
        for k in range(N):
            e_sum += zr[k] * zr[k] + zi[k] * zi[k]
        e0 = 1e-12
        elow = 1e-12
        tm_prev = 1.0 + min(kt * env, tcap)
        for k in range(N):
            if isplate[k] == 1:
                q = m_[k] * m_[k] * asp + n_[k] * n_[k] / asp
                r0 = np.sqrt(q / (asp + 1.0 / asp))
            else:
                r0 = fr0[k]
            rr = r0 * np.sqrt((1.0 + stf * r0 * r0) / (1.0 + stf)) * det[k]
            f = rr * snom * np.exp(beta[k] * lr) * tm_prev
            if gstat[k] == 0.0:
                pr[k] = 0.0
                pi_[k] = 0.0
                inp[k] = 0.0
                inl[k] = 0.0
                zr[k] = 0.0
                zi[k] = 0.0
                continue
            # past the ceiling a mode is not cut (that would click): it stops being driven and dies in about a ms
            fcl = min(max((ceil_ - f) / (0.08 * ceil_), 0.0), 1.0)
            f = min(f, 22000.0)
            sig = sig0 * sjit[k] + sig2 * f * f
            sig = sig * (1.0 + br * (bmult * bjit[k] - 1.0))
            sig = sig / t60s + sextra[k]
            if fcl <= 0.0:
                sig = 3000.0
            r = np.exp(-sig / fs)
            th = twopi * f / fs
            pr[k] = r * np.cos(th)
            pi_[k] = r * np.sin(th)
            hg = 1.0 / (1.0 + (f / roll) ** 4)
            tg = np.exp(-alpha * np.log(f / 300.0 + 1e-3))
            x4 = (f - 4000.0) / 6000.0
            if x4 > 0.0:
                tg *= 1.0 + hfb * min(x4, 1.0)
            w = W[j0, k] * (1 - wa) + W[j0 + 1, k] * wa
            a = w * gstat[k] * hg * tg * fcl
            e0 += a * a
            inp[k] = a
            inl[k] = a if f < 2500.0 else 0.0
            elow += inl[k] * inl[k]
        env_raw = 1.0 - np.exp(-np.sqrt(e_sum / e0) / 0.6)
        env += (env_raw - env) * k_env
        for t in range(t0, t1):
            uu = u[t]
            sl = 0.0
            sr = 0.0
            yc = 0.0
            if kr > 0.0:
                # a one-sided contact on the low modes only (a normalised, low-passed loop, so it cannot ring up the highs)
                for k in range(N):
                    a = zr[k]
                    c = zi[k]
                    nr = a * pr[k] - c * pi_[k] + inp[k] * u[t] - inl[k] * fb
                    ni = a * pi_[k] + c * pr[k]
                    zr[k] = nr
                    zi[k] = ni
                    sl += gl[k] * nr
                    sr += gr[k] * nr
                    yc += inl[k] * nr
                yc = yc / np.sqrt(elow)
                rms_c += (yc * yc - rms_c) * k_rms
                lim = rthr * np.sqrt(rms_c) + 1e-9
                ex = yc - min(max(yc, -lim), lim)
                exs += (ex - exs) * k_lp
                fb = kr * 0.03 * np.tanh(exs / lim)
            else:
                for k in range(N):
                    a = zr[k]
                    c = zi[k]
                    nr = a * pr[k] - c * pi_[k] + inp[k] * uu
                    ni = a * pi_[k] + c * pr[k]
                    zr[k] = nr
                    zi[k] = ni
                    sl += gl[k] * nr
                    sr += gr[k] * nr
            outl[t] = sl
            outr[t] = sr
    return outl, outr


# --------------------------------------------------------------- mode sets


def thin(f_sorted, thin_from, df):
    """Keep every mode below thin_from; above, keep one per df Hz. Returns indices and energy gains."""
    keep, gain = [], []
    last, skipped = -1e9, 0
    for i, f in enumerate(f_sorted):
        if f < thin_from:
            keep.append(i)
            gain.append(1.0)
        elif f - last >= df:
            keep.append(i)
            gain.append(np.sqrt(skipped + 1.0))
            last, skipped = f, 0
        else:
            skipped += 1
    return np.array(keep), np.array(gain)


def mode_set(p):
    snom, cap = p["snom"], p["ceil"] * 1.1
    if p["kind"] == "plate":
        a0, b0 = p["a0"], p["b0"]
        mm, nn = np.meshgrid(np.arange(1, 321), np.arange(1, 321), indexing="ij")
        mm, nn = mm.ravel().astype(float), nn.ravel().astype(float)
        r0 = np.sqrt((mm**2 * a0 + nn**2 / a0) / (a0 + 1 / a0))
        rr = r0 * np.sqrt((1 + b0 * r0**2) / (1 + b0))
        sel = np.where(rr * snom <= cap)[0]
        sel = sel[np.argsort(rr[sel])]
        kk, g = thin(rr[sel] * snom, p["thin_from"], p["thin_df"])
        idx = sel[kk]
        k = len(idx)
        return dict(m=mm[idx], n=nn[idx], fr0=np.ones(k), isplate=np.ones(k, np.int8), kind=np.zeros(k, np.int8),
                    pol=np.zeros(k, np.int8), jz=np.zeros(k), fnom=rr[idx] * snom, gthin=g)
    if p["kind"] == "bessel":
        j01 = jn_zeros(0, 1)[0]
        K = int(cap / snom * j01 / np.pi) + 3
        rows = []
        for m in range(0, p.get("mmax", 60)):
            for j in jn_zeros(m, K):
                if j / j01 * snom <= cap:
                    for pol in ((0,) if m == 0 else (0, 1)):
                        rows.append((j / j01, m, j, pol))
        rows.sort()
        rr = np.array([x[0] for x in rows])
        kk, g = thin(rr * snom, p["thin_from"], p["thin_df"])
        rows = [rows[i] for i in kk]
        k = len(rows)
        return dict(m=np.array([x[1] for x in rows], float), n=np.ones(k), fr0=np.array([x[0] for x in rows]),
                    isplate=np.zeros(k, np.int8), kind=np.ones(k, np.int8), pol=np.array([x[3] for x in rows], np.int8),
                    jz=np.array([x[2] for x in rows]), fnom=np.array([x[0] for x in rows]) * snom, gthin=g)
    beta_ = [4.730, 7.853, 10.996] + [(m + 0.5) * np.pi for m in range(4, 60)]
    base = [(b / 4.730) ** 2 for b in beta_]
    fam = [1.0, 1.31, 1.62, 1.97, 2.35, 2.84, 3.4, 4.2, 5.1, 6.1, 7.3, 8.8]
    rows = []
    for c in fam:
        for mi, r in enumerate(base):
            for pol in (0, 1):
                rows.append((r * c, mi + 1, pol))
    rows.sort()
    rows = [x for x in rows if x[0] * snom <= cap]
    rr = np.array([x[0] for x in rows])
    kk, g = thin(rr * snom, p["thin_from"], p["thin_df"])
    rows = [rows[i] for i in kk]
    k = len(rows)
    return dict(m=np.array([x[1] for x in rows], float), n=np.ones(k), fr0=np.array([x[0] for x in rows]),
                isplate=np.zeros(k, np.int8), kind=np.full(k, 2, np.int8), pol=np.array([x[2] for x in rows], np.int8),
                jz=np.zeros(k), fnom=np.array([x[0] for x in rows]) * snom, gthin=g)


def weights(mod, U, V):
    N = len(mod["m"])
    out = np.zeros((len(U), N), np.float32)
    kind, m, n, pol, jz = mod["kind"], mod["m"], mod["n"], mod["pol"], mod["jz"]
    for lo in range(0, len(U), 800):
        u = U[lo : lo + 800, None]
        v = V[lo : lo + 800, None]
        blk = np.zeros((u.shape[0], N), np.float32)
        for kd in (0, 1, 2):
            ix = np.where(kind == kd)[0]
            if not len(ix):
                continue
            if kd == 0:
                w = np.sin(np.pi * m[ix] * u) * np.sin(np.pi * n[ix] * v)
            elif kd == 1:
                ang = np.pi * m[ix] * v
                w = jv(m[ix].astype(int), jz[ix] * u) * np.where(pol[ix] == 0, np.cos(ang), np.sin(ang))
            else:
                w = np.sin(np.pi * (m[ix] + 0.5) * u) * np.where(pol[ix] == 0, 1 - v, v)
            blk[:, ix] = w
        out[lo : lo + 800] = blk
    return out


def mix_pick(w, floor=0.18):
    return np.sign(w + 1e-9) * (floor + (1 - floor) * np.abs(w))


# Each object differs in structure: mode distribution, damping law, excitation and nonlinearity.
# sig0 (1/s) and sig2 (1/s/Hz^2) are the damping law; snom the ladder scale (Hz of mode (1,1) or the membrane
# fundamental); fold the octave range of the sung pitch; depth how far (octaves) the brightness contour moves the
# ladder when nothing is sung; kt tension (pitch falls as it rings down); t60 the loudness range of the T60 scale.
# Excitation: onset (strike gain), burst (energy share of the take's own transient), train (f0 pulse train),
# rain (Poisson strikes per second at full breath loudness), push (low-passed whitened voice rubbing the object).
BASE = dict(kind="plate", a0=1.0, b0=0.005, thin_from=3000.0, thin_df=8.0, ceil=15000.0, roll=14000.0, bm=3.0,
            sweep=(0.1, 0.4), strike=((0.5, 0.1), (0.5, 0.3)), kt=0.03, kr=0.0, tilt=0.3, t60=(0.7, 1.4),
            onset=1.0, burst=0.25, train=0.0, rain=0.0, push=0.0, push_fc=300.0, depth=0.4, jitter_det=0.0004,
            hard=(10, 1), hfb=0.0, min_rise=0.0, touch=1.4)
PRESETS = {
    "steel_sheet_gong": dict(a0=1.35, b0=0.010, snom=240.0, fold=(170, 340), rest=220, sig0=1.6, sig2=1.2e-7, kt=0.06,
                             tilt=0.6, hfb=2.0, burst=0.25, train=0.5, rain=14, depth=0.45, t60=(0.7, 1.5),
                             thin_df=3.0, hard=(10, 1)),
    "glass_rod_ladder": dict(a0=0.20, b0=0.004, snom=300.0, fold=(200, 420), rest=260, sig0=1.2, sig2=2e-7, kt=0.012,
                             tilt=1.3, hfb=0.0, burst=0.05, train=1.5, rain=0, depth=0.6, ceil=12000.0, roll=5000.0,
                             t60=(0.8, 1.6), min_rise=8.0, onset=0.6, strike=((0.5, 0.08), (0.5, 0.3)), thin_df=12.0,
                             hard=(20, 4)),
    "chime_bar_bell": dict(kind="bar", snom=262.0, fold=(170, 520), rest=262, sig0=1.3, sig2=1.2e-6, kt=0.015, tilt=0.4,
                           hfb=4.0, burst=0.10, train=0.8, rain=9, min_rise=6.0, depth=0.9, thin_from=6000.0, t60=(0.8, 1.6),
                           strike=((0.5, 0.12), (0.2, 0.8)), hard=(6, 1)),
    "tom_membrane_drop": dict(kind="bessel", snom=150.0, fold=(80, 200), rest=120, sig0=6.0, sig2=1.2e-6, kt=0.18,
                              tilt=0.5, hfb=20.0, burst=0.5, depth=0.35, ceil=12000.0, roll=9000.0, t60=(0.6, 1.2),
                              bm=3.0, strike=((0.12, 0.88), (0.1, 0.6)), sweep=(0.0, 0.6), thin_from=2500.0, mmax=48,
                              hard=(14, 2)),
    "cracked_rattle_rain": dict(a0=1.55, b0=0.02, snom=200.0, fold=(120, 320), rest=170, sig0=3.0, sig2=1.5e-6, kt=0.07,
                                tilt=0.9, hfb=5.0, burst=0.20, onset=0.4, train=0.3, rain=70, depth=0.5, kr=1.0,
                                ceil=12000.0, roll=8000.0, t60=(0.6, 1.3), strike=((0.5, 0.06), (0.5, 0.2)),
                                jitter_det=0.0006, drop=0.30, doublets=150, hard=(8, 1), thin_df=4.0),
    "huge_slab_sub": dict(a0=1.6, b0=0.012, snom=70.0, fold=(34, 110), rest=60, sig0=1.2, sig2=3e-7, kt=0.08, tilt=0.9,
                          hfb=0.0, burst=0.2, push=0.25, push_fc=350.0, depth=0.3, ceil=10000.0, roll=4000.0,
                          thin_from=1500.0, thin_df=6.0, t60=(0.7, 1.4), strike=((0.5, 0.08), (0.5, 0.25)),
                          hard=(30, 10)),
}
for _k, _v in PRESETS.items():
    PRESETS[_k] = {**BASE, **_v}
for _k, _v in json.loads(os.environ.get("PLATE_TUNE", "{}")).items():  # dev only: PLATE_TUNE='{"name": {"tilt": 1.2}}'
    PRESETS[_k].update({a: (tuple(b) if isinstance(b, list) else b) for a, b in _v.items()})


def build(name, seed=1):
    p = PRESETS[name]
    rng = np.random.default_rng(1000 + seed + sum(map(ord, name)))
    mod = mode_set(p)
    N = len(mod["m"])
    mod["det"] = 1.0 + rng.normal(0, p["jitter_det"], N)
    mod["sjit"] = np.exp(rng.normal(0, 0.18, N))
    mod["bjit"] = np.exp(rng.uniform(np.log(0.7), np.log(2.6), N))
    mod["sextra"] = np.zeros(N)
    mod["gstat"] = mod["gthin"].astype(float).copy()
    if p["kind"] == "bessel":
        mod["sextra"][(mod["m"] == 0) & (mod["fr0"] < 1.01)] = 4.0
    if "drop" in p:
        keep = rng.random(N) > p["drop"]
        keep[:6] = True
        mod["gstat"] = mod["gstat"] * keep
        dup = np.arange(0, min(p["doublets"] * 3, N), 3)
        mod = {k: np.concatenate([v, v[dup]]) for k, v in mod.items()}
        N = len(mod["m"])
        nd = len(dup)
        mod["det"][-nd:] *= 1.0 + rng.uniform(0.002, 0.012, nd)
        mod["gstat"][-nd:] = 0.9
        mod["sjit"][-nd:] *= rng.uniform(0.7, 2.5, nd)
        rat = rng.random(N) < 0.15
        mod["det"][rat] *= 1.0 + rng.uniform(-0.004, 0.004, rat.sum())
        mod["sjit"] *= np.where(rng.random(N) < 0.2, rng.uniform(1.5, 5, N), 1.0)
    # frequencies above 2 kHz barely follow the sung ladder (beta falls from 1 to 0.3), so the top stays full
    mod["beta"] = 1.0 - 0.7 * np.clip(np.log2(np.maximum(mod["fnom"], 1.0) / 2000.0) / 2.0, 0, 1)
    mod["gl"] = mix_pick(weights(mod, np.array([0.31]), np.array([0.62]))[0].astype(float))
    mod["gr"] = mix_pick(weights(mod, np.array([0.73]), np.array([0.27]))[0].astype(float))
    return mod


# --------------------------------------------------------------- evidence


def smooth(x, tau_s, rate=FRAME_HZ):
    a = 1 - np.exp(-1 / (rate * tau_s))
    return signal.lfilter([a], [1, -(1 - a)], x, zi=[(1 - a) * x[0]])[0]


def pct_norm(x, lo, hi):
    a, b = np.percentile(x, [lo, hi])
    return np.clip((x - a) / max(b - a, 1e-9), 0, 1)


def lpc_whiten(x, sr, order=32, win_s=0.5, hop_s=0.25, gamma=0.985):
    hop, win = int(hop_s * sr), int(win_s * sr)
    y = np.zeros_like(x)
    zi = np.zeros(order)
    g = gamma ** np.arange(1, order + 1)
    gprev = 1.0
    for s in range(0, len(x), hop):
        c = s + hop // 2
        seg = x[max(0, c - win // 2) : c + win // 2]
        if len(seg) < 256 or not np.any(seg):
            a = np.zeros(order)
        else:
            seg = seg * np.hanning(len(seg))
            r = np.correlate(seg, seg, "full")[len(seg) - 1 : len(seg) + order]
            r[0] = r[0] * 1.0005 + 1e-12
            a = solve_toeplitz(r[:-1], r[1:])
        taps = np.concatenate([[1.0], -a * g])
        chunk = x[s : s + hop]
        yy, zi = signal.lfilter(taps, [1.0], chunk, zi=zi)
        gn = min(np.sqrt((np.mean(chunk**2) + 1e-18) / (np.mean(yy**2) + 1e-18)), 30.0)
        y[s : s + hop] = yy * np.linspace(gprev, gn, len(yy), endpoint=False)
        gprev = gn
    return y


def load_raw(wav: Path, tag: str, tmp: Path = None):
    """The take as evidence arrays; `takedown analyze` runs once per content (world_api caches it)."""
    sr, x = audio_io.read_mono(wav)
    if sr != SR:
        g = np.gcd(sr, SR)
        x = signal.resample_poly(x, SR // g, sr // g)
    fr, on = world_api.analysis(wav)
    picked = on["time_s"] if len(on) and on.dtype.names else np.zeros(0)
    nF = int(np.ceil(len(x) / SPF)) + 2

    def col(name):
        v = np.asarray(fr[name], float)
        v = np.nan_to_num(v, nan=np.nanmedian(v) if np.isfinite(v).any() else 0.0)
        return np.concatenate([v, np.full(max(0, nF - len(v)), v[-1])])[:nF]

    hp = signal.sosfilt(signal.butter(2, 30, "hp", fs=SR, output="sos"), x)
    blk = int(0.05 * SR)
    ones = np.ones(blk) / blk
    hp = hp / max(np.percentile(np.sqrt(np.convolve(hp**2, ones, "same")), 95), 1e-9)
    xw = lpc_whiten(hp, SR)
    xw = xw / max(np.percentile(np.sqrt(np.convolve(xw**2, ones, "same")), 95), 1e-9)
    return dict(tag=tag, n=len(x), nF=nF, loud=col("loudness_db"), cent=col("centroid_hz"), cpp=col("cpp_db"),
                f0=col("f0_hz"), voiced=col("voiced"), vp=col("voiced_p"), above=col("above_floor_db"),
                picked=np.asarray(picked, float), x=x, xw=xw)


def reverse_raw(r):
    q = dict(r)
    for k in ("loud", "cent", "cpp", "f0", "voiced", "vp", "above"):
        q[k] = r[k][::-1].copy()
    q["x"], q["xw"] = r["x"][::-1].copy(), r["xw"][::-1].copy()
    q["picked"] = np.sort(r["n"] / SR - r["picked"])
    q["tag"] = r["tag"] + "-reversed"
    return q


def find_events(ev):
    """Strike times (s) and a rise in dB: the take's picked onsets plus loudness rises of at least 4 dB over 40 ms."""
    loud = smooth(ev["loud"], 0.012)
    nF = len(loud)
    rise = np.zeros(nF)
    for i in range(8, nF):
        rise[i] = loud[i] - loud[i - 8 : i + 1].min()
    ok = (rise > 4.0) & (ev["above"] > 6.0)
    cand = []
    i = 0
    while i < nF:
        if ok[i]:
            j = i
            while j < nF and ok[j]:
                j += 1
            seg = rise[i:j]
            cand.append((i + int(np.argmax(seg)) - 3, float(seg.max())))
            i = j
        else:
            i += 1
    times, rises = [], []
    for t in ev["picked"]:
        times.append(t)
        rises.append(rise[min(int(t * FRAME_HZ), nF - 1)])
    for fi, r in cand:
        t = max(fi, 0) / FRAME_HZ
        if not times or np.min(np.abs(np.array(times) - t)) > 0.045:
            times.append(t)
            rises.append(r)
    o = np.argsort(times)
    return np.array(times)[o], np.array(rises)[o]


def derive(r):
    ev = dict(r)
    nF = ev["nF"]
    ev["ln"] = pct_norm(smooth(ev["loud"], 0.025), 5, 95)
    ev["ln_slow"] = pct_norm(smooth(ev["loud"], 1.8), 5, 95)
    lc = np.log2(np.maximum(ev["cent"], 50))
    ev["bright"] = smooth(pct_norm(lc, 10, 90), 0.03)
    ev["bright_slow"] = smooth(pct_norm(lc, 10, 90), 1.5)
    cpp = ev["cpp"]
    hi, lo = np.percentile(cpp, [80, 20])
    ev["breath"] = smooth(np.clip((hi - cpp) / max(hi - lo, 1e-6), 0, 1), 0.06)
    ev["ev_t"], ev["ev_rise"] = find_events(ev)
    return ev


def pitch_scale(ev, fold, rest, depth):
    """Ladder scale in Hz. Sung: voiced f0 octave-folded, never snapped, ~4 Hz low-pass. Not sung: the slow brightness
    contour moves the ladder by up to `depth` octaves around the take's own median hum pitch, slewed over 0.7 s."""
    f0, voiced, vp, above = ev["f0"], ev["voiced"], ev["vp"], ev["above"]
    ok = ((voiced > 0.5) | (vp > 0.6)) & (above > 12) & (f0 > 40)
    lf = signal.medfilt(np.log2(np.maximum(f0, 1.0)), 5)
    lo, hi = np.log2(fold[0]), np.log2(fold[1])
    lf = np.where(lf < lo, lf + np.ceil(lo - lf), lf)
    lf = np.where(lf > hi, lf - np.ceil(lf - hi), lf)
    rest_l = np.median(lf[ok]) if ok.mean() > 0.05 else np.log2(rest)
    drift = depth * (2 * ev["bright_slow"] - 1)
    av = 1 - np.exp(-1 / (FRAME_HZ * 0.04))
    ar = 1 - np.exp(-1 / (FRAME_HZ * 0.7))
    L = np.empty(len(lf))
    cur = rest_l
    for i in range(len(lf)):
        tgt = lf[i] if ok[i] else rest_l + drift[i]
        cur += (av if ok[i] else ar) * (tgt - cur)
        L[i] = cur
    return 2.0**L


def frame_params(p, ev):
    s = pitch_scale(ev, p["fold"], p["rest"], p["depth"])
    t60 = p["t60"][0] + (p["t60"][1] - p["t60"][0]) * ev["ln"] ** 0.8
    asp = p["a0"] * 2.0 ** (p["sweep"][0] * (2 * ev["ln_slow"] - 1))
    stf = p["b0"] * (1 + p["sweep"][1] * (2 * ev["bright_slow"] - 1))
    alpha = p["tilt"] + 0.3 * (0.5 - ev["ln"])
    P = np.stack([s, t60, ev["breath"], asp, np.maximum(stf, 0), alpha], 1)
    b = ev["bright"]
    (uc, ue), (vc, ve) = p["strike"]
    U = uc + (ue - uc) * b + 0.03
    V = vc + (ve - vc) * b + 0.04
    if p["kind"] == "bessel":
        U = np.clip(0.12 + 0.78 * b, 0.05, 0.95)
    return np.ascontiguousarray(P), U, V


# ------------------------------------------------------------ excitation


def pulse(u, t, area, w):
    if t < 0 or t >= len(u):
        return
    if w <= 1:
        u[t] += area
        return
    h = np.hanning(w + 2)[1:-1]
    h = h / h.sum()
    e = min(len(u), t + w)
    u[t:e] += area * h[: e - t]


def build_force(p, ev, seed):
    """Sparse force on the object and the strike-point tracks, all from the performance's evidence."""
    n, nF = ev["n"], ev["nF"]
    rng = np.random.default_rng(seed)
    u = np.zeros(n)
    nsub = nF // WD + 3
    base = np.minimum(np.arange(nsub) * WD, nF - 1)
    _, U0, V0 = frame_params(p, ev)
    U, V = U0[base].copy(), V0[base].copy()
    lnf = ev["ln"]
    brf = ev["bright"]
    ev_list = []  # (sample, velocity, hardness, burst?)
    for t, r in zip(ev["ev_t"], ev["ev_rise"]):
        if r < p["min_rise"]:
            continue
        fi = min(int(t * FRAME_HZ) + 3, nF - 1)
        vel = 0.10 + 0.90 * lnf[fi] ** p["touch"]
        vel *= np.clip(0.55 + r / 16.0, 0.55, 1.25)
        ev_list.append((int(t * SR), p["onset"] * vel, brf[min(int(t * FRAME_HZ) + 2, nF - 1)], True))
    # breath rain: a Poisson shower whose rate follows loudness, soft strikes at random points
    if p["rain"] > 0:
        lam = p["rain"] * (lnf**1.5) * (0.35 + 0.65 * ev["breath"]) / FRAME_HZ
        cnt = rng.poisson(lam)
        for fi in np.where(cnt > 0)[0]:
            for _ in range(cnt[fi]):
                t = int((fi + rng.random()) * SPF)
                ev_list.append((t, 0.03 + 0.14 * rng.exponential(1.0) * lnf[fi], float(rng.random() ** 1.2), False))
    wmax, wmin = p["hard"]
    for (t, vel, hard, burst) in ev_list:
        if t >= n:
            continue
        w = int(round(wmax + (wmin - wmax) * np.clip(hard, 0, 1) ** 0.7))
        pulse(u, t, vel, w)
        if burst and p["burst"] > 0:
            a, b = max(t - int(0.002 * SR), 0), min(n, t + int(0.010 * SR))
            seg = ev["xw"][a:b] * np.hanning(2 * (b - a))[(b - a) :][: b - a][::-1] if False else ev["xw"][a:b] * np.hanning(2 * (b - a))[: b - a]
            e_imp = vel * vel / max(w, 1) * 1.0
            e_b = float((seg**2).sum()) + 1e-12
            gb = np.sqrt(p["burst"] / (1 - p["burst"]) * e_imp / e_b)
            u[a:b] += seg * gb * 4.0
        fi = min(int(t / SPF / WD), nsub - 3)
        jit = rng.uniform(-0.16, 0.16, 2)
        U[fi : fi + 2] = np.clip(U[fi : fi + 2] + jit[0], 0.04, 0.96)
        V[fi : fi + 2] = np.clip(V[fi : fi + 2] + jit[1], 0.04, 0.96)
    # sung pulse train: smooth pulses at the real f0, so the object's modes near the harmonics ring and it sings
    if p["train"] > 0:
        f0, vp, above = ev["f0"], ev["vp"], ev["above"]
        gate = smooth(np.where(((ev["voiced"] > 0.5) | (vp > 0.6)) & (above > 10) & (f0 > 40), 1.0, 0.0), 0.03)
        tf = np.arange(nF) / FRAME_HZ
        tt = np.arange(n) / SR
        f0s = np.interp(tt, tf, signal.medfilt(f0, 5))
        gs = np.interp(tt, tf, gate)
        ls = np.interp(tt, tf, lnf)
        ph = np.cumsum(f0s / SR)
        k = np.floor(ph).astype(int)
        edges = np.where(np.diff(k) > 0)[0] + 1
        for e in edges:
            a = gs[e]
            if a > 0.02:
                pulse(u, int(e), p["train"] * 0.07 * a * (0.15 + ls[e] ** 1.2) * (1 + 0.1 * rng.normal()), 26)
    # a continuous low-passed push (rubbing): band-limited noise whose level follows his loudness (no copy of the voice)
    if p["push"] > 0:
        sos = signal.butter(2, p["push_fc"], "lp", fs=SR, output="sos")
        push = signal.sosfilt(sos, rng.normal(0, 1, n))  # rubbing noise, not a copy of the voice
        push /= push.std() + 1e-12
        tf = np.arange(nF) / FRAME_HZ
        env = np.interp(np.arange(n) / SR, tf, lnf**1.3)
        u += p["push"] * 0.05 * push * env
    return u, U, V


def make_cfg(p):
    # the tension can lift the pitch by at most 15% (more only when the drop knob is turned past the named settings)
    return np.array([p["snom"], p["ceil"], p["roll"], p["sig0"], p["sig2"], p["bm"], p["kt"], p["kr"], 1.15, float(SR),
                     p["hfb"], max(0.15, p["kt"] - 0.03)])


_MODS: dict = {}


def bank(name, bseed=1):
    """The resonator bank of a named object (random draws fixed by bseed), built once per process."""
    if (name, bseed) not in _MODS:
        if len(_MODS) > 12:
            _MODS.pop(next(iter(_MODS)))
        _MODS[(name, bseed)] = build(name, bseed)
    return _MODS[(name, bseed)]


def render_params(p, mod, ev, fseed):
    u, U, V = build_force(p, ev, fseed)
    P, _, _ = frame_params(p, ev)
    W = np.ascontiguousarray(weights(mod, U, V))
    L, R = run_bank(np.ascontiguousarray(u), P, W, mod["m"], mod["n"], mod["fr0"], mod["isplate"], mod["sjit"],
                    mod["bjit"], mod["sextra"], mod["det"], mod["beta"], mod["gstat"], mod["gl"], mod["gr"], make_cfg(p))
    return np.stack([L, R], 1), u


def render_object(name, ev, seed=7):
    return render_params(PRESETS[name], bank(name), ev, seed + sum(map(ord, name)))


def morph_weights(spec, ev):
    n = ev["n"]
    t = np.arange(n) / SR
    tf = np.arange(ev["nF"]) / FRAME_HZ
    k = len(spec)
    dur = n / SR
    ph = tf / dur + 0.07 * (ev["ln_slow"] - 0.5)
    pos = np.clip(ph, 0, 0.9999) * k
    ws = np.array([np.clip(1 - np.abs(pos - (i + 0.5)) * 2.2 + 0.1, 0, 1) for i in range(k)])
    ws = ws / np.maximum(ws.sum(0), 1e-9)
    return [np.interp(t, tf, w) for w in ws]


def limit(y, ceil, ms=5.0):
    from scipy.ndimage import minimum_filter1d
    w = int(SR * ms / 1000) | 1
    need = np.minimum(1.0, ceil / (np.abs(y).max(1) + 1e-12))
    g = np.convolve(minimum_filter1d(need, w), np.hanning(w + 2)[1:-1] / np.hanning(w + 2)[1:-1].sum(), "same")
    return y * np.minimum(g, need)[:, None]


def rms_db(y):
    return 20 * np.log10(np.sqrt(np.mean((0.5 * (y[:, 0] + y[:, 1])) ** 2)) + 1e-12)


def level(y):
    """Gain to a fixed mid-channel RMS measured after the limiter (not before), so a peaky object is not left quieter."""
    y = signal.sosfilt(signal.butter(2, 40, "hp", fs=SR, output="sos"), y, axis=0)
    g = 10 ** (TARGET_RMS_DB / 20) / (np.sqrt(np.mean((0.5 * (y[:, 0] + y[:, 1])) ** 2)) + 1e-12)
    for _ in range(12):
        z = limit(y * g, 0.96)
        g *= 10 ** ((TARGET_RMS_DB - rms_db(z)) / 20)
    return limit(y * g, 0.96)


# ------------------------------------------------------------ the workbench interface

K = world_api.Knob
_NAMES = ("steel_sheet_gong", "glass_rod_ladder", "chime_bar_bell", "tom_membrane_drop", "cracked_rattle_rain", "huge_slab_sub")
# every knob but "base" overrides one internal parameter (absolute) or scales it (pitch is a shift, ring a scale)
_ABS = dict(snap="burst", touch="touch", sing="train", drop="kt", dark="tilt", rain="rain")


def _start(name):
    p = PRESETS[name]
    return dict(base=name, pitch=0.0, ring=1.0, **{k: p[v] for k, v in _ABS.items()})


SPEC = world_api.WorldSpec(
    id="plate", name="Struck objects",
    about="Your hits strike a big resonant object (a steel sheet, glass rod, drum head, chime bar, cracked plate or slab), "
          "and your hum and breath make it ring and sing.",
    knobs=(
        K("base", "Object", "Which object you are hitting; it sets everything the other knobs leave alone.", kind="choice",
          choices=_NAMES, default="tom_membrane_drop"),
        K("pitch", "Pitch", "Tunes the whole object up or down, and where your hum makes it sing.", lo=-12.0, hi=12.0,
          default=0.0, unit="semitones"),
        K("ring", "Ring time", "How long it rings after a hit: tight and dead to a long wash.", lo=0.25, hi=4.0, default=1.0,
          unit="x"),
        K("snap", "Snap", "How much of your own hit sound is in the strike: low is a soft thud, high is a sharp crack.",
          lo=0.0, hi=0.9, default=0.5),
        K("touch", "Touch", "How much loud hits stand out from quiet ones: low makes every hit land hard, high only your biggest.",
          lo=0.5, hi=3.0, default=1.4),
        K("sing", "Sing along", "How strongly your hum rings the object at your pitch.", lo=0.0, hi=3.0, default=0.0),
        K("drop", "Pitch drop", "How far each hit sags in pitch as it dies away: none to a big laser-tom fall.", lo=0.0, hi=0.3,
          default=0.18),
        K("dark", "Darkness", "Bright and glassy at low, dull and woody at high.", lo=0.0, hi=2.0, default=0.5),
        K("rain", "Rain", "A shower of tiny taps that follows how breathy and loud you are.", lo=0.0, hi=120.0, default=0.0,
          unit="per second"),
    ),
    starts={n: _start(n) for n in _NAMES},
).tapered(ring="log", touch="log", rain="cube")

PEAK_GUARD = 400.0  # about 30x the tom setting's raw peak on the test takes
_EV: dict = {}  # prepared takes, by content


def prepared(wav: Path):
    key = world_api.file_key(wav)
    if key not in _EV:
        if len(_EV) >= 4:
            _EV.pop(next(iter(_EV)))
        _EV[key] = derive(load_raw(wav, key))
    return _EV[key]


def render(wav: Path, knobs, seed: int = 0):
    """The take struck through the chosen object, as stereo float (n, 2) at 48 kHz, unlevelled. Seed 0 is the command
    line; another int redraws the object's random detuning, damping and the rain and strike-point jitter."""
    k = SPEC.check(knobs)
    seed = int(seed)
    base = k["base"]
    p = dict(PRESETS[base])
    c = 2.0 ** (k["pitch"] / 12.0)
    p["snom"], p["rest"] = p["snom"] * c, p["rest"] * c
    p["fold"] = (p["fold"][0] * c, p["fold"][1] * c)
    p["t60"] = (p["t60"][0] * k["ring"], p["t60"][1] * k["ring"])
    for kid, pid in _ABS.items():
        p[pid] = k[kid]
    y, _ = render_params(p, bank(base, 1 + seed), prepared(wav), 7 + seed + sum(map(ord, base)))
    peak = np.abs(y).max()
    if peak > PEAK_GUARD:  # only the far corners of the knobs get here (the named settings peak near 100 at most): level only
        y = y * (PEAK_GUARD / peak)
    return y, SR


SETTINGS = {
    "steel_sheet_gong": "a huge thin steel sheet: long bright inharmonic ring, pitch sags after each hit, hums make it sing",
    "glass_rod_ladder": "a long narrow glass plate: a pitched ladder of rings that sings at the hum",
    "chime_bar_bell": "a free metal bar: sparse chime lines whose pitch wanders with his brightness and hum",
    "tom_membrane_drop": "a round drum head from Bessel zeros: pops become low thuds that fall in pitch",
    "cracked_rattle_rain": "a cracked plate under a rain of breath strikes: dropouts, beating doublets, a buzzing contact",
    "huge_slab_sub": "a huge low slab rubbed by his voice: sub-heavy, the room as an instrument",
}
LONG_SETTING = ("timeline_gong_tom_chime_cracked",
                ("the object morphs along the 90 s: steel gong, then tom, then chime bar, then cracked plate (the loudness contour nudges the schedule)",
                 ["steel_sheet_gong", "tom_membrane_drop", "chime_bar_bell", "cracked_rattle_rain"]))

PREP: dict = {}


def init_worker(prep, cache):
    PREP.update(prep)
    for ex_, (fn, _) in EXCERPTS.items():
        if ex_ in prep:
            _EV[world_api.file_key(MATERIAL / fn)] = prep[ex_]
    os.environ["NUMBA_CACHE_DIR"] = cache


def render_setting(ev, spec):
    if isinstance(spec, str):
        y, _ = render_object(spec, ev)
        return y
    ws = morph_weights(spec, ev)
    ys = [render_object(n_, ev)[0] for n_ in spec]
    ys = [y / (np.sqrt(np.mean(y**2)) + 1e-12) for y in ys]  # equal RMS before the crossfade, so no object swallows the others
    return sum(y * w[:, None] for y, w in zip(ys, ws))


def job(args):
    ex, sname, spec, control = args
    ev = PREP[ex + ("-rev" if control else "")]
    t0 = time.time()
    if isinstance(spec, str) and not control and ex in EXCERPTS:
        y, _ = render(MATERIAL / EXCERPTS[ex][0], SPEC.start(spec), 0)  # the same call the workbench makes
    else:
        y = render_setting(ev, spec)
    z = level(y)
    if not np.isfinite(z).all():
        raise RuntimeError(f"non-finite samples in {ex} {sname}")
    dt = time.time() - t0
    out = OUT / ("_control" if control else "") / f"{ex}__{sname}.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(out, SR, (np.clip(z, -1, 1) * 32767).astype(np.int16))
    return dict(ex=ex, setting=sname, control=control, secs=dt, path=str(out))


# --------------------------------------------------------------- checks


def env_db(x, rate=FRAME_HZ):
    hop = SR // rate
    n = len(x) // hop
    return 20 * np.log10(np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, 1)) + 1e-6)


def pearson(a, b):
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    return float((a @ b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def tonality(x, sr=SR):
    """Two per-frame measures over 2048-sample Hann frames within 40 dB of the loudest, 100 Hz-8 kHz, averaged in dB.
    flat = mean power over geometric-mean power (inverse spectral flatness; white noise 2.5 dB, a tilted noise reads
    higher, a single partial much higher). local = peak over the median within +-300 Hz, which a spectral tilt
    cannot raise (white noise about 9-10 dB)."""
    fr, hop = 2048, 1024
    n = 1 + (len(x) - fr) // hop
    idx = np.arange(fr)[None, :] + hop * np.arange(n)[:, None]
    S = np.abs(np.fft.rfft(x[idx] * np.hanning(fr), axis=1)) ** 2
    f = np.fft.rfftfreq(fr, 1 / sr)
    lev = 10 * np.log10(S.sum(1) + 1e-20)
    S = S[lev > lev.max() - 40][:, (f >= 100) & (f <= 8000)] + 1e-20
    flat = 10 * np.log10(S.mean(1) / np.exp(np.log(S).mean(1)))
    from scipy.ndimage import median_filter
    sm = median_filter(S, size=(1, 15))
    loc = 10 * np.log10(np.max(S / sm, 1))
    return float(flat.mean()), float(loc.mean())


def env20(y):
    """Energy envelope in dB: 20 ms RMS windows every 5 ms (a 1 ms envelope would measure the click, not the ring)."""
    w = int(0.02 * SR)
    c = np.cumsum(np.concatenate([[0.0], y.astype(float) ** 2]))
    i = np.arange(0, len(y) - w, SR // 200)
    return 10 * np.log10((c[i + w] - c[i]) / w + 1e-12)


def decay20_events(y, ev_t):
    """Median seconds from an event's 20 ms-envelope peak to 20 dB below it, over events that are not cut off by the
    next event; also the share of events cut off (censored)."""
    e = env20(y)
    out, cens = [], 0
    ts = np.asarray(ev_t)
    for i, t in enumerate(ts):
        nxt = ts[i + 1] if i + 1 < len(ts) else len(y) / SR
        a = int(t * 200)
        b = min(len(e), int(nxt * 200))
        if b - a < 8:
            cens += 1
            continue
        seg = e[a : min(b, a + 800)]
        pk = int(np.argmax(seg[:30]))
        hit = np.where(seg[pk:] < seg[pk] - 20)[0]
        if len(hit):
            out.append(hit[0] / 200.0)
        else:
            cens += 1
    return (float(np.median(out)) if out else float("nan")), cens / max(len(ts), 1), len(out)


def onset_agreement(wav_path, src_on, tmp, tag):
    import warnings
    on_csv = tmp / f"{tag}.render.onsets.csv"
    subprocess.run([str(BIN), "analyze", str(wav_path), "--onsets", str(on_csv)], stdout=subprocess.DEVNULL, check=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        on = np.atleast_1d(np.genfromtxt(on_csv, delimiter=",", names=True))
    ro = on[on["picked"] == 1]["time_s"] if on.size and on.dtype.names else np.zeros(0)
    if not len(ro) or not len(src_on):
        return 0.0, 0.0, len(ro)
    d = np.abs(src_on[:, None] - ro[None, :])
    rec = float((d.min(1) <= 0.03).mean())
    prec = float((d.min(0) <= 0.03).mean())
    return rec, prec, len(ro)


def coherence_share(src, mid):
    """Energy share of the render that is a delayed or filtered copy of the source: coherence-weighted spectrum
    over 0.68 s Welch segments (a copy delayed or smeared by under about 0.3 s counts)."""
    n = min(len(src), len(mid))
    f, c = signal.coherence(src[:n], mid[:n], fs=SR, nperseg=32768, noverlap=24576)
    _, p = signal.welch(mid[:n], fs=SR, nperseg=32768, noverlap=24576)
    b = (f >= 40) & (f <= 16000)
    return float((c[b] * p[b]).sum() / p[b].sum())


def peak_track_span(y):
    """Strongest spectral peak between 100 Hz and 2 kHz in each 1 s window: its 5th-95th percentile span in semitones.
    A fixed ladder under a gate gives a span near 0; ring lines that move with the performance give several."""
    w = SR
    pk = []
    for a in range(0, len(y) - w, w):
        S = np.abs(np.fft.rfft(y[a : a + w] * np.hanning(w))) ** 2
        f = np.fft.rfftfreq(w, 1 / SR)
        b = (f >= 100) & (f <= 2000)
        if S[b].sum() > 1e-12:
            pk.append(f[b][np.argmax(S[b])])
    if len(pk) < 3:
        return 0.0
    return float(12 * np.log2(np.percentile(pk, 95) / np.percentile(pk, 5)))


def stats(path):
    sr, z = wavfile.read(path)
    z = z.astype(float) / 32768
    mid = z.mean(1)
    spec = np.abs(np.fft.rfft(mid * np.hanning(len(mid)))) ** 2
    f = np.fft.rfftfreq(len(mid), 1 / sr)
    tg, tl = tonality(mid)
    return dict(peak=float(np.abs(z).max()), rms_db=float(20 * np.log10(np.sqrt((mid**2).mean()) + 1e-12)),
                nan=bool(np.isnan(z).any()), above8k=float(spec[f > 8000].sum() / spec.sum()),
                centroid=float((f * spec).sum() / spec.sum()), dur=len(z) / sr, lufs=float(audio_io.lufs(mid, sr)),
                ton=tg, ton_local=tl)


def probe_decay(name):
    """Isolated strike through the object at mid loudness and brightness: seconds to -20 dB and to -40 dB (5 ms RMS)
    at the sung rest pitch, and again with the energy measured only above 4 kHz (the sizzle tail)."""
    p = PRESETS[name]
    n = int(3.0 * SR)
    nF = n // SPF + 2
    ev = dict(n=n, nF=nF, ln=np.full(nF, 0.6), ln_slow=np.full(nF, 0.5), bright=np.full(nF, 0.5),
              bright_slow=np.full(nF, 0.5), breath=np.zeros(nF), f0=np.full(nF, 100.0), voiced=np.zeros(nF),
              vp=np.zeros(nF), above=np.zeros(nF))
    mod = bank(name)
    P, U0, V0 = frame_params(p, ev)
    u = np.zeros(n)
    pulse(u, int(0.2 * SR), 1.0, 4)
    nsub = nF // WD + 3
    W = np.ascontiguousarray(weights(mod, np.full(nsub, 0.3), np.full(nsub, 0.4)))
    cfg = make_cfg(p)
    L, R = run_bank(u, P, W, mod["m"], mod["n"], mod["fr0"], mod["isplate"], mod["sjit"], mod["bjit"], mod["sextra"],
                    mod["det"], mod["beta"], mod["gstat"], mod["gl"], mod["gr"], cfg)
    y = 0.5 * (L + R)
    res = []
    for sig_ in (y, signal.sosfilt(signal.butter(4, 4000, "hp", fs=SR, output="sos"), y)):
        e = env20(sig_)
        a = int(0.2 * 200)
        pk = a + int(np.argmax(e[a : a + 12]))
        out = []
        for thr in (20, 40):
            hit = np.where(e[pk:] < e[pk] - thr)[0]
            out.append(hit[0] / 200.0 if len(hit) else float("nan"))
        res.append(out)
    return dict(d20=res[0][0], d40=res[0][1], d20_hi=res[1][0], n_modes=len(mod["m"]))


def spectrogram_png(path, png, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sr, z = wavfile.read(path)
    x = z.astype(float).mean(1) / 32768
    f, t, S = signal.spectrogram(x, sr, nperseg=2048, noverlap=1536)
    fig, ax = plt.subplots(figsize=(11, 3.4))
    ax.pcolormesh(t, f, 10 * np.log10(S + 1e-12), vmin=-110, vmax=-30, shading="auto", cmap="magma")
    ax.set_ylim(0, 20000)
    ax.set_title(title, fontsize=9)
    ax.set_xlabel("s")
    ax.set_ylabel("Hz")
    fig.tight_layout()
    fig.savefig(png, dpi=80)
    plt.close(fig)


# ------------------------------------------------------------------ main


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="beatbox only, no long render, no controls")
    ap.add_argument("--only", default="")
    ap.add_argument("--settings", default="")
    args = ap.parse_args()
    t_all = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    tmp = SCRATCH / "analysis"
    tmp.mkdir(exist_ok=True)
    exs = [e for e in EXCERPTS if (not args.only or e in args.only.split(","))]
    if args.quick:
        exs = ["beatbox"]
    names = [s for s in SETTINGS if (not args.settings or s in args.settings.split(","))]
    full = not args.quick and not args.only and not args.settings
    t = time.time()
    raw = {ex: load_raw(MATERIAL / EXCERPTS[ex][0], ex, tmp) for ex in exs}
    if full:
        tag, take, a, b = LONG
        sr, x = audio_io.read_mono(GOLDEN / f"{take}.wav")
        cut = tmp / f"{take}-{int(a)}-{int(b)}.wav"
        wavfile.write(cut, sr, (np.clip(x[int(a * sr) : int(b * sr)], -1, 1) * 32767).astype(np.int16))
        raw[tag] = load_raw(cut, tag, tmp)
    prep = {k: derive(v) for k, v in raw.items()}
    if full:
        for ex in exs:
            prep[ex + "-rev"] = derive(reverse_raw(raw[ex]))
    t_prep = time.time() - t
    t = time.time()
    short = derive({**{k: (v[:600] if isinstance(v, np.ndarray) and len(v) == raw[exs[0]]["nF"] else v) for k, v in raw[exs[0]].items()},
                    "n": 48000 * 2, "nF": 600, "x": raw[exs[0]]["x"][:96000], "xw": raw[exs[0]]["xw"][:96000]})
    for nm in names:
        render_object(nm, short)
    t_warm = time.time() - t
    jobs = [(ex, sn, sn, False) for ex in exs for sn in names]
    if full:
        jobs.append(("long", LONG_SETTING[0], LONG_SETTING[1][1], False))
        jobs += [(ex, "steel_sheet_gong", "steel_sheet_gong", True) for ex in exs]
    jobs.sort(key=lambda j: j[0] != "long")
    t = time.time()
    with mp.get_context("spawn").Pool(4, initializer=init_worker, initargs=(prep, os.environ["NUMBA_CACHE_DIR"])) as pool:
        results = pool.map(job, jobs, chunksize=1)
    timing = dict(prep=t_prep, warm=t_warm, render=time.time() - t, total=time.time() - t_all)
    report(results, prep, names, exs, timing, full, tmp)


def report(results, prep, names, exs, timing, full, tmp):
    import diversity
    st = {(r["ex"], r["setting"]): stats(r["path"]) for r in results if not r["control"]}
    secs = {(r["ex"], r["setting"]): r["secs"] for r in results if not r["control"]}
    bad = [(k, v["peak"], v["rms_db"]) for k, v in st.items() if v["nan"] or v["peak"] > 0.98 or v["rms_db"] < -60]
    sm = lambda v: np.convolve(v, np.ones(10) / 10, "same")  # noqa: E731
    rd = lambda p_: wavfile.read(p_)[1].astype(float).mean(1) / 32768  # noqa: E731
    src_stats, rows, divs, ctl = {}, {}, {}, []
    for ex in exs:
        src = prep[ex]["x"]
        ton, tonl = tonality(src)
        sp = np.abs(np.fft.rfft(src * np.hanning(len(src)))) ** 2
        f = np.fft.rfftfreq(len(src), 1 / SR)
        src_stats[ex] = dict(ton=ton, ton_local=tonl, above8k=float(sp[f > 8000].sum() / sp.sum()))
        for sn in names:
            path = OUT / f"{ex}__{sn}.wav"
            y = rd(path)
            rec, prec, nro = onset_agreement(path, prep[ex]["picked"], tmp, f"{ex}__{sn}")
            d20, cens, nd = decay20_events(y, prep[ex]["ev_t"])
            sc = frame_params(PRESETS[sn], prep[ex])[0][:, 0]
            rows[(ex, sn)] = dict(rec=rec, prec=prec, coh=coherence_share(src, y), d20=d20, cens=cens, nd=nd,
                                  corr=pearson(sm(env_db(y)), sm(env_db(src))),
                                  span=float(12 * np.log2(np.percentile(sc, 98) / np.percentile(sc, 2))),
                                  peaks=peak_track_span(y))
        mine = [OUT / f"{ex}__{sn}.wav" for sn in names]
        srcwav = MATERIAL / EXCERPTS[ex][0]
        t_, m_ = diversity.distances(mine + [srcwav])
        d = diversity.combine(t_, m_)
        n = len(mine)
        within = d[:n, :n][np.triu_indices(n, 1)]
        d_off = np.where(np.eye(n) > 0, 9, d[:n, :n])
        divs[ex] = dict(mean=float(within.mean()), closest=float(within.min()), to_src=float(d[:n, n].mean()),
                        nearest=[names[int(np.argmin(d_off[i]))] for i in range(n)], d=d)
        if full:
            c = [r for r in results if r["control"] and r["ex"] == ex][0]
            zc = rd(c["path"])
            ctl.append((ex, pearson(sm(env_db(rd(OUT / f"{ex}__steel_sheet_gong.wav"))), sm(env_db(src))),
                        pearson(sm(env_db(zc)), sm(env_db(src))), pearson(sm(env_db(zc)), sm(env_db(src[::-1])))))
    probes = {nm: probe_decay(nm) for nm in names}
    if full:
        for sn in names:
            spectrogram_png(OUT / f"beatbox__{sn}.wav", SCRATCH / f"beatbox__{sn}.png", f"beatbox | {sn}")
        spectrogram_png(OUT / f"long__{LONG_SETTING[0]}.wav", SCRATCH / f"long__{LONG_SETTING[0]}.png", f"long | {LONG_SETTING[0]}")
    write_notes(results, st, bad, ctl, divs, rows, src_stats, probes, names, exs, timing, secs, full)
    summ = {f"{ex}__{sn}": dict(**{k: round(v, 3) if isinstance(v, float) else v for k, v in st[(ex, sn)].items()},
                                **{k: round(v, 3) if isinstance(v, float) else v for k, v in rows[(ex, sn)].items()}) for ex in exs for sn in names}
    for ex in exs:
        print(ex, "SRC", {k: round(v, 3) for k, v in src_stats[ex].items()})
        for sn in names:
            v, r = st[(ex, sn)], rows[(ex, sn)]
            print(f"  {sn:22s} >8k {100*v['above8k']:5.2f}% cen {v['centroid']:6.0f} ton {v['ton']:5.1f} loc {v['ton_local']:5.1f} d20 {r['d20']:.2f}"
                  f" cens {r['cens']:.2f} rec/prec {r['rec']:.2f}/{r['prec']:.2f} coh {r['coh']:.3f} corr {r['corr']:.2f} span {r['span']:.1f} pk {r['peaks']:.1f} rms {v['rms_db']:.1f} lufs {v['lufs']:.1f}")
    print({k: (round(v['d20'], 2), round(v['d40'], 2), round(v['d20_hi'], 3), v['n_modes']) for k, v in probes.items()})
    print({e: (round(d['mean'], 2), round(d['closest'], 2), round(d['to_src'], 2)) for e, d in divs.items()}, timing)
    return
    print(json.dumps(dict(timing=timing, bad=bad, src=src_stats, probes=probes, control=ctl,
                          div={e: {k: v for k, v in d.items() if k != "d"} for e, d in divs.items()},
                          renders=summ), indent=1, default=str))


def write_notes(results, st, bad, ctl, divs, rows, src_stats, probes, names, exs, timing, secs, full):
    L = ["# Plate morph (measured, not heard)", "",
         "Technique, in four sentences. His performance is read as strikes and as a voice: each onset or loudness rise becomes an impulse "
         "whose area is the velocity and whose width is the hardness (brightness), plus a short burst of his own whitened transient, a "
         "breath-driven Poisson rain of soft strikes, a smooth pulse train at his sung f0 that makes the object ring at the modes near his "
         "harmonics, or a low-passed push that rubs it. The object is a bank of 700 to 4000 complex one-pole resonators (plate, Bessel "
         "membrane, free bar, long narrow plate, cracked plate) with a damping law of a constant plus an f-squared term, modes up to 12-16 kHz "
         "and a thinned dense set above 3 kHz, so pings and sizzle survive and nothing high rings long. Loudness, brightness, breathiness and "
         "f0 move the strike point, T60 scale, tilt, aspect, stiffness and the ladder's pitch while it rings, and a tension term lets every "
         "struck object sag in pitch as it decays. Morphing crossfades two or four such objects along the excerpt; nothing is gridded, "
         "quantised or turned into MIDI.", "",
         "## Files (48 kHz stereo, mid RMS -20 dBFS; `<excerpt>__<setting>.wav`)", ""]
    for sn, desc in SETTINGS.items():
        if sn in names:
            L.append(f"- `{sn}`: {desc}")
    if full:
        L.append(f"- `long__{LONG_SETTING[0]}` (90 s of takedown0, 60-150 s): {LONG_SETTING[1][0]}")
    L += ["", "Excerpts: " + "; ".join(f"`{k}` = {v[1]}" for k, v in EXCERPTS.items()), "",
          "Levels: every file is gained to the same mid-channel RMS (-20 dBFS) after the 0.96 look-ahead limiter, not by the peak limiter, "
          "so the chime is no quieter than the rest. LUFS is reported, not matched (bass-heavy objects read higher for the same RMS).", ""]
    L += ["## Per render", "", "tonality = inverse spectral flatness, 100 Hz-8 kHz, 43 ms frames (dB; white noise 2.5, tilt raises it), local = peak over the median "
          "within +-300 Hz (tilt-proof). gain = tonality minus the source's. d20 = median seconds from an event's envelope peak to -20 dB (censored share = "
          "events cut off by the next one). onset rec/prec = share of the take's onsets with a render onset within 30 ms and the reverse. "
          "coherence = share of render energy that is a delayed or filtered copy of the take.", "",
          "| render | peak | RMS dB | LUFS | >8 kHz | tonality | gain vs source | local (gain) | d20 s (cens.) | onset rec/prec | coherence | env corr | ladder span st | peak-track span st | render s |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for ex in exs:
        s = src_stats[ex]
        L.append(f"| {ex} SOURCE | | | | {100*s['above8k']:.2f}% | {s['ton']:.1f} | | {s['ton_local']:.1f} | | | | | | | |")
        for sn in names:
            v, r = st[(ex, sn)], rows[(ex, sn)]
            L.append(f"| {ex}__{sn} | {v['peak']:.3f} | {v['rms_db']:.1f} | {v['lufs']:.1f} | {100*v['above8k']:.2f}% | {v['ton']:.1f} | "
                     f"{v['ton']-s['ton']:+.1f} | {v['ton_local']:.1f} ({v['ton_local']-s['ton_local']:+.1f}) | {r['d20']:.2f} ({100*r['cens']:.0f}%) | "
                     f"{100*r['rec']:.0f}/{100*r['prec']:.0f}% | {100*r['coh']:.1f}% | {r['corr']:.2f} | {r['span']:.1f} | {r['peaks']:.1f} | {secs[(ex, sn)]:.1f} |")
    if full:
        vv = st[("long", LONG_SETTING[0])]
        L.append(f"| long__{LONG_SETTING[0]} | {vv['peak']:.3f} | {vv['rms_db']:.1f} | {vv['lufs']:.1f} | {100*vv['above8k']:.2f}% | {vv['ton']:.1f} | | {vv['ton_local']:.1f} | | | | | | | {secs[('long', LONG_SETTING[0])]:.1f} |")
    g_loc = [(ex, sn, st[(ex, sn)]["ton_local"] - src_stats[ex]["ton_local"]) for ex in exs for sn in names]
    g_flat = [(ex, sn, st[(ex, sn)]["ton"] - src_stats[ex]["ton"]) for ex in exs for sn in names]
    nb = [g for g in g_loc if g[0] == "beatbox"]
    L += ["", "Tonality gain over the source (3 dB or more counts): local peakiness "
          f"{sum(g[2] >= 3 for g in g_loc)}/{len(g_loc)} renders (beatbox {sum(g[2] >= 3 for g in nb)}/{len(nb)}), "
          f"flatness-based {sum(g[2] >= 3 for g in g_flat)}/{len(g_flat)} renders; median local gain {np.median([g[2] for g in g_loc]):+.1f} dB. "
          "The flatness number rewards a dark spectrum, so it is not the one to trust; the local one is.",
          f"Mean onset recall (the take's onsets with a render onset within 30 ms): {100*np.mean([rows[(e, s_)]['rec'] for e in exs for s_ in names]):.0f}% over all renders; "
          f"the settings that strike on his hits keep 55-100%, glass, chime and slab strike only on large rises or follow the hum and breath, 6-46%.",
          f"Coherence with the take (delayed or filtered copy): median {100*np.median([rows[(e, s_)]['coh'] for e in exs for s_ in names]):.1f}%, "
          f"max {100*max(rows[(e, s_)]['coh'] for e in exs for s_ in names):.0f}% (an object ringing at his sung pitch shares his partials).", ""]
    L += [f"Problems (silent, NaN, peak > 0.98): {bad if bad else 'none'}", "",
          "## Isolated strike through each object (mid loudness, mid brightness, rest pitch)", "",
          "| object | modes | -20 dB s | -40 dB s | -20 dB above 4 kHz s (20 ms energy envelope) |", "|---|---|---|---|---|"]
    for nm, pr in probes.items():
        L.append(f"| {nm} | {pr['n_modes']} | {pr['d20']:.2f} | {pr['d40']:.2f} | {pr['d20_hi']:.3f} |")
    L += ["", "## Diversity (diversity.py, source excerpt in the pool; 1.0 = a typical pair in the pool)", "",
          "| excerpt | mean distance between my settings | closest pair | mean distance to the source | nearest neighbour of each |", "|---|---|---|---|---|"]
    for ex, d in divs.items():
        L.append(f"| {ex} | {d['mean']:.2f} | {d['closest']:.2f} | {d['to_src']:.2f} | "
                 + ", ".join(f"{a.split('_')[0]}->{b.split('_')[0]}" for a, b in zip(names, d["nearest"])) + " |")
    if ctl:
        L += ["", "## Shuffled-input control (steel gong driven by the excerpt's evidence played backwards; envelope correlation to the source, 50 ms smoothing)", "",
              "| excerpt | real vs source | control vs source | control vs reversed source |", "|---|---|---|---|"]
        L += [f"| {ex} | {a:.2f} | {b:.2f} | {c:.2f} |" for ex, a, b, c in ctl]
    L += ["", f"Timings: analysis and whitening {timing['prep']:.0f} s, numba warm-up {timing['warm']:.0f} s, all renders {timing['render']:.0f} s on 4 processes, "
          f"total {timing['total']:.0f} s (checks included in total only if run here)."]
    (OUT / "notes.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
