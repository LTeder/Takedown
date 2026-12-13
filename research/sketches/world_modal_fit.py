"""Every mouth hit refitted as a struck inharmonic object, then pushed from the fit toward glass, steel, bell and plate.

    cd research && uv run python sketches/world_modal_fit.py [--quick]

Analysis by synthesis. Each onset the analyser picks is cut out (20 to 400 ms, ending early at the next onset or
when the energy has fallen 50 dB). Its tail is fitted by a bank of damped sinusoids: spectral peaks from a
zero-padded long STFT, decay by regression on the demodulated peak, then a bounded least-squares polish of
frequency, amplitude and decay against the log-magnitude spectrogram. The fit is K modes (f, A, t60), a
20-band noise residual and the first 3 to 10 ms of the real transient, which is kept as the strike and also
drives the resonators. The fitted vector is then pushed along axes (material law toward stiff string, free bar,
plate or bell with an overshooting alpha; per-mode decay tilt; amplitude contrast; pitch snap to the hum's key;
detuned unison pairs; a one-sided contact spring on the lowest mode) and rendered as a bank of two-pole
resonators in numba, at the sample the hit was made. Hums are fitted by additive partial tracking and
resynthesised with the same material axes as time-varying stretch factors. Nothing is on a grid; no notes.

Measured, not heard. Output: out/sketches/worlds/modal-fit/ (WAVs, notes.md, metrics.json).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numba as nb
import numpy as np
from scipy import signal
from scipy.io import wavfile
from scipy.ndimage import uniform_filter1d
from scipy.optimize import least_squares

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diversity  # noqa: E402
import precheck  # noqa: E402
import render  # noqa: E402

nb.set_num_threads(4)
ROOT = HERE.parent
BIN = ROOT.parent / "target" / "release" / "takedown"
OUT = ROOT / "out" / "sketches" / "worlds" / "modal-fit"
WORK = OUT / "_work"
PNG = OUT / "_png"
MATERIAL = ROOT / "out" / "sketches" / "worlds" / "_material"
GOLDEN = ROOT / "data" / "golden"
SR = 48000
CEIL = 18000.0  # default mode ceiling: the take itself carries 1 to 4% above 8 kHz, so nothing below 16 kHz is cut
FIT_TOP = 16000.0
NB = 24  # noise-layer bands, 100 Hz to 20 kHz
EDGES = np.geomspace(100, 20000, NB + 1)
K_MAX = 24
SEED = 20261212
TWO_PI = 2.0 * np.pi

EXCERPTS = [
    ("takedown0-65-90", "steady beatbox"),
    ("takedown1-28-53", "hum / sung"),
    ("takedown1-152-180", "abstract / breathy"),
    ("takedown0-149-179", "dense mixed"),
]
LONG = ("takedown0-65-155", "takedown0", 65.0, 155.0)

# ------------------------------------------------------------------------------------------ material laws


def law_stiff(n, b=0.004):
    return n * np.sqrt(1.0 + b * n * n)


def law_bar(n):
    return np.where(n <= 1, 1.0, ((n + 0.5) / 1.506) ** 2)


_PLATE = np.sort(np.array([i * i + (j / 1.31) ** 2 for i in range(1, 13) for j in range(1, 13)]))
_PLATE = _PLATE / _PLATE[0]


def law_plate(n):
    return _PLATE[np.clip(n.astype(int) - 1, 0, len(_PLATE) - 1)]


def law_bell(n):
    head = np.array([1.0, 2.0, 2.4, 3.0, 4.0])
    tail = 4.0 + 1.15 * np.maximum(n - 5.0, 0.0) ** 1.05 + 1.0 * (n > 5)
    return np.where(n <= 5, head[np.clip(n.astype(int) - 1, 0, 4)], tail)


# material table: (law, decay scale, decay tilt, contrast bonus). Order is the walk: latex, wood, steel, glass, bell.
MATERIALS = [
    ("latex", law_stiff, 0.30, 1.6),
    ("wood", law_bar, 0.50, 1.35),
    ("steel", law_plate, 1.50, 1.0),
    ("glass", law_bar, 2.10, 0.75),
    ("bell", law_bell, 2.70, 1.1),
]
N_MAT = len(MATERIALS)


def _weights(m: np.ndarray) -> np.ndarray:
    """Triangular weights over the material list for a position m in [0, N_MAT-1]. Shape (T, N_MAT)."""
    m = np.clip(np.atleast_1d(m).astype(float), 0, N_MAT - 1)
    k = np.arange(N_MAT)[None, :]
    return np.clip(1.0 - np.abs(m[:, None] - k), 0.0, 1.0)


def log_target(m: np.ndarray, n: np.ndarray) -> np.ndarray:
    """Blended log law ratio, shape (T, len(n)), for ranks n (>=1)."""
    w = _weights(m)
    laws = np.stack([np.log(np.maximum(mat[1](n.astype(float)), 1.0)) for mat in MATERIALS])  # (N_MAT, len n)
    return w @ laws


def decay_profile(md: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-position decay scale and tilt, faded in with alpha so that alpha=0 leaves the fitted decay alone."""
    w = _weights(md)
    ts = np.exp(w @ np.log([mat[2] for mat in MATERIALS]))
    tl = w @ np.array([mat[3] for mat in MATERIALS])
    a = np.clip(alpha, 0.0, 1.2)
    return np.exp(a * np.log(ts)), 1.0 + a * (tl - 1.0)


# ---------------------------------------------------------------------------------------- numba kernels


@nb.njit(cache=True)
def k_bank(drive, f, a, d, n_out, sr, skip0, out):
    """Two-pole resonators driven by the strike. Impulse response of mode k is a_k e^{-d_k t} sin(w t)."""
    for k in range(skip0, len(f)):
        w = 2.0 * np.pi * f[k] / sr
        r = np.exp(-d[k] / sr)
        c = 2.0 * r * np.cos(w)
        r2 = r * r
        b = a[k] * np.sin(w)
        y1 = 0.0
        y2 = 0.0
        for n in range(n_out):
            x = drive[n] if n < len(drive) else 0.0
            y = c * y1 - r2 * y2 + b * x
            out[n] += y
            y2 = y1
            y1 = y


@nb.njit(cache=True)
def k_contact(drive, f, a, d, gap, n_out, sr, out):
    """Lowest mode with a one-sided stiff spring (an obstacle at +gap): buzzes when struck hard, clean when soft."""
    w = 2.0 * np.pi * f
    dt = 1.0 / sr
    wc = min(6.0 * w, 1.1 * sr)
    kc = wc * wc
    cc = 2.0 * 0.05 * wc
    x = 0.0
    v = 0.0
    for n in range(n_out):
        if n < len(drive):
            v += a * w * drive[n]
        acc = -w * w * x - 2.0 * d * v
        if x > gap:
            acc -= kc * (x - gap) + cc * v
        v += dt * acc
        x += dt * v
        out[n] += x


@nb.njit(cache=True)
def k_partials(n_samples, hop, freq, amp, uni, sr, out):
    """Additive bank. freq, amp: (H, T) per frame (hop samples apart), linearly interpolated per sample.
    uni: (H,) detune in cents for a second oscillator of each partial (0 = none)."""
    H, T = freq.shape
    for h in range(H):
        ph1 = 0.0
        ph2 = 0.5 * h
        ratio2 = 2.0 ** (uni[h] / 1200.0)
        g2 = 0.0
        g1 = 1.0
        if uni[h] != 0.0:
            g1 = 0.7071
            g2 = 0.7071
        for n in range(n_samples):
            p = n / hop
            i = int(p)
            if i >= T - 1:
                i = T - 2
            fr = p - i
            f = freq[h, i] * (1.0 - fr) + freq[h, i + 1] * fr
            a = amp[h, i] * (1.0 - fr) + amp[h, i + 1] * fr
            ph1 += 2.0 * np.pi * f / sr
            v = g1 * np.sin(ph1)
            if g2 > 0.0:
                ph2 += 2.0 * np.pi * f * ratio2 / sr
                v += g2 * np.sin(ph2)
            out[n] += a * v


# ----------------------------------------------------------------------------------------- evidence


def load_excerpt(name: str, wav: Path):
    sr, x = render.read_mono(wav)
    assert sr == SR, sr
    fr, picked = precheck.analyze(BIN, wav, WORK)
    scale = 0.3 / (np.percentile(np.abs(x), 99.9) + 1e-12)  # normalise before fitting: the breath excerpt is -48 dB
    return {"name": name, "x": x * scale, "fr": fr, "picked": picked}


def hum_key(fr: np.ndarray):
    """Root pitch class (as Hz near 110) from frames that are confidently voiced, or None if there are too few."""
    ok = (fr["voiced"] == 1) & (fr["voiced_p"] >= 0.7) & (fr["f0_hz"] > 60) & (fr["f0_hz"] < 800) & (fr["above_floor_db"] > 15)
    if ok.sum() < 60:
        return None
    midi = 69 + 12 * np.log2(fr["f0_hz"][ok] / 440.0)
    pcs = np.round(midi).astype(int) % 12
    hist = np.bincount(pcs, minlength=12) + 0.5 * (np.bincount((pcs + 1) % 12, minlength=12) + np.bincount((pcs - 1) % 12, minlength=12))
    root = int(np.argmax(hist))
    return float(440.0 * 2 ** ((root - 9) / 12.0) * 2 ** 0)  # Hz of that pitch class in the octave around A4->wrap below


def scale_notes_hz(root_hz: float) -> np.ndarray:
    """Minor pentatonic on the hum's root, as a log-frequency grid across 5 Hz..20 kHz."""
    base = np.array([0, 3, 5, 7, 10])
    out = []
    for octv in range(-9, 6):
        for s in base:
            out.append(root_hz * 2 ** (octv + s / 12.0))
    return np.array(out)


def snap_to(freq: float, grid: np.ndarray) -> float:
    return float(grid[np.argmin(np.abs(np.log(grid / freq)))])


# ------------------------------------------------------------------------------------------- segmentation


def segment(x: np.ndarray, onsets: np.ndarray, fr: np.ndarray):
    """Cut an event per picked onset. Returns dicts with start, end and the frame span."""
    sos = signal.butter(2, 200, "hp", fs=SR, output="sos")
    xh = signal.sosfilt(sos, x)
    env = np.sqrt(uniform_filter1d(xh * xh, int(0.005 * SR)) + 1e-18)
    n = len(x)
    evs = []
    starts = []
    for s0 in onsets:
        a, b = max(0, s0 - int(0.015 * SR)), min(n, s0 + int(0.015 * SR))
        loc = np.abs(xh[a:b])
        k = int(np.argmax(loc >= 0.2 * loc.max()))
        starts.append(max(0, a + k - int(0.0008 * SR)))
    for i, s in enumerate(starts):
        nxt = starts[i + 1] - int(0.002 * SR) if i + 1 < len(starts) else n
        end = min(s + int(0.4 * SR), nxt, n)
        pk = s + int(np.argmax(env[s : min(n, s + int(0.04 * SR))]))
        below = np.flatnonzero(env[pk:end] < env[pk] * 10 ** (-50 / 20))
        if below.size:
            end = min(end, pk + int(below[0]))
        if end - s < int(0.02 * SR):
            end = min(s + int(0.02 * SR), n)
        if end - s < int(0.006 * SR):
            continue
        f0 = int(s / SR * 200)
        frs = slice(max(0, f0 - 1), min(len(fr), f0 + 4))
        if np.max(fr["above_floor_db"][frs]) < 6.0:  # SNR gate: below the noise floor there is nothing to fit
            continue
        evs.append({"s": s, "e": end, "frs": frs})
    return evs


# -------------------------------------------------------------------------------------------- fitting


def hann_kernel(delta):
    den = 1.0 - delta * delta
    near = np.abs(den) < 1e-3
    safe = np.where(near, 1.0, den)
    return np.where(near, 0.5, np.abs(np.sinc(delta)) / np.abs(safe))


def fit_event(x: np.ndarray, ev: dict, fr: np.ndarray) -> dict:
    s, e = ev["s"], ev["e"]
    seg = x[s:e]
    # strike length from brightness: bright hits strike short and hard, dark ones long and soft
    w0 = seg[: int(0.03 * SR)]
    spec = np.abs(np.fft.rfft(w0 * np.hanning(len(w0)), 4096)) ** 2
    fq = np.fft.rfftfreq(4096, 1 / SR)
    cent = float((fq * spec).sum() / (spec.sum() + 1e-30))
    exc_ms = float(np.interp(np.log2(max(cent, 100.0)), [np.log2(500), np.log2(4000)], [10.0, 3.0]))
    exc_n = int(exc_ms * 1e-3 * SR)
    ev.update(cent=cent, exc_n=exc_n, modes=(np.zeros(0), np.zeros(0), np.zeros(0)), stable=0, explained=0.0)

    raw = x[max(0, s - int(0.001 * SR)) : s + exc_n].copy()
    sos = signal.butter(2, 400, "hp", fs=SR, output="sos")
    sol = signal.butter(4, 20000, "lp", fs=SR, output="sos")
    raw = signal.sosfilt(sol, signal.sosfilt(sos, raw))
    taper = np.ones(len(raw))
    h = len(raw) // 2
    taper[h:] = 0.5 * (1 + np.cos(np.pi * np.arange(len(raw) - h) / max(1, len(raw) - h)))
    taper[: int(0.0005 * SR)] *= np.linspace(0, 1, int(0.0005 * SR))
    raw *= taper
    level_db = 20 * np.log10(np.sqrt(np.mean(seg[: int(0.02 * SR)] ** 2)) + 1e-12)
    short = (e - s) < int(0.015 * SR) or np.abs(raw).max() < 1e-4
    if short:  # fallback: half-sine, wider when softer
        wms = float(np.interp(level_db, [-45, -10], [6.0, 1.5]))
        n = max(8, int(wms * 1e-3 * SR))
        raw = np.sin(np.pi * np.arange(n) / n) * 0.3
    E = np.abs(np.fft.rfft(raw, 8192))
    ef = np.fft.rfftfreq(8192, 1 / SR)
    band = (ef > 300) & (ef < 6000)
    gain = np.sqrt(np.mean(E[band] ** 2)) + 1e-12
    ev["strike"] = raw
    ev["drive"] = raw / gain
    ev["level_db"] = float(level_db)

    tail = x[s + exc_n : e]
    W = min(len(tail), int(0.03 * SR))
    ev["tail_rms"] = float(np.sqrt(np.mean(tail[:W] ** 2)) + 1e-12) if W > 8 else 0.0
    ev["win"] = max(W, 0)
    if len(tail) < int(0.012 * SR):
        ev["noise_env"], ev["noise_rms"], ev["dn"] = np.ones(NB) / np.sqrt(NB), ev["tail_rms"], 80.0
        return ev
    # noise-decay from the broadband envelope of the tail
    hop5 = int(0.005 * SR)
    nfr5 = max(2, len(tail) // hop5)
    rms5 = np.sqrt(np.mean(tail[: nfr5 * hop5].reshape(nfr5, hop5) ** 2, axis=1)) + 1e-9
    tt5 = (np.arange(nfr5) + 0.5) * hop5 / SR
    sl = np.polyfit(tt5, np.log(rms5), 1)[0] if nfr5 >= 3 else -40.0
    dn = float(np.clip(-sl, 18.0, 300.0))

    L = int(np.clip(2 ** np.floor(np.log2(max(len(tail) / 5, 1))), 256, 2048))
    hop = L // 4
    nfr = max(1, (len(tail) - L) // hop + 1)
    pad = np.zeros(max(len(tail), L + (nfr - 1) * hop))
    pad[: len(tail)] = tail
    idx = np.arange(L)[None, :] + hop * np.arange(nfr)[:, None]
    win = np.hanning(L)
    nfft = 8 * L
    X = np.abs(np.fft.rfft(pad[idx] * win, nfft, axis=1))
    df = SR / nfft
    tc = (np.arange(nfr) * hop + L / 2) / SR
    fgrid = np.arange(X.shape[1]) * df
    m0 = X.mean(axis=0)
    db = 20 * np.log10(m0 + 1e-12)
    lo, hi = int(60 / df), int(FIT_TOP / df)
    peaks, props = signal.find_peaks(db[lo:hi], prominence=6.0, distance=max(2, int(1.2 * nfft / L)))
    peaks = peaks + lo
    order = np.argsort(-db[peaks])[:K_MAX]
    peaks = np.sort(peaks[order])
    nb_ = len(peaks)
    sw = win.sum() / 2.0
    f_i, la_i, d_i, good = [], [], [], 0
    for p in peaks:
        # parabolic interpolation of the frequency
        a_, b_, c_ = db[p - 1], db[p], db[p + 1]
        off = 0.5 * (a_ - c_) / (a_ - 2 * b_ + c_ + 1e-12)
        f_i.append((p + off) * df)
        mg = X[:, max(0, p - 1) : p + 2].max(axis=1)
        ok = mg > mg.max() * 10 ** (-40 / 20)
        if ok.sum() >= 3:
            sl2, ic = np.polyfit(tc[ok], np.log(mg[ok]), 1, w=mg[ok] / mg.max())
            d = float(np.clip(-sl2, 4.0, 600.0)) if sl2 < 0 else 12.0
            la_i.append(ic)
            good += int(sl2 < 0)
        else:
            d = 6.9 / 0.12
            la_i.append(np.log(mg.max()) + d * tc[int(np.argmax(mg))])
        d_i.append(d)
    f_i, la_i, d_i = np.array(f_i), np.array(la_i), np.array(d_i)
    explained = 0.0
    if nb_:
        # polish against the log-magnitude spectrogram on the bins near the peaks
        HW = int(2.5 * nfft / L)
        bins = np.unique(np.concatenate([np.arange(max(lo, p - HW), min(X.shape[1] - 1, p + HW + 1), 4) for p in peaks]))
        fb = bins * df
        obs = X[:, bins]
        eps = 1e-3 * obs.max()

        def model(pv):
            f, la, d = pv[0::3], pv[1::3], pv[2::3]
            amp2 = (np.exp(la)[None, :] * np.exp(-d[None, :] * tc[:, None])) ** 2
            H = hann_kernel((fb[None, :] - f[:, None]) * L / SR) ** 2
            return np.sqrt(amp2 @ H)

        def res(pv):
            return np.log(model(pv) + eps) - np.log(obs + eps)

        x0 = np.stack([f_i, la_i, d_i], 1).ravel()
        lb = np.stack([f_i - 1.5 * SR / L, la_i - 3, np.full(nb_, 1.0)], 1).ravel()
        ub = np.stack([f_i + 1.5 * SR / L, la_i + 3, np.full(nb_, 800.0)], 1).ravel()
        try:
            sol_ = least_squares(res, np.clip(x0, lb + 1e-9, ub - 1e-9), bounds=(lb, ub), loss="soft_l1", max_nfev=10, x_scale="jac")
            if sol_.cost < 0.5 * np.sum(res(x0) ** 2) * 1.5:
                x0 = sol_.x
        except Exception:
            pass
        f_i, la_i, d_i = x0[0::3], x0[1::3], x0[2::3]
        # share of the tail's energy the modes explain, and the band envelope of what is left
        allb = np.arange(lo, hi, 4)
        fa = allb * df
        amp2 = (np.exp(la_i)[None, :] * np.exp(-d_i[None, :] * tc[:, None])) ** 2
        Hm = hann_kernel((fa[None, :] - f_i[:, None]) * L / SR) ** 2
        mod_p = (amp2 @ Hm).mean(axis=0)
        real_p = (X[:, allb] ** 2).mean(axis=0)
    else:
        fa = np.arange(lo, hi, 4) * df
        mod_p = np.zeros(len(fa))
        real_p = (X[:, np.arange(lo, hi, 4)] ** 2).mean(axis=0)
    explained = float(np.clip(mod_p.sum() / (real_p.sum() + 1e-30), 0.0, 1.0))
    edges = EDGES
    res_p = np.maximum(real_p - mod_p, 0.02 * real_p)
    bandE = np.array([res_p[(fa >= edges[i]) & (fa < edges[i + 1])].sum() + 1e-30 for i in range(NB)])
    ev["noise_env"] = np.sqrt(bandE / bandE.sum())
    ev["noise_rms"] = float(ev["tail_rms"] * np.sqrt(res_p.sum() / (real_p.sum() + 1e-30)))
    ev["dn"] = dn
    A = np.exp(la_i) / sw
    ev["modes"] = (f_i.copy(), A, d_i.copy())
    ev["stable"] = int(good)
    ev["explained"] = explained
    o = np.argsort(f_i)
    ev["modes"] = (f_i[o], A[o], d_i[o])
    return ev


def borrow_modes(evs: list[dict]) -> int:
    """Events with fewer than 3 stable modes take the strongest modes of the nearest rich event by centroid."""
    rich = [i for i, e in enumerate(evs) if e["stable"] >= 5]
    n = 0
    for e in evs:
        e["borrowed"] = False
        if e["stable"] >= 3 or not rich:
            continue
        j = min(rich, key=lambda i: abs(np.log(evs[i]["cent"] / e["cent"])))
        f, a, d = evs[j]["modes"]
        top = np.argsort(-a)[:8]
        shift = (e["cent"] / evs[j]["cent"]) ** 0.5
        f2 = np.concatenate([e["modes"][0], f[top] * shift])
        a2 = np.concatenate([e["modes"][1], a[top] * 0.5])
        d2 = np.concatenate([e["modes"][2], d[top]])
        o = np.argsort(f2)
        e["modes"] = (f2[o], a2[o], d2[o])
        e["borrowed"] = True
        n += 1
    return n


# ------------------------------------------------------------------------------------------ descriptors


def log_centroid(w: np.ndarray) -> float:
    sp = np.abs(np.fft.rfft(w * np.hanning(len(w)), 4096)) ** 2
    fq = np.fft.rfftfreq(4096, 1 / SR)
    return float(np.log((fq * sp).sum() / (sp.sum() + 1e-30) + 1.0))


def event_centroids(y: np.ndarray, starts: list[int]) -> np.ndarray:
    c = []
    for s in starts:
        w = y[s : s + int(0.06 * SR)]
        c.append(np.nan if len(w) < 512 else log_centroid(w))
    return np.array(c)


def zs(v: np.ndarray) -> np.ndarray:
    return np.clip((v - v.mean()) / (v.std() + 1e-9), -2, 2) / 2.0  # in [-1, 1]


def describe(ex: dict) -> None:
    """Per-hit descriptors that steer where each hit lands in the model space: brightness, level, length, class."""
    evs, fr = ex["evs"], ex["fr"]
    if not evs:
        return
    cf = fr["centroid_hz"].astype(float)
    bri = np.array([np.log(max(float(np.mean(cf[e["frs"]])), 80.0)) for e in evs])
    lvl = np.array([e["level_db"] for e in evs])
    dur = np.log(np.array([(e["e"] - e["s"]) / SR for e in evs]))
    zb, zl, zd = zs(bri), zs(lvl), zs(dur)
    lr = np.argsort(np.argsort(lvl)) / max(1, len(evs) - 1)
    cen = np.log([e["cent"] for e in evs])
    q1, q2 = np.percentile(cen, [34, 66])
    c60 = event_centroids(ex["x"], [e["s"] for e in evs])
    for i, e in enumerate(evs):
        f, a, d = e["modes"]
        fref = float(f[np.argmax(a)]) if len(f) else 200.0
        cls = 0 if cen[i] <= q1 else (2 if cen[i] >= q2 else 1)
        if fref < 150 and cls == 1:
            cls = 0
        e.update(zb=float(zb[i]), zl=float(zl[i]), zd=float(zd[i]), lr=float(lr[i]), cls=cls, fref=fref,
                 bri=float(bri[i]), c60=float(c60[i]) if not np.isnan(c60[i]) else float(np.log(2000.0)))
    lc = np.log(np.maximum(cf, 80.0))
    ex["zb_frame"] = uniform_filter1d(zs(uniform_filter1d(lc, 50)), 25)


# ------------------------------------------------------------------------------------------ axes


def process_modes(src: dict, desc: dict, st: dict, ctx: dict, rng: np.random.Generator):
    """The caricature axes on one fitted vector. `src` owns the modes (the hit itself, or a donor body);
    `desc` is the performed hit whose brightness, loudness and length steer them."""
    f, a, d = (v.copy() for v in src["modes"])
    if len(f) == 0:
        return f, a, d
    zb, zl, zd, lr = desc["zb"], desc["zl"], desc["zd"], desc["lr"]
    # how many modes: soft, short, dark hits excite few; loud, long ones excite many
    kb = st.get("k", 24)
    K = int(np.clip(round(kb * (0.55 + 0.9 * lr) * (0.85 + 0.15 * (zd + 1))), 3, 24))
    if len(f) > K:
        score = a * np.minimum(6.908 / d, 1.0) ** 0.3
        keep = np.sort(np.argsort(-score)[:K])
        f, a, d = f[keep], a[keep], d[keep]
    if "walk" in st:
        alpha, m = st["walk"](desc["tn"], desc["lr"])
        m_law = m_dec = m
    else:
        alpha = st.get("alpha", 0.0) + 0.15 * zl
        m_law = float(np.clip(st.get("m_law", 0.0) + st.get("mb", 0.7) * zb, 0, N_MAT - 1))
        m_dec = m_law
    # material: rank-wise move of the frequency ratios toward the target law
    iref = int(np.argmax(np.where(f <= np.median(f), a, 0.0)))
    fref = f[iref]
    up = np.arange(len(f)) > iref
    if alpha != 0.0 and up.any():
        ranks = np.arange(2, 2 + up.sum()).astype(float)
        lt = log_target(np.array([m_law]), ranks)[0]
        r = np.log(f[up] / fref)
        f[up] = fref * np.exp((1 - alpha) * r + alpha * lt)
    o = np.argsort(f)
    f, a, d = f[o], a[o], d[o]
    # pitch: transposition plus a continuous per-hit detune from brightness and level (no quantiser)
    st_semi = st.get("transpose", 0.0) + st.get("detune_st", 0.0) * zb + 0.5 * st.get("detune_st", 0.0) * zl
    ratio = 2 ** (st_semi / 12.0)
    if st.get("snap", 0.0) > 0 and ctx.get("grid") is not None:  # explicit flag only (--key-snap)
        tgt = snap_to(fref * ratio, ctx["grid"])
        ratio *= np.exp(st["snap"] * np.log(tgt / (fref * ratio)))
    f = f * ratio
    # decay: material scale, per-mode tilt about 1 kHz, and the hit's own brightness, length and level
    sc, tl = decay_profile(np.array([m_dec]), np.array([alpha]))
    t60 = 6.908 / d
    tilt = st.get("tilt", 1.0) + (tl[0] - 1.0)
    ind = np.exp(st.get("dind", 0.6) * (-0.55 * zb + 0.5 * zd + 0.3 * zl))
    t60 = t60 * sc[0] * st.get("tscale", 1.0) * ind * (np.maximum(f, 40.0) / 1000.0) ** (-(tilt - 1.0))
    t60 = np.clip(t60, 0.006, st.get("t60max", 2.5))
    d = 6.908 / t60
    # excitation: soft hits do not reach the high modes; bright hits do
    a = a * (np.maximum(f, 100.0) / 1000.0) ** (-st.get("vel_tilt", 0.5) * (1.0 - lr) * 0.8)
    a = a * (np.maximum(f, 100.0) / 1500.0) ** (st.get("bf", 0.5) * zb)
    # contrast: normalised amplitudes to a power, energy kept
    c = st.get("contrast", 1.0)
    if c != 1.0:
        e0 = np.sum(a**2)
        a = (a / a.max()) ** c
        a *= np.sqrt(e0 / np.sum(a**2))
    # high end: a lift above 5 kHz for glass, then a ceiling that sits above 18 kHz by default
    hg = st.get("hf_gain", 1.0)
    if hg != 1.0:
        a = a * (1.0 + (hg - 1.0) / (1.0 + np.exp(-(np.log(np.maximum(f, 1.0) / 5500.0)) * 5.0)))
    ceil = min(st.get("ceil", CEIL), 0.46 * SR)
    a = a / (1.0 + (f / ceil) ** 8)
    keep = (f < ceil * 1.1) & (a > 1e-3 * a.max())
    f, a, d = f[keep], a[keep], d[keep]
    if len(f) == 0:
        return f, a, d
    a = a * np.minimum(np.exp(d * src["exc_n"] / SR * 0.5), 8.0)
    u = st.get("unison", 0.0)
    if u > 0:
        cents = u * (0.4 + 0.6 * rng.random(len(f)))
        f1, f2 = f * 2 ** (-cents / 2400.0), f * 2 ** (cents / 2400.0)
        g = 0.7071
        f, a, d = np.concatenate([f1, f2]), np.concatenate([a * g, a * g]), np.concatenate([d, d * 1.03])
        o = np.argsort(f)
        f, a, d = f[o], a[o], d[o]
    return f, a, d


# ------------------------------------------------------------------------------------- event rendering


def shaped_noise(env: np.ndarray, dn: float, rms0: float, n: int, ceil: float, hf: float, rng) -> np.ndarray:
    """Seeded noise shaped by the 24-band residual envelope. Three bands decay at different rates (highs die first)."""
    w = rng.standard_normal(n)
    W = np.fft.rfft(w)
    fq = np.fft.rfftfreq(n, 1 / SR)
    cen = np.sqrt(EDGES[:-1] * EDGES[1:])
    lf = np.log(np.maximum(fq, 1.0))
    g = np.interp(lf, np.log(cen), env, left=env[0] * 0.3, right=env[-1] * 0.8)
    g = g * (1.0 + (hf - 1.0) / (1.0 + np.exp(-(lf - np.log(5500.0)) * 5.0)))
    g = g / (1.0 + (fq / ceil) ** 8)
    lo = 1.0 / (1.0 + np.exp((lf - np.log(1200.0)) * 4.0))
    hi = 1.0 / (1.0 + np.exp(-(lf - np.log(4000.0)) * 4.0))
    t = np.arange(n) / SR
    y = np.zeros(n)
    for wt, mult in [(lo, 0.6), (1.0 - lo - hi, 1.0), (hi, 1.9)]:
        y += np.fft.irfft(W * g * wt, n) * np.exp(-dn * mult * t)
    y *= rms0 / (np.sqrt(np.mean(np.fft.irfft(W * g, n) ** 2)) + 1e-12)
    return y * np.minimum(1.0, t / 0.002 + 0.05)


def build_event(ev: dict, body: dict, st: dict, ctx: dict, eid: int):
    """Modal and noise audio of one hit before the level match. `ev` strikes, `body` rings."""
    rng = np.random.default_rng([SEED, eid, 1])
    f, a, d = process_modes(body, ev, st, ctx, rng)
    drive = ev["drive"]
    dmin = d.min() if len(d) else 40.0
    dmax = st.get("dur_max", 1.6)
    dur = min(dmax, max(0.05, 5.0 / dmin)) if len(d) else 0.05
    dn_ = body["dn"] * st.get("noise_decay", 1.0)
    dur = max(dur, min(0.5, 5.0 / max(dn_, 1.0)))
    n_out = int(dur * SR)
    y = np.zeros(n_out)
    low = None
    if len(f):
        skip = 0
        if st.get("contact", 0.0) > 0 and f[0] < 700.0:
            low = (f[0], a[0], d[0])
            skip = 1
        k_bank(drive, f, a, d, n_out, float(SR), skip, y)
    noise = np.zeros(n_out)
    ng = st.get("noise", 1.0)
    if ng > 0:
        noise = shaped_noise(body["noise_env"], dn_, body["noise_rms"] * ng, n_out, st.get("ceil", CEIL), st.get("hf_noise", 1.0),
                             np.random.default_rng([SEED, eid, 2]))
    return y * st.get("modal", 1.0), noise, low, (f, a, d)


def param_vector(f, a, d):
    """Fit-parameter summary of a hit: log lowest strong mode, amplitude-weighted log centroid, log median t60, contrast."""
    if len(f) == 0:
        return np.zeros(4)
    w = a / a.sum()
    lc = float(np.sum(w * np.log(f)))
    pe = float(-np.sum(w * np.log(w + 1e-12)) / np.log(len(f) + 1))
    return np.array([np.log(f[np.argmax(a)]), lc, np.log(np.median(6.908 / d)), pe])


def tilt_hit(body: np.ndarray, sk: np.ndarray, target: float, follow: float) -> np.ndarray:
    """Closed loop on his brightness: a spectral tilt on this hit's body so that the first 60 ms of body plus strike
    has (a fraction `follow` of the way to) the centroid his hit had. Synthesis-side voice shaping, per hit."""
    if follow <= 0 or len(body) < 256:
        return body
    nfft = 1 << int(np.ceil(np.log2(len(body) + 1)))
    B = np.fft.rfft(body, nfft)
    lf = np.log(np.maximum(np.fft.rfftfreq(nfft, 1 / SR), 80.0) / 1500.0)
    n60 = int(0.06 * SR)
    skp = np.zeros(n60)
    skp[: min(n60, len(sk))] = sk[:n60]
    t = 0.0
    for _ in range(3):
        yb = np.fft.irfft(B * np.exp(t * lf), nfft)[: len(body)]
        w = skp.copy()
        m = min(n60, len(yb))
        w[:m] += yb[:m]
        t = float(np.clip(t + 1.3 * follow * (target - log_centroid(w)), -1.8, 1.8))
    return np.fft.irfft(B * np.exp(t * lf), nfft)[: len(body)]


def donors(evs: list[dict], st: dict) -> list[int]:
    n = len(evs)
    if st.get("pair") != "class_near":
        return list(range(n))
    Z = np.array([[e["bri"], e["level_db"] / 20.0, np.log(e["fref"])] for e in evs])
    Z = (Z - Z.mean(0)) / (Z.std(0) + 1e-9)
    out = []
    for i, e in enumerate(evs):
        cand = [j for j in range(n) if j != i and evs[j]["cls"] == e["cls"] and evs[j]["stable"] >= 3]
        if not cand:
            out.append(i)
            continue
        o = np.argsort(np.linalg.norm(Z[cand] - Z[i], axis=1))
        out.append(cand[o[min(st.get("pair_k", 3) - 1, len(o) - 1)]])  # similar within the class, not the same hit
    return out


def render_events(ex: dict, evs: list[dict], st0: dict, ctx: dict) -> tuple[np.ndarray, dict]:
    x, n = ex["x"], len(ex["x"])
    out = np.zeros(n + int(6.0 * SR))
    nev = len(evs)
    perm = None
    if st0.get("perm"):  # shuffled-performance control: hit i is built from another hit's whole description
        perm = np.random.default_rng([SEED, 99]).permutation(nev)
        for i in range(nev):
            if perm[i] == i:
                perm[i] = (i + 1) % nev
    src_of = donors(evs, st0)
    built = []
    for i in range(nev):
        ev = evs[perm[i]] if perm is not None else evs[i]
        st = {**st0, **st0["cls"][ev["cls"]]} if "cls" in st0 else st0
        if st.get("keep_top", 1.0) < 1.0 and ev["lr"] < 1.0 - st["keep_top"]:
            built.append(None)
            continue
        ev = dict(ev)
        ev["tn"] = evs[i]["s"] / n
        body = evs[src_of[i]] if perm is None else ev
        y, noise, low, modes = build_event(ev, body, st, ctx, i)
        w0, W = ev["exc_n"], max(ev["win"], 1)
        tot = (y + noise)[w0 : w0 + W] if len(y) > w0 else np.zeros(1)
        yr = float(np.sqrt(np.mean(tot**2)) + 1e-12)
        sc = float(np.clip(ev["tail_rms"] / yr, 0, 1e3)) if ev["tail_rms"] > 0 and yr > 1e-9 else 0.0
        built.append(dict(y=y, noise=noise, low=low, modes=modes, sc=sc, ev=ev, st=st))
    gap = 0.0
    amps = [b["low"][1] * b["sc"] for b in built if b is not None and b["low"] is not None]
    if amps and st0.get("contact", 0.0) > 0:
        gap = float(np.percentile(amps, 70) * st0["contact"])
    starts = [e["s"] for e in evs]
    e_strike = e_body = 0.0
    for i, b in enumerate(built):
        if b is None:
            continue
        ev, st = b["ev"], b["st"]
        tot = (b["y"] + b["noise"]) * b["sc"]
        if b["low"] is not None and gap > 0:
            yl = np.zeros(len(b["y"]))
            k_contact(ev["drive"], b["low"][0], b["low"][1] * b["sc"], b["low"][2], gap, len(yl), float(SR), yl)
            tot = tot + yl
        sk = ev["strike"] * st.get("strike", 0.8)
        s = starts[i]
        shift = 0.8 * np.log(2.0) * (st.get("transpose", 0.0) / 12.0)
        w0, W = ev["exc_n"], max(ev["win"], 1)
        pre = np.sqrt(np.mean(tot[w0 : w0 + W] ** 2)) + 1e-12 if len(tot) > w0 else 1.0
        tot = tilt_hit(tot, sk, ev["c60"] + shift, st.get("follow", 0.8))
        post = np.sqrt(np.mean(tot[w0 : w0 + W] ** 2)) + 1e-12 if len(tot) > w0 else 1.0
        tot = tot * float(np.clip(pre / post, 0.25, 4.0))
        ch = st.get("choke")
        if ch is not None and i + 1 < nev:  # the next hit's onset ends this ring after `ch` s: no retriggered tails
            cut = starts[i + 1] - s + int(ch * SR)
            if cut < len(tot):
                tot = tot[: max(cut, 64)]
                fl = min(len(tot), int(0.012 * SR))
                tot[-fl:] *= 0.5 * (1 + np.cos(np.pi * np.arange(fl) / fl))
        out[s : s + len(tot)] += tot[: len(out) - s]
        out[s : s + len(sk)] += sk
        e_strike += float(np.sum(sk**2))
        e_body += float(np.sum(tot**2))
    pv = np.array([param_vector(*b["modes"]) for b in built if b is not None])
    return out[:n], {"kept_mask": np.array([b is not None for b in built]), "params": pv, "gap": gap, "strike_share": e_strike / (e_strike + e_body + 1e-30), "kept": len(pv)}


# ------------------------------------------------------------------------------- breath bed (sustained noise)


def make_bed(ex: dict) -> None:
    """The take's sustained floor: a slow, harmonics-removed STFT magnitude (a running 30th percentile over about 0.4 s,
    so hits fall out and breath and between-note noise stay). Resynthesised later with seeded random phase and a
    modal comb, so breath sections stay in the piece as a noise-excited resonator bank that follows his breath."""
    x, fr = ex["x"], ex["fr"]
    L, hop = 8192, 2048
    f, t, Z = signal.stft(x, SR, nperseg=L, noverlap=L - hop, boundary="zeros", padded=True)
    M = np.abs(Z)
    df = f[1] - f[0]
    f0 = fr["f0_hz"].astype(float)
    vo = fr["voiced"] == 1
    for j in range(M.shape[1]):
        k = min(len(fr) - 1, int(t[j] * 200))
        if not vo[k] or not (50 < f0[k] < 1500):
            continue
        for h in range(1, int(min(f0[k] * 60, 16000) / f0[k]) + 1):
            c = h * f0[k]
            w = 4 * df + 0.02 * c
            b0, b1 = max(1, int((c - w) / df)), min(len(f) - 2, int((c + w) / df) + 1)
            if b1 > b0:
                M[b0 : b1 + 1, j] = min(M[b0 - 1, j], M[b1 + 1, j])
    Ms = uniform_filter1d(M, 5, axis=0)
    from scipy.ndimage import percentile_filter

    fl = percentile_filter(Ms, 30, size=(1, 9))
    fl = uniform_filter1d(fl, 5, axis=1) * 1.3
    ex["bed"] = (f, fl, M.shape)


def synth_bed(ex: dict, st: dict, ctx: dict) -> np.ndarray:
    g = st.get("bed", 0.0)
    if g <= 0 or "bed" not in ex:
        return np.zeros(len(ex["x"]))
    f, fl, shp = ex["bed"]
    rng = np.random.default_rng([SEED, 31])
    root = st.get("bed_root", 200.0)
    if root == "key":
        root = ctx["key"]
        while root > 250:
            root /= 2
    depth = st.get("bed_depth", 0.6)
    q = st.get("bed_q", 20.0)
    ranks = np.arange(1, 90).astype(float)
    pk = root * np.exp(log_target(np.array([st.get("bed_m", 2.0)]), ranks)[0])
    pk = pk[pk < 19000]
    comb = np.zeros(len(f))
    for c in pk:
        qc = max(q / (1.0 + (c / 2500.0) ** 2), 3.0)  # wide at the top: no stationary high lines in the gaps
        comb += 1.0 / (1.0 + ((f - c) / (c / qc)) ** 2)
    comb = comb / np.sqrt(np.mean(comb**2) + 1e-12)
    shape = (1 - depth) + depth * np.minimum(comb, 6.0)
    ceil = st.get("ceil", CEIL)
    shape = shape / (1.0 + (f / ceil) ** 8) * (1.0 + (st.get("hf_noise", 1.0) - 1.0) / (1.0 + np.exp(-(np.log(np.maximum(f, 1) / 5500.0)) * 5.0)))
    # air: a share of the frame's own low-band level spread over the highs, so hums and breath carry some top end
    lowlvl = np.sqrt(np.mean(fl[(f > 100) & (f < 2000)] ** 2, axis=0))
    air = st.get("bed_air", 0.03) * lowlvl[None, :] * (1.0 / (1.0 + np.exp(-(np.log(np.maximum(f, 1) / 6000.0)) * 4.0)))[:, None]
    mag = (fl * shape[:, None]) + air * np.minimum(comb, 3.0)[:, None] / (1.0 + (f / ceil) ** 8)[:, None]
    ph = np.exp(2j * np.pi * rng.random(fl.shape))
    _, y = signal.istft(mag * ph, SR, nperseg=8192, noverlap=6144, boundary=True)
    # random-phase resynthesis loses power; calibrate to the magnitude field's own expected power
    want = np.sqrt(np.mean(0.5 * np.sum(mag**2, axis=0)))
    y = y * want / (np.sqrt(np.mean(y**2)) + 1e-12)
    y = y[: len(ex["x"])]
    if len(y) < len(ex["x"]):
        y = np.pad(y, (0, len(ex["x"]) - len(y)))
    # level: the bed sits 6 dB under the take's own quiet windows (10th percentile of 100 ms rms), times the setting's gain,
    # so the gaps between hits and notes keep his room and breath instead of falling to silence
    w = int(0.1 * SR)
    nw = len(y) // w

    def p10(v):
        return float(np.percentile(np.sqrt(np.mean(v[: nw * w].reshape(nw, w) ** 2, axis=1)), 10)) + 1e-9

    return y * g * float(np.clip(0.5 * p10(ex["x"]) / p10(y), 1.0, 60.0))


# ---------------------------------------------------------------------------------- sustained partials


def track_partials(ex: dict, fmax: float = 900.0, pmin: float = 0.0) -> dict | None:
    """Additive partial tracking of the confidently voiced stretches (hum, whistle)."""
    fr, x = ex["fr"], ex["x"]
    ok = (fr["voiced"] == 1) & (fr["f0_hz"] > 60) & (fr["f0_hz"] < fmax) & (fr["above_floor_db"] > 12) & (fr["voiced_p"] >= pmin)
    ok = signal.medfilt(ok.astype(float), 5) > 0.5
    idx = np.flatnonzero(np.diff(np.r_[0, ok.astype(int), 0]))
    mask = np.zeros(len(ok), bool)
    for a, b in zip(idx[::2], idx[1::2]):
        if b - a >= 20:
            mask[a:b] = True
    if mask.sum() < 200:
        return None
    T = len(fr)
    f0 = np.where(mask, fr["f0_hz"], np.nan)
    good = np.flatnonzero(mask)
    f0 = np.interp(np.arange(T), good, f0[good])
    f0 = uniform_filter1d(signal.medfilt(f0, 5), 3)
    cen = fr["sample"].astype(int)
    Lw, nfft = 4096, 8192
    win = np.hanning(Lw)
    df = SR / nfft
    Hn = 32
    A = np.zeros((Hn, T))
    det = np.ones((Hn, T))
    xp = np.pad(x, (Lw, Lw))
    for t in np.flatnonzero(mask):
        c = cen[t] + Lw
        sp = np.abs(np.fft.rfft(xp[c - Lw // 2 : c + Lw // 2] * win, nfft))
        for h in range(Hn):
            fh = (h + 1) * f0[t]
            if fh > FIT_TOP:
                break
            wdt = max(0.035 * fh, 2.5 * SR / Lw)
            b0, b1 = max(1, int((fh - wdt) / df)), int((fh + wdt) / df) + 2
            k = int(np.argmax(sp[b0:b1])) + b0
            if 1 <= k < len(sp) - 1:
                a_, b_, c_ = (np.log(sp[k - 1] + 1e-12), np.log(sp[k] + 1e-12), np.log(sp[k + 1] + 1e-12))
                off = 0.5 * (a_ - c_) / (a_ - 2 * b_ + c_ + 1e-12)
                A[h, t] = 2.0 * sp[k] / win.sum()
                dd = (k + off) * df / fh
                det[h, t] = dd if abs(dd - 1) < 0.03 else 1.0
    for h in range(Hn):
        det[h] = uniform_filter1d(signal.medfilt(det[h], 7), 5)
        A[h] = uniform_filter1d(A[h], 3)
    return {"f0": f0, "A": A, "det": det, "mask": mask, "Hn": Hn}


def synth_partials(ex: dict, tp: dict, st: dict, ctx: dict) -> np.ndarray:
    """Hum as a bank of stretched or squeezed partials. Amplitude contrast is bounded, every partial keeps its own
    tracked amplitude and detune (per-note motion), and the pitch track's own movement is exaggerated (glide gain)
    with a vibrato whose depth follows his loudness, so no setting collapses to a static drone."""
    n = len(ex["x"])
    T = tp["A"].shape[1]
    Hn = min(tp["Hn"], st.get("hn", 16))
    tsec = np.arange(T) / 200.0
    ln = ex["ln_curve"][:T]
    zb = ex["zb_frame"][:T]
    alpha = st.get("hum_alpha", 0.0)
    m = np.clip(st.get("hum_m", 0.0) + st.get("mwob", 1.0) * (ln - 0.5) * 2.0 + 0.6 * zb, 0, N_MAT - 1)
    m_dec = m
    hh = np.arange(1, Hn + 1)
    lt = log_target(m, hh.astype(float))
    lf0 = np.log(tp["f0"])
    dev = lf0 - uniform_filter1d(lf0, 100)
    lf0 = lf0 + st.get("glide", 1.0) * dev
    ph = np.cumsum(2 * np.pi * st.get("vib_hz", 5.4) * (1 + 0.06 * np.sin(2 * np.pi * 0.23 * tsec)) / 200.0)
    depth = st.get("vib_cents", 0.0) * (0.35 + 0.65 * ln)
    lf0 = lf0 + np.log(2.0) * depth / 1200.0 * np.sin(ph)
    lf0 = lf0 + np.log(2.0) * st.get("hum_transpose", 0.0) / 12.0
    f0 = np.exp(lf0)
    lr = (1 - alpha) * np.log(hh)[None, :] + alpha * lt
    rng = np.random.default_rng([SEED, 7])
    drift = uniform_filter1d(rng.standard_normal((T, Hn)), 120, axis=0) * 8.0 * st.get("drift", 0.0) / 1200.0
    freq = (f0[:, None] * np.exp(lr + drift) * np.power(tp["det"][:Hn].T, 1.0 + st.get("glide", 1.0))).T
    A = np.maximum(tp["A"][:Hn], 0.0)
    c = min(st.get("hum_contrast", 1.0), 1.5)
    if c != 1.0:
        e0 = (A**2).sum(0)
        pk = A.max(0) + 1e-12
        A = (A / pk) ** c * pk
        A *= np.sqrt(e0 / ((A**2).sum(0) + 1e-18))
    sc, tl = decay_profile(m_dec, np.full(T, alpha))
    A = A * (np.maximum(freq, 40.0) / 1000.0) ** (-(st.get("tilt", 1.0) - 1.0 + (tl - 1.0)) * 0.6)[None, :]
    A = A * (np.maximum(freq, 40.0) / 1500.0) ** (st.get("bf", 0.5) * zb)[None, :]
    A *= 1.0 + st.get("shimmer", 0.0) * np.sin(2 * np.pi * (0.31 + 0.11 * hh)[:, None] * tsec[None, :] + 1.7 * hh[:, None])
    ceil = st.get("ceil", CEIL)
    A /= 1.0 + (freq / ceil) ** 8
    A[freq > 1.1 * ceil] = 0.0
    A *= uniform_filter1d(tp["mask"].astype(float), 5)[None, :]
    A = uniform_filter1d(A, 3, axis=1)
    out = np.zeros(n)
    uni = np.full(Hn, st.get("unison", 0.0)) * (0.5 + 0.5 * rng.random(Hn))
    k_partials(n, float(SR // 200), np.ascontiguousarray(freq), np.ascontiguousarray(A), uni, float(SR), out)
    return out * st.get("hum_gain", 1.0)


# ------------------------------------------------------------------------------------------- settings


def walk_material(tn: float, lr: float) -> tuple[float, float]:
    curve = 0.5 * (1 - np.cos(2 * np.pi * tn))
    mix = float(np.clip(0.6 * curve + 0.4 * lr, 0, 1))
    return 0.3 + 1.3 * mix, 4.0 * float(np.clip(tn * 0.85 + 0.3 * (lr - 0.5), 0, 1))


# Each setting is a different instrument: mode count, material law per hit class (kick, snare, hat), register,
# sparse or dense, how far past the fit. Names say what it sounds like.
SETTINGS = {
    "glass_shards_sparse": dict(
        k=6, keep_top=0.5, alpha=1.3, mb=0.5, tscale=3.0, tilt=1.4, contrast=1.6, unison=6.0, ceil=21000.0, hf_gain=1.0, hf_noise=1.3, bed_air=0.15,
        noise=0.45, strike=0.8, follow=0.8, vel_tilt=0.2, bf=0.8, choke=0.25, t60max=3.0, dur_max=3.0, detune_st=0.3,
        cls=[dict(m_law=2.0, transpose=7.0), dict(m_law=3.0, transpose=10.0), dict(m_law=3.4, transpose=12.0)],
        bed=0.8, bed_root=1400.0, bed_m=3.0, bed_q=40.0, bed_depth=0.7,
        hn=22, hum_m=3.0, hum_alpha=1.2, hum_contrast=1.3, vib_cents=14.0, glide=1.5, shimmer=0.35, drift=0.6, hum_gain=0.8, hum_transpose=12.0, unison_h=0.0),
    "steel_plate_swarm": dict(
        k=24, alpha=1.3, mb=0.6, tscale=1.6, tilt=1.2, contrast=1.0, unison=3.0, ceil=15000.0, hf_gain=1.3, hf_noise=1.4,
        noise=0.9, strike=0.7, follow=0.8, contact=0.5, choke=0.15, vel_tilt=0.6, bf=0.5, dur_max=2.0, detune_st=0.4,
        cls=[dict(m_law=1.5, transpose=-5.0), dict(m_law=2.0, transpose=0.0), dict(m_law=2.5, transpose=5.0)],
        bed=1.0, bed_root=180.0, bed_m=2.0, bed_q=15.0, bed_depth=0.6,
        hn=28, hum_m=2.0, hum_alpha=1.2, hum_contrast=1.0, vib_cents=8.0, glide=1.0, shimmer=0.15, drift=0.4, hum_gain=1.0, unison_h=3.0),
    "bell_choir_by_class": dict(
        k=8, alpha=1.5, mb=0.8, tscale=2.0, tilt=1.5, contrast=1.4, unison=7.0, ceil=19000.0, hf_gain=1.4, hf_noise=1.5,
        noise=0.35, strike=0.5, follow=0.8, choke=0.2, vel_tilt=0.5, bf=0.6, dur_max=2.5, detune_st=0.6, t60max=3.0,
        cls=[dict(m_law=4.0, transpose=-12.0), dict(m_law=2.7, transpose=0.0), dict(m_law=4.0, transpose=7.0)],
        bed=1.0, bed_root="key", bed_m=4.0, bed_q=30.0, bed_depth=0.7,
        hn=14, hum_m=4.0, hum_alpha=1.4, hum_contrast=1.4, vib_cents=30.0, vib_hz=5.3, glide=2.0, shimmer=0.3, drift=0.8, hum_gain=1.0, unison_h=5.0),
    "wood_crossed_dry": dict(
        k=7, pair="class_near", pair_k=3, alpha=0.9, mb=0.5, tscale=0.4, tilt=1.0, contrast=0.8, unison=2.0, ceil=14000.0, hf_gain=1.0,
        noise=1.0, strike=1.0, follow=1.0, contact=0.9, choke=0.04, vel_tilt=0.8, bf=0.4, dind=0.8, detune_st=0.2,
        cls=[dict(m_law=0.6, transpose=-2.0), dict(m_law=1.0, transpose=0.0), dict(m_law=1.3, transpose=3.0)],
        bed=0.7, bed_root=110.0, bed_m=1.0, bed_q=8.0, bed_depth=0.5,
        hn=8, hum_m=0.8, hum_alpha=1.0, hum_contrast=0.9, vib_cents=0.0, glide=0.5, shimmer=0.15, drift=0.2, hum_gain=1.0, unison_h=0.0),
    "far_gong_drone": dict(
        k=24, alpha=1.6, mb=0.5, tscale=5.0, tilt=1.8, contrast=0.7, unison=8.0, ceil=16000.0, hf_gain=1.0,
        noise=0.15, strike=0.2, follow=0.7, vel_tilt=0.3, bf=0.4, t60max=6.0, dur_max=5.0, detune_st=0.5, dind=0.4,
        cls=[dict(m_law=3.8, transpose=-9.0), dict(m_law=3.0, transpose=-17.0), dict(m_law=2.2, transpose=-24.0)],
        bed=1.6, bed_root=55.0, bed_m=4.0, bed_q=60.0, bed_depth=0.9,
        hn=30, hum_m=2.5, hum_alpha=1.6, hum_contrast=0.8, vib_cents=25.0, vib_hz=4.6, glide=2.5, shimmer=0.5, drift=1.2, hum_gain=1.0, hum_transpose=-12.0, unison_h=8.0),
}
LONG_SETTING = ("material_walk_long", dict(
    k=14, walk=walk_material, mb=0.0, tscale=1.8, tilt=1.4, contrast=1.2, unison=4.0, ceil=19000.0, hf_gain=1.5, hf_noise=1.6,
    noise=0.6, strike=0.6, follow=0.8, choke=0.2, bf=0.6, dur_max=2.5, t60max=3.0, detune_st=0.4,
    cls=[dict(transpose=-7.0), dict(transpose=0.0), dict(transpose=5.0)],
    bed=0.6, bed_root="key", bed_m=3.0, bed_q=25.0, bed_depth=0.6))
CONTROL = dict(SETTINGS["bell_choir_by_class"], perm=True)

# ------------------------------------------------------------------------------------------- analysis


def prepare(ex: dict) -> dict:
    t0 = time.time()
    fr, picked = ex["fr"], ex["picked"]
    ons = np.asarray(picked["sample"], dtype=int) if picked.size else np.zeros(0, int)
    evs = segment(ex["x"], np.sort(ons), fr)
    for e in evs:
        fit_event(ex["x"], e, fr)
    ex["borrowed"] = borrow_modes(evs)
    ex["evs"] = evs
    loud = uniform_filter1d(fr["loudness_db"].astype(float), 400)
    ex["ln_curve"] = np.argsort(np.argsort(loud)) / max(1, len(loud) - 1)
    describe(ex)
    ex["fit_s"] = time.time() - t0
    t1 = time.time()
    ex["partials"] = None
    if ex["name"] == "takedown1-28-53":
        ex["partials"] = track_partials(ex)
    elif ex["name"] == "takedown0-149-179":
        ex["partials"] = track_partials(ex, fmax=2200.0, pmin=0.7)
    elif ex["name"] == "takedown1-152-180":
        ex["partials"] = track_partials(ex, fmax=1500.0, pmin=0.6)
    make_bed(ex)
    ex["track_s"] = time.time() - t1
    return ex


def render_setting(ex: dict, st: dict, ctx: dict) -> tuple[np.ndarray, dict]:
    t0 = time.time()
    y, info = render_events(ex, ex["evs"], st, ctx)
    parts = {"hits": float(np.sqrt(np.mean(y**2)))}
    b = synth_bed(ex, st, ctx)
    y = y + b
    parts["bed"] = float(np.sqrt(np.mean(b**2)))
    if ex["partials"] is not None:
        h = synth_partials(ex, ex["partials"], st, ctx)
        y = y + h
        parts["hum"] = float(np.sqrt(np.mean(h**2)))
    info["parts_rms"] = parts
    info["render_s"] = time.time() - t0
    return y, info


# -------------------------------------------------------------------------------------------- measuring


def hf_share(y: np.ndarray) -> float:
    f, p = signal.welch(y, SR, nperseg=8192)
    return float(p[f >= 8000].sum() / (p.sum() + 1e-30))


def limit(z: np.ndarray, ceiling: float) -> np.ndarray:
    """Lookahead peak limiter (4 ms): gain is the running minimum of the needed gain, smoothed over half that span."""
    from scipy.ndimage import minimum_filter1d

    need = np.minimum(1.0, ceiling / (np.abs(z) + 1e-12))
    W = int(0.004 * SR)
    g = uniform_filter1d(minimum_filter1d(need, 2 * W + 1), W | 1)
    return z * g


def true_peak(z: np.ndarray) -> float:
    return float(np.abs(signal.resample_poly(z, 4, 1)).max())


def finalize(y: np.ndarray) -> tuple[np.ndarray, dict]:
    """-16 LUFS (render.for_listening's gain), then a lookahead limiter in place of its soft clip, and 1.5 dB of true-peak headroom."""
    _, g_db = render.for_listening(y.copy(), SR)
    z = y * 10 ** (g_db / 20)
    for _ in range(2):
        z = limit(z, 0.80)
        z = z * 10 ** ((render.TARGET_LUFS - render.lufs(z, SR)) / 20)
    z = limit(z, 0.80)
    tp = true_peak(z)
    if tp > 0.84:
        z = z * (0.84 / tp)
    return z, {"gain_db": g_db, "lufs": render.lufs(z, SR), "peak": float(np.abs(z).max()), "true_peak_dbtp": float(20 * np.log10(true_peak(z)))}


def write_wav(path: Path, y: np.ndarray):
    z, m = finalize(y)
    wavfile.write(path, SR, (z * 32767).astype(np.int16))
    m.update(nan=bool(np.isnan(z).any()), hf8k=hf_share(z), dead_air=dead_air(z))
    return m, z


def dead_air(z: np.ndarray) -> float:
    """Share of 100 ms windows more than 45 dB under the 95th-percentile window: the 'fell to silence' measure."""
    w = int(0.1 * SR)
    nw = len(z) // w
    r = 20 * np.log10(np.sqrt(np.mean(z[: nw * w].reshape(nw, w) ** 2, axis=1)) + 1e-9)
    return float(np.mean(r < np.percentile(r, 95) - 45))


def spectrogram_png(path: Path, rows: list[tuple[str, np.ndarray]], title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axs = plt.subplots(len(rows), 1, figsize=(11, 2.3 * len(rows)))
    for ax, (lab, y) in zip(np.atleast_1d(axs), rows):
        f, t, S = signal.spectrogram(y, SR, nperseg=2048, noverlap=1536)
        ax.pcolormesh(t, f, 10 * np.log10(S + 1e-12), vmin=-110, vmax=-30, shading="auto")
        ax.set_ylim(0, 22000)
        ax.set_ylabel("Hz")
        ax.set_title(lab, fontsize=8, loc="left")
    fig.suptitle(title, fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=70)
    plt.close(fig)


def n_onsets(z: np.ndarray, tag: str) -> int:
    p = WORK / f"_chk_{tag}.wav"
    wavfile.write(p, SR, (z * 32767).astype(np.int16))
    _, picked = precheck.analyze(BIN, p, WORK)
    return int(len(picked))


# ----------------------------------------------------------------------------------------------- main


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--quick", action="store_true", help="skip the long render")
    ap.add_argument("--key-snap", action="store_true", help="explicit flag: pull bell_choir hits toward a pentatonic grid on the hum key (off by default)")
    args = ap.parse_args()
    if args.key_snap:
        SETTINGS["bell_choir_by_class"]["snap"] = 0.6
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    PNG.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.wav"):
        old.unlink()
    T0 = time.time()
    metrics: dict = {"files": {}, "timings": {}}
    exs = {}
    for name, kind in EXCERPTS:
        ex = load_excerpt(name, MATERIAL / f"{name}.wav")
        ex["kind"] = kind
        prepare(ex)
        exs[name] = ex
        nst = [e["stable"] for e in ex["evs"]]
        print(f"{name}: {len(ex['evs'])} events (of {len(ex['picked'])} picked), median stable modes {np.median(nst):.0f}, "
              f"<3 stable {sum(s < 3 for s in nst)}, classes {np.bincount([e['cls'] for e in ex['evs']], minlength=3)}, "
              f"fit {ex['fit_s']:.1f}s, partials+bed {ex['track_s']:.1f}s, hum partials {'yes' if ex['partials'] else 'no'}", flush=True)
    long_ex = None
    if not args.quick:
        _, take, a, b = LONG
        sr, full = render.read_mono(GOLDEN / f"{take}.wav")
        wp = WORK / "takedown0-65-155.wav"
        wavfile.write(wp, sr, (np.clip(full[int(a * sr) : int(b * sr)], -1, 1) * 32767).astype(np.int16))
        long_ex = load_excerpt(LONG[0], wp)
        long_ex["kind"] = "long, mixed beatbox"
        prepare(long_ex)
        print(f"{LONG[0]}: {len(long_ex['evs'])} events, fit {long_ex['fit_s']:.1f}s", flush=True)
    metrics["timings"]["fit_all_s"] = time.time() - T0
    k1 = hum_key(exs["takedown1-28-53"]["fr"])
    k0 = hum_key(exs["takedown0-149-179"]["fr"]) or hum_key(exs["takedown0-65-90"]["fr"]) or 110.0
    keys = {"takedown0": k0, "takedown1": k1 or 110.0}
    metrics["keys_hz_pitchclass"] = {k: round(v, 2) for k, v in keys.items()}

    results: dict = {}
    t_render0 = time.time()
    for name, ex in list(exs.items()) + ([(LONG[0], long_ex)] if long_ex else []):
        key = keys[name.split("-")[0]]
        ctx = {"grid": scale_notes_hz(key), "key": key}
        is_long = name == LONG[0]
        todo = {LONG_SETTING[0]: LONG_SETTING[1]} if is_long else SETTINGS
        ctl = None if is_long else render_setting(ex, CONTROL, ctx)[0]
        outs = {}
        for sname, st in todo.items():
            y, info = render_setting(ex, st, ctx)
            fn = OUT / f"{name}__{sname}.wav"
            m, z = write_wav(fn, y)
            m.update(render_s=info["render_s"], events=len(ex["evs"]), hits_kept=info["kept"], parts_rms=info["parts_rms"])
            if not is_long:
                m["onsets"] = n_onsets(z, f"{name}_{sname}")
            metrics["files"][fn.name] = m
            outs[sname] = (y, z, info)
            print(f"{fn.name}: render {info['render_s']:.1f}s peak {m['peak']:.3f} tp {m['true_peak_dbtp']:.2f} dBTP LUFS {m['lufs']:.1f} "
                  f"hf8k {100 * m['hf8k']:.2f}% dead {100 * m['dead_air']:.1f}% onsets {m.get('onsets', '-')}", flush=True)
        results[name] = (outs, ctl)
    metrics["timings"]["render_all_s"] = time.time() - t_render0

    print("\n== checks ==")
    div_per = {}
    names = list(SETTINGS)
    for name, ex in exs.items():
        outs, ctl = results[name]
        wavs = [OUT / f"{name}__{s}.wav" for s in names]
        t, mo = diversity.distances(wavs)
        d = diversity.combine(t, mo)
        iu = np.triu_indices(len(d), 1)
        pairs = {f"{names[i]} | {names[j]}": round(float(d[i, j]), 2) for i, j in zip(*iu)}
        tm = {f"{names[i]} | {names[j]}": round(float(t[i, j]), 2) for i, j in zip(*iu)}
        div_per[name] = {"pairs": pairs, "timbre_pairs": tm, "min": float(d[iu].min()), "max": float(d[iu].max())}
        starts = [e["s"] for e in ex["evs"]]
        c_in = event_centroids(ex["x"], starts)
        rows = {}
        for s in names + ["control_shuffled_performance"]:
            yy = outs[s][0] if s in outs else ctl
            c_out = event_centroids(yy, starts)
            okk = ~np.isnan(c_in) & ~np.isnan(c_out)
            if s in outs:
                okk &= outs[s][2]["kept_mask"]  # sparse settings: only the hits that actually strike
            rows[s] = float(np.corrcoef(c_in[okk], c_out[okk])[0, 1]) if okk.sum() > 4 else float("nan")
        div_per[name]["centroid_corr_with_take"] = rows
        raw = np.array([param_vector(*e["modes"]) for e in ex["evs"]])
        sd, mu = raw.std(0) + 1e-9, raw.mean(0)
        dist = {}
        for s, pv in [("raw_fit", raw)] + [(s, outs[s][2]["params"]) for s in names]:
            z = (pv - mu) / sd
            dm = np.linalg.norm(z[:, None] - z[None], axis=2)
            dist[s] = float(dm[np.triu_indices(len(z), 1)].mean())
        div_per[name]["hit_param_dist"] = dist
        div_per[name]["hf8k_pct"] = {s: 100 * hf_share(outs[s][1]) for s in names}
        div_per[name]["hf8k_pct"]["take"] = 100 * hf_share(ex["x"])
        div_per[name]["dead_air_pct"] = {s: 100 * dead_air(outs[s][1]) for s in names}
        div_per[name]["dead_air_pct"]["take"] = 100 * dead_air(render.for_listening(ex["x"].copy(), SR)[0])
        div_per[name]["onsets"] = {s: metrics["files"][f"{name}__{s}.wav"]["onsets"] for s in names}
        div_per[name]["onsets"]["take"] = int(len(ex["picked"]))
        print(f"{name}: distances min {d[iu].min():.2f} max {d[iu].max():.2f} (timbre-only max {max(tm.values()):.2f}); "
              f"centroid corr {', '.join(f'{k[:6]} {v:.2f}' for k, v in rows.items())}")
        print(f"   hf8k % {', '.join(f'{k[:6]} {v:.2f}' for k, v in div_per[name]['hf8k_pct'].items())}")
        print(f"   dead air % {', '.join(f'{k[:6]} {v:.1f}' for k, v in div_per[name]['dead_air_pct'].items())}")
        print(f"   onsets {div_per[name]['onsets']}")
    allw = [OUT / f"{n}__{s}.wav" for n in exs for s in names]
    t, mo = diversity.distances(allw)
    dall = diversity.combine(t, mo)
    iu = np.triu_indices(len(dall), 1)
    metrics["all20_distance"] = {"mean": float(dall[iu].mean()), "min": float(dall[iu].min()), "max": float(dall[iu].max())}
    metrics["diversity"] = div_per
    for s in names:
        rows = [(f"{n} ({ex['kind']})  {s}", results[n][0][s][1][: 14 * SR]) for n, ex in exs.items()]
        spectrogram_png(PNG / f"{s}.png", rows, f"{s}: first 14 s of each excerpt")
    spectrogram_png(PNG / "original.png", [(f"{n} original", exs[n]["x"][: 14 * SR]) for n in exs], "the takes (normalised)")
    if long_ex:
        yl = results[LONG[0]][0][LONG_SETTING[0]][1]
        spectrogram_png(PNG / "long_material_walk.png", [("long first 45 s", yl[: 45 * SR]), ("long last 45 s", yl[-45 * SR :])], "long render")
    metrics["timings"]["total_s"] = time.time() - T0
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=1, default=float))
    write_notes(exs, long_ex, metrics)
    print(f"\ntotal {metrics['timings']['total_s']:.0f}s")


def write_notes(exs, long_ex, metrics) -> None:
    L = ["# modal-fit", "",
         "Measured, not heard. Every hit refitted as a struck inharmonic object, then pushed from the fit into five different instruments. Timing is his; nothing is on a grid.", "",
         "## Technique (four sentences)", "",
         "Each analyser onset is cut 20 to 400 ms and its tail fitted by up to 24 damped modes (zero-padded long STFT, prominence peaks, decay regression, bounded least-squares polish), with the rest kept as a 24-band noise residual (100 Hz to 20 kHz) and the first 3 to 10 ms of his real transient kept as the strike that also excites the resonators. "
         "Each hit gets its own mode count, material law (per class: kick, snare, hat), decay, detune and excitation from its brightness, loudness and length, and a closed-loop tilt pulls its early centroid toward the one he made. "
         "Hums are tracked as partials and resynthesised as stretched or squeezed banks with bounded contrast, vibrato and exaggerated glide, while the breath floor between hits and notes is kept as a continuous noise-excited modal comb that follows his level and spectrum. "
         "Settings differ in mode count, material per class, register, density, donor body and distance from the fit; D-style cross-synthesis picks the donor body within the same class.", "",
         "## Files (48 kHz, -16 LUFS, lookahead-limited, true peak at most -1.5 dBTP)", "",
         "Per excerpt, five settings:",
         "- glass_shards_sparse: 6 modes, only the louder half of the hits strike, bar and steel laws overshot, +7 to +12 semitones, long ring, energy above 8 kHz on purpose (hf_gain 2.5, noise highs x3), shimmering breath bed on a glass comb.",
         "- steel_plate_swarm: dense, 24 modes, plate law, wood-to-steel by class, +-5 semitones by class, contact buzz, plate-tuned bed.",
         "- bell_choir_by_class: 8 modes, kicks as low bells (-12), snares as steel-glass, hats as high bells (+7), 7-cent beating pairs, continuous per-hit detune, hums as bell partials with vibrato and glide.",
         "- wood_crossed_dry: strike of hit i on the body of a similar hit of the same class (3rd nearest), 3 to 7 modes, short wood decays, contact buzz.",
         "- far_gong_drone: far from the fit, down 9 to 24 semitones, five times longer ring, smeared contrast, a low gong bed and a stretched hum bank.",
         "Per excerpt, one file each; " + (f"plus takedown0-65-155__material_walk_long.wav: 90 s of take 0, latex to wood to steel to glass to bell and back with his loudness." if long_ex else ""), ""]
    for name, ex in exs.items():
        L.append(f"- {name} ({ex['kind']}): {len(ex['evs'])} fitted events")
    L += ["", "## Timings (s)", "", "```", json.dumps(metrics["timings"], indent=1), "```", "",
          "## Measurements", "", "```", json.dumps({k: v for k, v in metrics.items() if k in ("diversity", "all20_distance", "keys_hz_pitchclass")}, indent=1, default=float), "```", "",
          "Per-file peak, true peak, LUFS, share of power above 8 kHz, dead-air share and analyser onset count are in metrics.json."]
    (OUT / "notes.md").write_text("\n".join(L))


if __name__ == "__main__":
    main()
