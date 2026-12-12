"""Prepared: every drum is a piano string with something wedged into it.

John Cage's prepared piano and Aphex Twin's Drukqs, as a drum kit. Each voice is
a bank of stiff-string modes (f_n = n f0 sqrt(1 + B n^2)), two or three
slightly detuned strings per note so unisons beat, struck by a hammer built
from the founder's own mouth transient (hardness from velocity and brightness).
The preparations are physics inside the voice:

  rubber    kills upper modes, shortens the ring, bends the lowest modes, and the
            string's tension rises on a hard hit (a small pitch drop) -> the kick
  bolt+screw added mass shifts the modes inharmonically; a screw sitting on the
            string is a one-sided contact, so the string rattles against it
            (contact force fed back into every mode) -> the snare's wires
  paper+coin a coin between strings is a tiny two-sided gap: sizzle -> the hats
  felt      a muted, palm-damped low string that rings until the next note -> bass

Kick: the lowest strings, an octave under the bass note. Snare: middle strings
on the root and fifth of the bass note. Hats: top-octave strings on the key's
notes. Bass: the hum's notes, struck where the kicks fall. Every struck string
also drives six undamped strings tuned to the current chord (sympathetic halo),
inside the voice, so the halo follows the bass note.

Performance: as performed (swing, velocities, brightness). Bars 5-8: the
rubber is pulled out of the kick and the dampers lift (longer rings, louder
halo), and every bass note gets an answer two octaves up on soft felted
strings, three sixteenths late.

Intended aliasing: the contact nonlinearity is not band-limited; it is the
buzz. Dropped modes above 0.46 fs keep the rest clean.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402
from sketch import filt, pad_to  # noqa: E402

TAU = 2 * np.pi
A_MINOR = (9, 11, 0, 2, 4, 5, 7)
LEVEL = {"kick": 1.8, "snare": 1.5, "hat": 2.6, "bass": 0.17}
ROLE_IDX = {"kick": 0, "snare": 1, "hat": 2, "bass": 3, "echo": 4}


@njit
def _run(exc, n_main, n_total, w0, r, inp, glide, gtau, gp, gn, kc, cd, hw, hr, hg, nt):
    K = len(w0)
    H = len(hw)
    y1 = np.zeros(K)
    y2 = np.zeros(K)
    r2 = r * r
    c1 = np.empty(K)
    base = np.empty(K)
    for k in range(K):
        base[k] = 2.0 * r[k] * np.cos(w0[k])
        c1[k] = base[k]
    h1 = np.zeros(H)
    h2 = np.zeros(H)
    hc = 2.0 * hr * np.cos(hw)
    hr2 = hr * hr
    out = np.zeros(n_total)
    F = 0.0
    xprev = 0.0
    gl = glide
    dec = np.exp(-1.0 / gtau)
    for i in range(n_total):
        x = 0.0
        if i < n_main:
            if gl > 1e-4:
                for k in range(K):
                    c1[k] = 2.0 * r[k] * np.cos(w0[k] * (1.0 + gl))
                gl *= dec
            e = exc[i] + F
            for k in range(K):
                yn = c1[k] * y1[k] - r2[k] * y2[k] + inp[k] * e
                y2[k] = y1[k]
                y1[k] = yn
                x += yn
            F = 0.0
            if kc > 0.0:
                if x > gp:
                    F = -kc * (x - gp) - cd * (x - xprev)
                elif x < -gn:
                    F = -kc * (x + gn) - cd * (x - xprev)
                if F > 4.0:
                    F = 4.0
                elif F < -4.0:
                    F = -4.0
            xprev = x
        if nt > 0 and i < n_main and i >= n_main - nt:  # the damper comes down over a few ms, not as a step
            x *= 0.5 * (1.0 + np.cos(np.pi * (i - (n_main - nt)) / nt))
        s = x
        for j in range(H):
            yn = hc[j] * h1[j] - hr2[j] * h2[j] + hg[j] * x
            h2[j] = h1[j]
            h1[j] = yn
            s += yn
        out[i] = s
    return out


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def r_of(t60: float, sr: int) -> float:
    return float(np.exp(-6.908 / (max(t60, 0.004) * sr)))


def build_modes(f0s, cents, weights, nmax, B, pos, t60, tilt, bend, nbend, mass, xb, alpha, rng, sr, btilt=0.0):
    W, T, G = [], [], []
    for f0, c, wt in zip(f0s, cents, weights):
        f0c = f0 * 2 ** (c / 1200)
        for n in range(1, nmax + 1):
            f = n * f0c * np.sqrt(1 + B * n * n)
            if mass:
                f *= 1 - mass * np.sin(np.pi * n * xb) ** 2
            if bend and n <= nbend:
                f *= 1 + rng.uniform(-bend, bend)
            if f > 0.46 * sr:
                break
            g = (0.2 + abs(np.sin(np.pi * n * pos))) / n**alpha
            W.append(TAU * f / sr)
            T.append(t60 / (1 + tilt * (n - 1)) * rng.uniform(0.85, 1.15))
            G.append(g * wt * (f / 400.0) ** btilt)
    return np.array(W), np.array(T), np.array(G)


def hammer(n: int, sr: int, hard: float, mouth: np.ndarray, mix: float) -> np.ndarray:
    exc = np.zeros(n)
    w = max(2, int(sr * (0.00008 + 0.0022 * (1 - hard) ** 2)))
    exc[:w] = np.sin(np.pi * np.arange(w) / w)
    if len(mouth) > 16 and mix > 0:
        m = mouth[: int(0.012 * sr)].astype(float).copy()
        m = filt(m, "hp", 90.0, 0.7, sr)
        m = filt(m, "lp", 1200 + 14000 * hard**1.5, 0.7, sr)
        m *= np.hanning(2 * len(m))[len(m):] ** 0.5
        m /= np.abs(m).max() + 1e-9
        exc[: len(m)] += mix * m
    return exc


def halo_bank(bass_midi: int, sr: int, gain: float, t60: float):
    pc = bass_midi % 12
    i = A_MINOR.index(pc) if pc in A_MINOR else 0
    tones = [A_MINOR[(i + d) % 7] for d in (0, 2, 4)]
    ws, rs, gs = [], [], []
    for k, t in enumerate(tones):
        for oc, gg in ((60, 1.0), (72, 0.7)):
            m = oc + ((t - oc) % 12)
            ws.append(TAU * midi_hz(m) / sr)
            rs.append(r_of(t60 * (1 - 0.15 * k), sr))
            gs.append(gain * gg * (1 - rs[-1]) * 6.0)
    return np.array(ws), np.array(rs), np.array(gs)


def string_voice(spec: dict, mouth, vel, bright, bass_midi, rng, sr, halo_gain, halo_t60, n_cap):
    W, T, G = build_modes(spec["f0s"], spec["cents"], spec["weights"], spec["nmax"], spec["B"], spec["pos"], spec["t60"],
                          spec["tilt"], spec.get("bend", 0.0), spec.get("nbend", 0), spec.get("mass", 0.0),
                          spec.get("xb", 0.3), spec.get("alpha", 0.6), rng, sr, spec.get("btilt", 0.0) * (bright - 0.45))
    n_main = int(min(n_cap, 0.9 * T.max()) * sr)
    hz_, hr_, hg_ = halo_bank(bass_midi, sr, halo_gain, halo_t60)
    n_total = n_main + (int(0.8 * halo_t60 * sr) if halo_gain > 0 else 0)
    hard = float(np.clip(spec["hard0"] + 0.15 * vel + 0.8 * (bright - 0.3), 0, 1))
    exc = pad_to(hammer(n_main, sr, hard, mouth, spec["mouth"] * (0.4 + 0.6 * bright)), n_main)
    exc = np.concatenate([exc, np.zeros(n_total - n_main)])
    r = np.array([r_of(t, sr) for t in T])
    nt = int(0.012 * sr)
    sc = G * np.sin(W)
    amp = 0.35 + 0.65 * vel
    st = spec["stiff"]
    # reference pass without contact: sets the scale the obstacle's gap is measured against
    ref = _run(exc, n_main, n_main, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, 9.0, 9.0, 0.0, 0.0, hz_[:0], hr_[:0], hg_[:0], 0)
    peak = np.abs(ref).max() + 1e-9
    if st > 0:
        Lc = float(np.sum(G * G * np.sin(W)))
        kc = st / Lc
        y = _run(exc * amp, n_main, n_total, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, spec["gp"] * peak * amp,
                 spec["gn"] * peak * amp, kc, 0.3 * kc, hz_, hr_, hg_, nt)
    else:
        y = _run(exc * amp, n_main, n_total, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, 9.0, 9.0, 0.0, 0.0, hz_, hr_, hg_, nt)
    y = y / (peak * amp) * amp
    y = filt(y, "hp", spec.get("hp", 28.0), 0.7, sr)
    d = spec["drive"] * (0.7 + 0.6 * vel)
    y = np.tanh(d * y) / np.tanh(d)
    return y


def fade_out(y, n):
    n = min(n, len(y))
    if n > 0:
        y[-n:] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
    return y


def nearest_pc(m_target: float, pcs=A_MINOR) -> float:
    best = min(range(int(m_target) - 7, int(m_target) + 8), key=lambda m: (m % 12 not in pcs, abs(m - m_target)))
    return best


def bass_at(loop, sample: int) -> int:
    cur = loop.bass[-1].midi if loop.bass else 45
    for b in sorted(loop.bass, key=lambda b: b.start):
        if b.start <= sample:
            cur = b.midi
    return cur


# ------------------------------------------------------------------ voices


def kick_spec(bm: int, vel, bright, p, opened):
    m = bm - 12
    while m < 25:
        m += 12
    f0 = midi_hz(m)
    c = p["kick_cents"]
    return dict(f0s=[f0, f0, f0], cents=[-c, 0.0, c * 1.3], weights=[1.0, 0.9, 0.8], nmax=28, B=p["kick_B"], pos=p["kick_pos"],
                t60=(0.40 if opened else 0.26) * p["kick_len"], tilt=(0.5 if opened else 1.6), bend=0.0 if opened else p["kick_bend"],
                nbend=5, alpha=1.35, glide=(0.04 if opened else 0.10) * p["kick_glide"], gtau=0.030, gp=0.55, gn=0.9, stiff=0.35,
                hard0=0.3, btilt=1.5, mouth=0.5, drive=p["kick_drive"], hp=30.0), 0.6


def snare_spec(bm: int, vel, bright, p, opened):
    t = nearest_pc(57 + (bm - 57) % 12)  # the bass note's pitch class, in the octave from A3
    f0a = midi_hz(t)
    f0b = midi_hz(nearest_pc(t + p["snare_int"]))  # a fifth (or a minor third or seventh) above it, kept in A minor
    c = p["snare_cents"]
    return dict(f0s=[f0a, f0a, f0a, f0b, f0b], cents=[-c, 0.0, c * 1.4, -c * 0.4, c], weights=[1.0, 0.9, 0.8, 0.6, 0.55], nmax=30,
                B=p["snare_B"], pos=0.112, t60=(0.30 if opened else 0.24) * p["snare_len"], tilt=0.55, mass=p["snare_mass"], xb=0.37,
                alpha=-0.45, glide=0.03, gtau=0.015, gp=p["screw_gap"], gn=0.9, stiff=0.88, hard0=0.45, btilt=2.2, mouth=1.0,
                drive=p["snare_drive"], hp=90.0), 0.45


def hat_spec(bm: int, vel, bright, dur, p, opened):
    t = nearest_pc(79 + 12 * bright * p["hat_span"])
    f0 = midi_hz(t)
    coin = bright > p["coin_at"]
    c = 12.0
    return dict(f0s=[f0, f0, f0 * 1.5], cents=[-c, c, 0.0], weights=[1.0, 0.8, 0.55], nmax=14, B=p["hat_B"], pos=0.09,
                t60=(0.07 + 0.2 * max(dur - 0.05, 0) + (0.05 if opened else 0)) * p["hat_len"], tilt=0.15, alpha=-0.2, glide=0.0, gtau=0.01,
                gp=0.04 if coin else 0.12, gn=0.04 if coin else 0.12, stiff=0.9 if coin else 0.7, hard0=0.55, btilt=1.2, mouth=0.9,
                drive=p["hat_drive"], hp=900.0), 0.25


def bass_spec(midi: int, vel, brt, p, opened, dur):
    f0 = midi_hz(midi)
    c = p["bass_cents"]
    return dict(f0s=[f0, f0, f0], cents=[-c, 0.0, c], weights=[1.0, 0.95, 0.9], nmax=24, B=p["bass_B"], pos=0.14,
                t60=(1.0 if opened else 0.62) * p["bass_len"], tilt=0.22 if opened else 0.5, alpha=0.5, glide=0.012, gtau=0.02, gp=0.8,
                gn=0.8, stiff=0.3, hard0=0.1, mouth=0.15, drive=p["bass_drive"], hp=40.0), dur


def params(rng) -> dict:
    d = dict(kick_cents=3.0, kick_B=0.0012, kick_pos=0.13, kick_len=1.0, kick_bend=0.03, kick_glide=1.0, kick_drive=1.6,
             snare_int=7, snare_cents=9.0, snare_B=0.004, snare_len=1.0, snare_mass=0.07, screw_gap=0.10, snare_drive=2.0,
             hat_span=0.9, hat_B=0.02, hat_len=1.0, coin_at=0.5, hat_drive=1.4,
             bass_cents=2.2, bass_B=0.0006, bass_len=1.0, bass_drive=1.5,
             halo=0.08, halo_t60=1.3, echo_semi=24, echo_at=3.0, echo_gain=0.25, open_halo=1.3, ghost_at=1.5, ghost_gain=0.5, bass_up=0)
    if rng is None:
        return d
    d.update(kick_cents=rng.uniform(2, 8), kick_B=rng.uniform(0.0006, 0.004), kick_pos=rng.uniform(0.1, 0.18), kick_len=rng.uniform(0.8, 1.3),
             kick_bend=rng.uniform(0.0, 0.07), kick_glide=rng.uniform(0.6, 1.8), kick_drive=rng.uniform(1.2, 2.6),
             snare_int=int(rng.choice([7, 3, 10])), snare_cents=rng.uniform(5, 16), snare_B=rng.uniform(0.002, 0.012),
             snare_len=rng.uniform(0.8, 1.3), snare_mass=rng.uniform(0.03, 0.14), screw_gap=rng.uniform(0.04, 0.22),
             snare_drive=rng.uniform(1.5, 3.0), hat_span=rng.uniform(0.5, 1.2), hat_B=rng.uniform(0.008, 0.05),
             hat_len=rng.uniform(0.8, 1.4), coin_at=rng.uniform(0.2, 0.8), hat_drive=rng.uniform(1.0, 2.2),
             bass_cents=rng.uniform(1.0, 4.5), bass_B=rng.uniform(0.0003, 0.002), bass_len=rng.uniform(0.8, 1.4),
             bass_drive=rng.uniform(1.0, 2.4), halo=rng.uniform(0.05, 0.14), halo_t60=rng.uniform(1.0, 2.0),
             echo_semi=int(rng.choice([24, 19, 31])), echo_at=float(rng.choice([2.0, 3.0, 3.0, 1.5])), echo_gain=rng.uniform(0.25, 0.5),
             ghost_at=float(rng.choice([0.5, 1.5, 2.5, 1.0])), ghost_gain=rng.uniform(0.35, 0.7), bass_up=int(rng.choice([0, 0, 12])))
    return d


def vel_gain(v: float) -> float:
    return 10 ** ((v - 1) * 24 / 20)


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    sr = loop.sr
    n = loop.n
    out = np.zeros(2 * n)
    six = loop.sixteenth * sr
    half = 64  # slot where bar 5 starts
    fade = int(0.004 * sr)

    def swung(pos: float) -> int:
        i = int(np.floor(pos + 1e-9))
        fr = pos - i
        a = (i + loop.swing * (i % 2)) * six
        b = (i + 1 + loop.swing * ((i + 1) % 2)) * six
        return int(round(a + (b - a) * fr))

    def place(y, n0, level):
        y = y[: len(out) - n0]
        out[n0 : n0 + len(y)] += y * level

    for role in ("kick", "snare", "hat"):
        group = sorted((h for h in loop.hits if h.role == role), key=lambda h: h.sample)
        for i, h in enumerate(group):
            rng = np.random.default_rng([roll, ROLE_IDX[role], h.src & 0xFFFFFF])
            bm = bass_at(loop, h.sample)
            opened = h.slot >= half
            mouth = np.asarray(h.mouth, float)
            if role == "kick":
                spec, cap = kick_spec(bm, h.vel, h.bright, p, opened)
            elif role == "snare":
                spec, cap = snare_spec(bm, h.vel, h.bright, p, opened)
            else:
                spec, cap = hat_spec(bm, h.vel, h.bright, h.dur, p, opened)
            hg = p["halo"] * (p["open_halo"] if opened else 1.0) * (0.3 if role == "hat" else 1.0)
            y = string_voice(spec, mouth, h.vel, h.bright, bm, rng, sr, hg, p["halo_t60"] * (1.4 if opened else 1.0), cap)
            if role == "hat":  # a hat chokes the previous hat; the others ring
                pass
            if i + 1 < len(group) and role in ("kick", "hat"):
                room = group[i + 1].sample - h.sample + fade
                if room < len(y):
                    y = fade_out(y[:room].copy(), fade)
            place(fade_out(y, fade), h.sample, LEVEL[role] * vel_gain(h.vel))
            if role == "snare" and opened:  # bars 5-8: the screw keeps rattling after the stroke, a soft ghost between the hits
                spec, cap = snare_spec(bm + 12, h.vel, h.bright, p, True)
                spec.update(t60=0.12, mouth=0.0, hard0=0.5)
                g = string_voice(spec, np.zeros(0), 0.35 * h.vel + 0.15, 0.4, bm, np.random.default_rng([roll, 7, h.src & 0xFFFFFF]), sr, 0.0, 1.0, 0.2)
                place(fade_out(g, fade), swung(h.slot + p["ghost_at"]), LEVEL[role] * p["ghost_gain"] * vel_gain(h.vel))

    notes = sorted(loop.bass, key=lambda b: b.start)
    for i, b in enumerate(notes):
        nxt = notes[(i + 1) % len(notes)].start + (n if i + 1 == len(notes) else 0)
        dur = float(np.clip((nxt - b.start) / sr, 0.12, 1.0))
        slot = b.start / six
        opened = slot >= half
        rng = np.random.default_rng([roll, ROLE_IDX["bass"], b.start & 0xFFFFFF])
        spec, cap = bass_spec(b.midi + p["bass_up"], b.vel, b.brt, p, opened, dur)
        y = string_voice(spec, np.zeros(0), b.vel, b.brt, b.midi, rng, sr, p["halo"] * (p["open_halo"] if opened else 1.0),
                         p["halo_t60"] * (1.4 if opened else 1.0), cap)
        hold_n = int(dur * sr)
        if hold_n < len(y):  # the damper comes down at the next note; the halo keeps ringing
            y[:hold_n] = y[:hold_n]
            y[hold_n : hold_n + int(0.02 * sr)] *= np.linspace(1, 0.35, min(len(y) - hold_n, int(0.02 * sr)))
            y[hold_n + int(0.02 * sr) :] *= 0.35
        place(fade_out(y, fade), b.start, LEVEL["bass"] * vel_gain(b.vel))
        if opened:  # answer two octaves up, felted, three sixteenths late
            em = b.midi + p["echo_semi"]
            while em > 88:
                em -= 12
            em = int(nearest_pc(em))  # the echo stays in A minor whatever interval the roll picks
            e0 = swung(slot + p["echo_at"])
            rng = np.random.default_rng([roll, ROLE_IDX["echo"], b.start & 0xFFFFFF])
            spec, cap = bass_spec(em, b.vel, 0.5, p, False, 0.5)
            spec.update(t60=0.45, tilt=1.2, B=0.0004, nmax=10, pos=0.12, mouth=0.0, drive=1.1, hp=150.0, stiff=0.0, hard0=0.0)
            y = string_voice(spec, np.zeros(0), 0.55 * b.vel, 0.2, em, rng, sr, 0.0, 1.0, 0.5)
            place(fade_out(y, fade), e0, p["echo_gain"] * vel_gain(b.vel) * LEVEL["bass"] * 1.4)
    return out


def _fallback(*a, **k):
    return np.zeros(8)


PALETTE = sketch.Palette(
    "prepared",
    "Every drum is a piano string with a bolt, rubber, paper or coin wedged in it, struck by your own mouth hits.",
    {"kick": _fallback, "snare": _fallback, "hat": _fallback}, _fallback, params,
    {"kick": 1.0, "snare": 0.8, "hat": 0.5, "phrase": 0.5})
PALETTE.render_loop = render_loop
