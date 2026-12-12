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

The halo breathes: in bars 1-4 it is short and quiet and each voice ducks it with its own envelope; it opens in bars 5-8.

Rerolls: roll 1 is the performance as played. A later roll is one of two other readings, each with its own preparation
set, chord voicing and string tuning: half-time (backbeat on beat 3, thinned hats, kicks on the bar line, looser heavier
strings), or the hats on a dotted-eighth grid across the backbeat (tighter, drier, more inharmonic strings).

Intended aliasing: the contact nonlinearity is not band-limited; it is the
buzz. Dropped modes above 0.46 fs keep the rest clean.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402
from sketch import filt, pad_to  # noqa: E402

TAU = 2 * np.pi
A_MINOR = (9, 11, 0, 2, 4, 5, 7)
LEVEL = {"kick": 1.45, "snare": 1.8, "hat": 3.2, "bass": 0.17}
ROLE_IDX = {"kick": 0, "snare": 1, "hat": 2, "bass": 3, "echo": 4}


@njit
def _run(exc, n_main, n_total, w0, r, inp, glide, gtau, gp, gn, kc, cd, hw, hr, hg, nt, duck, dref):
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
    env = 0.0
    edec = np.exp(-1.0 / 2400.0)  # the follower lets go over about 50 ms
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
        ax = abs(x)
        env = ax if ax > env else env * edec
        hs = 0.0
        for j in range(H):
            yn = hc[j] * h1[j] - hr2[j] * h2[j] + hg[j] * x
            h2[j] = h1[j]
            h1[j] = yn
            hs += yn
        # the halo is ducked by the hit's own envelope: shut while the string speaks, opening as it dies away
        out[i] = x + hs * (1.0 - duck * min(1.0, env / dref))
    return out


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def r_of(t60: float, sr: int) -> float:
    return float(np.exp(-6.908 / (max(t60, 0.004) * sr)))


FMAX = 9500.0  # no string mode above this: sparse inharmonic lines up there were the "low bitrate" sound
FKNEE = 5000.0  # modes above it fade in gain and in ring, so the top of the spectrum is a haze of short decays, not held lines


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
            if f > FMAX:
                break
            g = (0.2 + abs(np.sin(np.pi * n * pos))) / n**alpha
            top = (f / FKNEE) ** 2 if f > FKNEE else 0.0
            W.append(TAU * f / sr)
            T.append(t60 / (1 + tilt * (n - 1)) * rng.uniform(0.85, 1.15) / (1 + 3.0 * top))
            G.append(g * wt * (f / 400.0) ** btilt / (1 + top * top))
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


def halo_bank(bass_midi: int, sr: int, gain: float, t60: float, deg=(0, 2, 4), octs=((72, 1.0), (84, 0.5))):
    pc = bass_midi % 12
    i = A_MINOR.index(pc) if pc in A_MINOR else 0
    tones = [A_MINOR[(i + d) % 7] for d in deg]
    ws, rs, gs = [], [], []
    for k, t in enumerate(tones):
        for oc, gg in octs:
            m = oc + ((t - oc) % 12)
            ws.append(TAU * midi_hz(m) / sr)
            rs.append(r_of(t60 * (1 - 0.15 * k), sr))
            gs.append(gain * gg * (1 - rs[-1]) * 6.0)
    return np.array(ws), np.array(rs), np.array(gs)


def string_voice(spec: dict, mouth, vel, bright, bass_midi, rng, sr, halo_gain, halo_t60, n_cap, duck=0.0, deg=(0, 2, 4), octs=((72, 1.0), (84, 0.5))):
    W, T, G = build_modes(spec["f0s"], spec["cents"], spec["weights"], spec["nmax"], spec["B"], spec["pos"], spec["t60"],
                          spec["tilt"], spec.get("bend", 0.0), spec.get("nbend", 0), spec.get("mass", 0.0),
                          spec.get("xb", 0.3), spec.get("alpha", 0.6), rng, sr, spec.get("btilt", 0.0) * (bright - 0.45))
    n_main = int(min(n_cap, 0.9 * T.max()) * sr)
    hz_, hr_, hg_ = halo_bank(bass_midi, sr, halo_gain, halo_t60, deg, octs)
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
    ref = _run(exc, n_main, n_main, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, 9.0, 9.0, 0.0, 0.0, hz_[:0], hr_[:0], hg_[:0], 0, 0.0, 1.0)
    peak = np.abs(ref).max() + 1e-9
    if st > 0:
        Lc = float(np.sum(G * G * np.sin(W)))
        kc = st / Lc
        y = _run(exc * amp, n_main, n_total, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, spec["gp"] * peak * amp,
                 spec["gn"] * peak * amp, kc, 0.3 * kc, hz_, hr_, hg_, nt, duck, peak * amp * 0.5)
    else:
        y = _run(exc * amp, n_main, n_total, W, r, sc, spec["glide"] * amp, spec["gtau"] * sr, 9.0, 9.0, 0.0, 0.0, hz_, hr_, hg_, nt, duck, peak * amp * 0.5)
    y = y / (peak * amp) * amp
    y = filt(y, "hp", spec.get("hp", 28.0), 0.7, sr)
    d = spec["drive"] * (0.7 + 0.6 * vel)
    y = np.tanh(d * y) / np.tanh(d)
    y = filt(filt(filt(y, "lp", 9000.0, 0.6, sr), "lp", 9000.0, 0.6, sr), "lp", 11000.0, 0.7, sr)  # the drive's own overtones and the contact's aliasing stay below the strings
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
                t60=(0.40 if opened else 0.26) * p["kick_len"], tilt=(1.0 if opened else 1.6), bend=0.0 if opened else p["kick_bend"],
                nbend=5, alpha=1.6, glide=(0.04 if opened else 0.10) * p["kick_glide"], gtau=0.030, gp=0.55, gn=0.9, stiff=0.35,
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


BASE = dict(variant="as performed", time="as", deg=(0, 2, 4), octs=((60, 0.5), (72, 1.0), (84, 0.6)),
            kick_cents=3.0, kick_B=0.0012, kick_pos=0.13, kick_len=1.0, kick_bend=0.03, kick_glide=1.0, kick_drive=1.6,
            snare_int=7, snare_cents=9.0, snare_B=0.004, snare_len=1.0, snare_mass=0.07, screw_gap=0.10, snare_drive=2.0,
            hat_span=0.9, hat_B=0.02, hat_len=1.0, coin_at=0.5, hat_drive=1.4,
            bass_cents=2.2, bass_B=0.0006, bass_len=1.0, bass_drive=1.5,
            halo=0.08, halo_shut=0.45, halo_t60_shut=0.20, halo_t60=1.8, duck_shut=0.75, duck_open=0.35, open_halo=1.3,
            echo_semi=24, echo_at=3.0, echo_gain=0.25, ghost_at=1.5, ghost_gain=0.5, bass_up=0)

# Three designed variants. A is the performance as played. B plays it in half-time (backbeat on beat 3, hats thinned,
# kicks only on the bar line) on looser, heavier, longer-ringing preparations. C leaves the backbeat alone and sets
# the hats on a dotted-eighth grid across it, on tighter, drier, more inharmonic strings.
VARIANT_B = dict(variant="half-time", time="half", deg=(0, 4, 6), kick_cents=6.0, kick_B=0.003, kick_pos=0.16, kick_len=0.9,
                 kick_bend=0.02, kick_glide=1.0, kick_drive=1.8, lv_kick=0.85, lv_snare=0.8, lv_hat=1.0, snare_int=3, snare_cents=13.0, snare_B=0.009, snare_len=1.35,
                 snare_mass=0.13, screw_gap=0.20, snare_drive=2.4, hat_span=1.15, hat_B=0.045, hat_len=1.4, coin_at=0.25,
                 hat_drive=1.8, bass_cents=3.5, bass_B=0.0015, bass_len=1.3, bass_drive=1.2, halo=0.07, halo_t60_shut=0.30,
                 echo_semi=19, echo_at=4.0, echo_gain=0.4, ghost_at=2.5, ghost_gain=0.6, bass_up=0)
VARIANT_C = dict(variant="hats across the beat", time="poly", deg=(0, 3, 4), kick_cents=2.0, kick_B=0.0007, kick_pos=0.11,
                 kick_len=0.75, kick_bend=0.07, kick_glide=0.7, kick_drive=2.6, lv_snare=1.25, lv_hat=1.2, snare_int=10, snare_cents=6.0, snare_B=0.0025,
                 snare_len=0.8, snare_mass=0.04, screw_gap=0.05, snare_drive=1.6, hat_span=0.6, hat_B=0.05, hat_len=0.9,
                 coin_at=0.75, hat_drive=1.1, bass_cents=1.2, bass_B=0.0004, bass_len=0.85, bass_drive=2.2, halo=0.06,
                 halo_t60_shut=0.14, echo_semi=31, echo_at=1.5, echo_gain=0.3, ghost_at=0.5, ghost_gain=0.4, bass_up=12)


def params(rng) -> dict:
    d = dict(BASE)
    if rng is None:
        return d
    k = int(rng.integers(0, 2))  # roll 1 is always A, so a reroll is one of the two other readings
    v = (VARIANT_B, VARIANT_C)[k]
    d.update(v)
    j = lambda k, lo, hi: d.__setitem__(k, d[k] * rng.uniform(lo, hi))  # noqa: E731
    for k in ("kick_len", "snare_len", "hat_len", "bass_len", "kick_drive", "snare_drive", "hat_drive", "bass_drive", "halo"):
        j(k, 0.85, 1.18)
    for k in ("kick_B", "snare_B", "hat_B", "bass_B"):
        j(k, 0.6, 1.6)
    for k in ("kick_glide", "kick_cents", "snare_cents", "screw_gap", "snare_mass"):
        j(k, 0.75, 1.3)
    d["coin_at"] = float(np.clip(d["coin_at"] + rng.uniform(-0.12, 0.12), 0.1, 0.9))
    d["echo_gain"] *= rng.uniform(0.8, 1.25)
    if d["time"] == "half":
        d["snare_int"] = int(rng.choice([3, 10, 7]))
    return d


def vel_gain(v: float) -> float:
    return 10 ** ((v - 1) * 24 / 20)


def plan_hits(loop, p: dict, six: float, swung, slots: int = 128):
    """Where each hit plays: (hit, sample, slot). A as performed; B in half-time; C with the hats on a 3-sixteenth grid."""
    n = loop.n
    out = {"kick": [], "snare": [], "hat": []}
    by = {r: sorted((h for h in loop.hits if h.role == r), key=lambda h: h.sample) for r in out}
    mode = p["time"]
    if mode == "as":
        for r in out:
            out[r] = [(h, h.sample, h.slot) for h in by[r]]
        return out

    def move(h, new_slot):  # keeps the hit's own micro-timing against the (swung) grid
        off = h.sample - swung(float(h.slot))
        return (h, int(round(swung(float(new_slot)) + off)) % n, new_slot % slots)

    if mode == "half":
        for h in by["kick"]:
            if h.slot % 16 in (7, 8, 9):
                continue
            out["kick"].append(move(h, h.slot))
        stay = {h.slot for h in by["snare"] if not (h.slot % 4 == 0 and h.slot % 16 in (4, 12))}
        for h in by["snare"]:
            b = h.slot % 16
            if h.slot % 4 == 0 and b == 4:
                continue
            if h.slot % 4 == 0 and b == 12:
                if h.slot - 4 in stay:  # a snare already sits on beat 3: no doubled hit
                    continue
                out["snare"].append(move(h, h.slot - 4))
            else:
                out["snare"].append(move(h, h.slot))
        for h in by["hat"]:
            if h.slot % 8 == 6:
                continue
            out["hat"].append(move(h, h.slot))
    else:
        out["kick"] = [move(h, h.slot) for h in by["kick"]]
        out["snare"] = [move(h, h.slot) for h in by["snare"]]
        hats = by["hat"]
        for k in range((slots - 2) // 3 + 1):  # 43 hats over 8 bars
            h = hats[(k * 7) % len(hats)]  # a walk through the performed hats, not the same ones in order
            out["hat"].append(move(h, 3 * k + 1))
    for r in out:
        out[r].sort(key=lambda t: t[1])
    return out


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    sr = loop.sr
    n = loop.n
    out = np.zeros(2 * n)
    six = loop.sixteenth * sr
    slots = int(round(n / six))  # 16ths in the loop: 16 a bar, 128 for the 8-bar loop
    half = slots // 2  # where the second half starts (bar 5 of 8)
    fade = int(0.004 * sr)
    deg = tuple(p["deg"])
    octs = tuple(p["octs"])

    def swung(pos: float) -> int:
        i = int(np.floor(pos + 1e-9))
        fr = pos - i
        a = (i + loop.swing * (i % 2)) * six
        b = (i + 1 + loop.swing * ((i + 1) % 2)) * six
        return int(round(a + (b - a) * fr))

    def place(y, n0, level):
        y = y[: len(out) - n0]
        out[n0 : n0 + len(y)] += y * level

    def halo_of(opened, role_scale):
        # shut (bars 1-4): short, quiet and ducked hard by the voice's own envelope; open (bars 5-8): long, louder, ducked lightly
        if opened:
            return p["halo"] * p["open_halo"] * role_scale, p["halo_t60"], p["duck_open"]
        return p["halo"] * p["halo_shut"] * role_scale, p["halo_t60_shut"], p["duck_shut"]

    plan = plan_hits(loop, p, six, swung, slots)
    for role in ("kick", "snare", "hat"):
        group = plan[role]
        for i, (h, sample, slot) in enumerate(group):
            rng = np.random.default_rng([roll, ROLE_IDX[role], h.src & 0xFFFFFF])
            bm = bass_at(loop, sample)
            opened = slot >= half
            mouth = np.asarray(h.mouth, float)
            if role == "kick":
                spec, cap = kick_spec(bm, h.vel, h.bright, p, opened)
            elif role == "snare":
                spec, cap = snare_spec(bm, h.vel, h.bright, p, opened)
            else:
                spec, cap = hat_spec(bm, h.vel, h.bright, h.dur, p, opened)
            hg, ht, hd = halo_of(opened, 0.3 if role == "hat" else 1.0)
            y = string_voice(spec, mouth, h.vel, h.bright, bm, rng, sr, hg, ht, cap, hd, deg, octs)
            if i + 1 < len(group) and role in ("kick", "hat"):  # a hit chokes the previous one of its kind; snares ring
                room = group[i + 1][1] - sample + fade
                if room < len(y):
                    y = fade_out(y[:room].copy(), fade)
            place(fade_out(y, fade), sample, LEVEL[role] * vel_gain(h.vel) * p.get("lv_" + role, 1.0))
            if role == "snare" and opened:  # bars 5-8: the screw keeps rattling after the stroke, a soft ghost between the hits
                spec, cap = snare_spec(bm + 12, h.vel, h.bright, p, True)
                spec.update(t60=0.12, mouth=0.0, hard0=0.5)
                g = string_voice(spec, np.zeros(0), 0.35 * h.vel + 0.15, 0.4, bm, np.random.default_rng([roll, 7, h.src & 0xFFFFFF]), sr, 0.0, 1.0, 0.2)
                place(fade_out(g, fade), swung(slot + p["ghost_at"]) + (0 if p["time"] == "as" else sample - swung(float(slot))),
                      LEVEL[role] * p["ghost_gain"] * vel_gain(h.vel))

    notes = sorted(loop.bass, key=lambda b: b.start)
    for i, b in enumerate(notes):
        nxt = notes[(i + 1) % len(notes)].start + (n if i + 1 == len(notes) else 0)
        dur = float(np.clip((nxt - b.start) / sr, 0.12, 1.0))
        slot = b.start / six
        opened = slot >= half
        rng = np.random.default_rng([roll, ROLE_IDX["bass"], b.start & 0xFFFFFF])
        spec, cap = bass_spec(b.midi + p["bass_up"], b.vel, b.brt, p, opened, dur)
        hg, ht, hd = halo_of(opened, 1.0)
        y = string_voice(spec, np.zeros(0), b.vel, b.brt, b.midi, rng, sr, hg, ht, cap, hd, deg, octs)
        hold_n = int(dur * sr)
        if hold_n < len(y):  # the damper comes down at the next note; the halo keeps ringing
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


# ------------------------------------------------------------------ abstract sections
#
# The same strings, played as an instrument instead of a kit. A hummed note is bowed (a jittering pulse train, the way
# a feedback exciter drives a string) with a hammer stroke on its front when the phrase restarts; under the melody the
# key's chord is bowed on six other strings, a bar at a time, chosen from the notes of that bar, so the halo becomes
# harmony and breathes with the founder's own level. The whistle is struck on coins and bolts. The noise is the kit
# shaken: every hit rattles a screw or a coin, on a bed of bowed buzzing strings that swells with the passage.

SR_TAIL = 4.0  # seconds a section may ring past its end


def bow_exc(n: int, f0: float, rng, sr: int, noise: float, lp_hz: float, jit: float = 0.004) -> np.ndarray:
    """A bow: one pulse per period with a slow wander in the period, mixed with noise, softened."""
    wander = filt(rng.standard_normal(n), "lp", 7.0, 0.7, sr)
    wander /= np.std(wander) + 1e-9
    ph = np.cumsum(f0 / sr * (1.0 + jit * wander))
    k = np.floor(ph)
    idx = np.nonzero(k[1:] > k[:-1])[0]
    t = (k[idx + 1] - ph[idx]) / (ph[idx + 1] - ph[idx] + 1e-12)  # where between the two samples the period ends
    e = np.zeros(n + 1)
    np.add.at(e, idx, 1.0 - t)
    np.add.at(e, idx + 1, t)
    e = e[:n]
    e = filt(e, "lp", lp_hz, 0.7, sr)
    e /= np.abs(e).max() + 1e-9
    if noise > 0:
        z = filt(rng.standard_normal(n), "lp", min(lp_hz, 4000.0), 0.7, sr)
        e = e + noise * z / (np.abs(z).max() + 1e-9)
    return e


def ring(spec: dict, exc: np.ndarray, n_main: int, rng, sr: int, rel_s: float = 0.0, n_bow: int = 0, strike: np.ndarray | None = None,
         strike_ratio: float = 1.0) -> np.ndarray:
    """Run a string bank on `exc` (peak-normalised through a linear pass so the contact gap is relative), optionally with a
    hammer stroke on the front scaled to `strike_ratio` times the bowed level; after `n_bow` the damper releases over `rel_s`."""
    W, T, G = build_modes(spec["f0s"], spec["cents"], spec["weights"], spec["nmax"], spec["B"], spec["pos"], spec["t60"], spec["tilt"], 0.0, 0,
                          0.0, 0.3, spec.get("alpha", 0.8), rng, sr, 0.0)
    r = np.array([r_of(t, sr) for t in T])
    sc = G * np.sin(W)
    z = np.zeros(0)
    exc = np.concatenate([exc[:n_main], np.zeros(max(0, n_main - len(exc)))])
    base = _run(exc, n_main, n_main, W, r, sc, 0.0, 1.0, 9.0, 9.0, 0.0, 0.0, z, z, z, 0, 0.0, 1.0)
    pk = np.abs(base).max() + 1e-9
    if strike is not None:
        m = min(len(strike), n_main)
        h = np.zeros(n_main)
        h[:m] = strike[:m]
        hp = np.abs(_run(h, min(n_main, int(0.3 * sr)), min(n_main, int(0.3 * sr)), W, r, sc, 0.0, 1.0, 9.0, 9.0, 0.0, 0.0, z, z, z, 0, 0.0, 1.0)).max() + 1e-9
        exc = exc + h * (strike_ratio * pk / hp)
        pk = pk * (1.0 + strike_ratio) * 0.8
    exc = exc / pk
    st = spec["stiff"]
    nt = int(0.012 * sr)
    if st > 0:
        kc = st / float(np.sum(G * G * np.sin(W)))
        y = _run(exc, n_main, n_main, W, r, sc, 0.0, 1.0, spec["gp"], spec["gn"], kc, 0.3 * kc, z, z, z, nt, 0.0, 1.0)
    else:
        y = _run(exc, n_main, n_main, W, r, sc, 0.0, 1.0, 9.0, 9.0, 0.0, 0.0, z, z, z, nt, 0.0, 1.0)
    if rel_s > 0 and n_bow < len(y):
        k = np.arange(len(y) - n_bow)
        y[n_bow:] *= np.exp(-k / (rel_s * sr)) * (1 - np.exp(-k / (0.004 * sr)) * 0.0)
    y = filt(y, "hp", spec.get("hp", 28.0), 0.7, sr)
    d = spec.get("drive", 1.3)
    y = np.tanh(d * y) / np.tanh(d)
    return filt(filt(filt(y, "lp", 9000.0, 0.6, sr), "lp", 9000.0, 0.6, sr), "lp", 11000.0, 0.7, sr)


def bow_spec(midi: float, p: dict, t60: float, nmax: int = 14, stiff: float = 0.0, gap: float = 0.5, tilt: float = 0.5, cents: float = 2.5,
             alpha: float = 0.9, B: float | None = None) -> dict:
    f0 = midi_hz(midi)
    return dict(f0s=[f0, f0, f0], cents=[-cents, 0.0, 1.3 * cents], weights=[1.0, 0.9, 0.8], nmax=nmax, B=p["bass_B"] * 1.5 if B is None else B, pos=0.13,
                t60=t60, tilt=tilt, alpha=alpha, stiff=stiff, gp=gap, gn=gap, drive=1.3, hp=40.0)


def level_env(sec, sr: int, lo: float, hi: float, smooth_s: float, floor: float) -> np.ndarray:
    """The founder's own level above the floor, as a gain curve per sample, eased over `smooth_s`."""
    lv = np.nan_to_num(np.asarray(sec.level, float))
    if len(lv) < 2:
        return np.ones(sec.n)
    t = np.arange(sec.n + int(SR_TAIL * sr)) / sr * 200.0
    g = np.clip((np.interp(t, np.arange(len(lv)), lv) - lo) / (hi - lo), floor, 1.0)
    return filt(g, "lp", 1.0 / (2 * np.pi * smooth_s), 0.7, sr)


def bar_chords(sec, p: dict) -> list:
    """The key's chord for each bar: the diatonic triad (degree indices into the scale) that holds most of the bar's notes."""
    bar = sec.n / sec.bars
    out, prev = [], None
    prog = (0, 6, 5, 4)
    for b in range(int(sec.bars)):
        a, z = b * bar, (b + 1) * bar
        w = np.zeros(12)
        for nt in sec.notes:
            w[nt.midi % 12] += max(0.0, min(nt.end, z) - max(nt.start, a)) * (0.4 + nt.vel)
        if w.sum() <= 0:
            out.append(prog[b % 4])
            prev = out[-1]
            continue
        best, bs = 0, -1.0
        for d in range(7):
            pcs = [A_MINOR[(d + k) % 7] for k in (0, 2, 4)]
            sc = w[pcs].sum() + 0.2 * w[pcs[0]]
            if d == prev:
                sc *= 1.2
            if sc > bs:
                best, bs = d, sc
        out.append(best)
        prev = best
    return out


def chord_midis(d: int, deg, lo: int = 45) -> list:
    """Close voicing of the chord on scale degree `d` from `lo` up, with the root and top doubled an octave above."""
    tones, m = [], lo - 1
    for k in deg:
        pc = A_MINOR[(d + k) % 7]
        m = m + 1
        while m % 12 != pc:
            m += 1
        tones.append(m)
    return [(tones[0], 1.0)] + [(t, 0.75 - 0.15 * i) for i, t in enumerate(tones[1:])] + [(tones[0] + 12, 0.45)]


def pad(sec, p: dict, roll: int, sr: int, out: np.ndarray, gain: float, level: np.ndarray, lo: int = 45, buzz: float = 0.0, noise: float = 0.35,
        lead: float = 0.35, tail_s: float = 0.9, t60: float = 1.3) -> None:
    """The chord, bowed on six strings a bar at a time, each bar's strings swelling in before it and letting go after."""
    bar = sec.n / sec.bars
    chords = bar_chords(sec, p)
    for b, d in enumerate(chords):
        a = int(b * bar - lead * sr)
        z = int((b + 1) * bar + tail_s * sr)
        a0 = max(a, 0)
        n = z - a0
        env = np.ones(n)
        na = int((lead + 0.35) * sr)
        env[: min(na, n)] = np.sin(np.linspace(0, np.pi / 2, min(na, n))) ** 2 if a >= 0 else 1.0
        nr = int(tail_s * sr * 1.1)
        env[-min(nr, n):] *= np.cos(np.linspace(0, np.pi / 2, min(nr, n))) ** 2
        for j, (m, g) in enumerate(chord_midis(d, p["deg"], lo)):
            rng = np.random.default_rng([roll, 31, sec.start & 0xFFFFFF, b, j])
            exc = bow_exc(n, midi_hz(m), rng, sr, noise, 2200.0) * env
            exc *= level[a0 : a0 + n]
            spec = bow_spec(m, p, t60, nmax=12, stiff=buzz, gap=0.25, tilt=0.8, cents=4.0)
            y = ring(spec, exc, n, rng, sr)
            m_ = min(len(out) - a0, n)
            out[a0 : a0 + m_] += gain * g * y[:m_]


def merge_notes(notes, sr: int, gap_s: float, min_s: float) -> list:
    out = []
    for nt in sorted(notes, key=lambda x: x.start):
        if out and nt.midi == out[-1].midi and nt.start - out[-1].end < gap_s * sr:
            out[-1] = replace(out[-1], end=max(out[-1].end, nt.end), vel=max(out[-1].vel, nt.vel))
        else:
            out.append(nt)
    keep = [nt for nt in out if nt.end - nt.start >= min_s * sr]
    return keep or out


def _place(out, y, n0, g):
    n0 = max(n0, 0)
    y = y[: len(out) - n0]
    out[n0 : n0 + len(y)] += y * g


def _hum(sec, form, p, roll, sr, out):
    level = level_env(sec, sr, 12.0, 34.0, 0.4, 0.1)
    notes = merge_notes(sec.notes, sr, 0.15, 0.09)
    mel = np.zeros(len(out))
    prev_end, prev_m = -10 * sr, None
    # one octave shift for the whole section, so the contour keeps its shape (a per-note fold turned rises into falls)
    lift = 12 * max(0, -int(np.floor((np.percentile([x.midi for x in notes], 10) - 46) / 12))) if notes else 0
    for i, nt in enumerate(notes):
        m = nt.midi + lift
        rng = np.random.default_rng([roll, 21, sec.start & 0xFFFFFF, nt.start & 0xFFFFFF])
        dur = nt.end - nt.start
        n_bow = dur + int(0.05 * sr)
        n_main = n_bow + int(0.8 * sr)
        vel = float(np.clip(nt.vel, 0, 1))
        amp = 0.35 + 0.65 * vel
        att = int(0.05 * sr)
        env = np.ones(n_main)
        env[:att] = np.sin(np.linspace(0, np.pi / 2, att)) ** 2
        env[n_bow:] = 0.0
        exc = bow_exc(n_main, midi_hz(m), rng, sr, 0.22, 900.0 + 3500.0 * nt.brt) * env
        spec = bow_spec(m, p, 0.7, nmax=16, stiff=0.28, gap=0.5, tilt=0.45, cents=3.0, alpha=0.85)
        strike = None
        if nt.start - prev_end > 0.2 * sr or prev_m is None or abs(m - prev_m) >= 5:
            strike = hammer(int(0.02 * sr), sr, 0.5 + 0.45 * vel, np.zeros(0), 0.0)
        y = ring(spec, exc, n_main, rng, sr, rel_s=0.22, n_bow=n_bow, strike=strike, strike_ratio=1.8)
        _place(mel, y, nt.start, amp * 1.0)
        prev_end, prev_m = nt.end, m
    out += mel * 1.0
    pad(sec, p, roll, sr, out, 0.3, level, lo=45, buzz=0.0)
    # a felted low string at the root when the chord changes, and the founder's few kicks as soft thumps
    chords = bar_chords(sec, p)
    bar = sec.n / sec.bars
    for b, d in enumerate(chords):
        if b > 0 and chords[b - 1] == d and b % 2:
            continue
        m = 36 + ((A_MINOR[d] - 36) % 12)
        rng = np.random.default_rng([roll, 41, sec.start & 0xFFFFFF, b])
        spec, cap = bass_spec(m, 0.7, 0.2, p, True, 2.5)
        y = string_voice(spec, np.zeros(0), 0.7, 0.2, m, rng, sr, 0.0, 1.0, 2.5)
        _place(out, fade_out(y, int(0.004 * sr)), int(b * bar), 0.4 * LEVEL["bass"] * 1.4)
    for k, h in enumerate(sec.hits):
        if h.role != "kick":
            continue
        bm = 36 + ((A_MINOR[chords[min(len(chords) - 1, int(h.sample / bar))]] - 36) % 12) + 12
        rng = np.random.default_rng([roll, 43, h.sample & 0xFFFFFF])
        spec, cap = kick_spec(bm, h.vel, h.bright, p, True)
        y = string_voice(spec, np.asarray(h.mouth, float), h.vel, h.bright, bm, rng, sr, 0.0, 1.0, cap)
        _place(out, fade_out(y, int(0.004 * sr)), h.sample, 0.7 * LEVEL["kick"] * vel_gain(h.vel))


def _whistle(sec, form, p, roll, sr, out):
    level = level_env(sec, sr, 6.0, 34.0, 0.5, 0.3)
    notes = merge_notes(sec.notes, sr, 0.15, 0.12)
    prev_end = -10 * sr
    for nt in notes:
        rng = np.random.default_rng([roll, 51, sec.start & 0xFFFFFF, nt.start & 0xFFFFFF])
        vel = float(np.clip(nt.vel, 0, 1))
        f = midi_hz(nt.midi + 12)
        c = 11.0
        spec = dict(f0s=[f, f, f * 2.0], cents=[-c, c, 0.0], weights=[1.0, 0.8, 0.3], nmax=11, B=p["hat_B"] * 0.4, pos=0.14, t60=2.0 * p["hat_len"],
                    tilt=0.35, alpha=0.9, glide=0.0, gtau=0.01, gp=0.06, gn=0.06, stiff=0.8, hard0=0.5, mouth=0.0, drive=1.2, hp=300.0)
        y = string_voice(spec, np.zeros(0), vel, nt.brt, nt.midi, rng, sr, 0.0, 1.0, 1.8)
        _place(out, fade_out(y, int(0.004 * sr)), nt.start, (0.5 + 0.8 * vel) * 1.3)
        if nt.start - prev_end > 0.4 * sr or nt.end - nt.start > 0.5 * sr:  # a bolt knocks low under the long notes and phrase starts
            bm = nt.midi - 24
            rng = np.random.default_rng([roll, 53, nt.start & 0xFFFFFF])
            spec, cap = kick_spec(bm, vel, 0.3, p, True)
            y = string_voice(spec, np.zeros(0), 0.5 + 0.3 * vel, 0.3, bm, rng, sr, 0.0, 1.0, cap)
            _place(out, fade_out(y, int(0.004 * sr)), nt.start, 0.3 * LEVEL["kick"])
        prev_end = nt.end
    pad(sec, p, roll, sr, out, 0.05, level, lo=57, buzz=0.0, noise=0.6)


def _noise(sec, form, p, roll, sr, out):
    level = level_env(sec, sr, 8.0, 34.0, 0.3, 0.2)
    chords = bar_chords(sec, p)
    bar = sec.n / sec.bars
    # the bed: bowed strings on bolts, swelling and thinning with the passage
    pad(sec, p, roll, sr, out, 0.2, level, lo=40, buzz=0.9, noise=0.9, lead=0.2, tail_s=0.6, t60=0.6)
    hits = sorted(sec.hits, key=lambda h: h.sample)
    for i, h in enumerate(hits):
        d = chords[min(len(chords) - 1, int(h.sample / bar))]
        bm = 36 + ((A_MINOR[d] - 36) % 12) + 12
        rng = np.random.default_rng([roll, 61, h.sample & 0xFFFFFF])
        mouth = np.asarray(h.mouth, float)
        if h.role == "kick":
            spec, cap = kick_spec(bm, h.vel, h.bright, p, False)
        elif h.role == "snare":
            spec, cap = snare_spec(bm, h.vel, h.bright, p, True)
            spec.update(t60=spec["t60"] * 1.8)
            cap *= 1.5
        else:
            spec, cap = hat_spec(bm, h.vel, h.bright, h.dur, p, False)
        y = string_voice(spec, mouth, h.vel, h.bright, bm, rng, sr, 0.0, 1.0, cap)
        fade = int(0.004 * sr)
        nxt = next((g.sample for g in hits[i + 1 :] if g.role == h.role), None)  # a kick or hat chokes the last of its kind; snares ring
        if nxt is not None and h.role != "snare" and nxt - h.sample + fade < len(y):
            y = y[: nxt - h.sample + fade].copy()
        _place(out, fade_out(y, fade), h.sample, LEVEL[h.role] * vel_gain(h.vel) * 0.9)


def render_section(sec, form, p: dict, roll: int) -> np.ndarray:
    sr = form.sr
    out = np.zeros(sec.n + int(SR_TAIL * sr))
    {"hum": _hum, "whistle": _whistle, "noise": _noise}[sec.kind](sec, form, p, roll, sr, out)
    # the end hands over: the section eases 14 dB down over its last second and the rest rings on from there
    k = min(sec.n, int(1.0 * sr))
    out[sec.n - k : sec.n] *= 10 ** (-14.0 / 20 * np.linspace(0, 1, k))
    out[sec.n :] *= 10 ** (-14.0 / 20)
    f = int(0.03 * sr)
    out[:f] *= np.sin(np.linspace(0, np.pi / 2, f)) ** 2  # clean start
    return out


def _fallback(*a, **k):
    return np.zeros(8)


PALETTE = sketch.Palette(
    "prepared",
    "Piano strings with bolts, rubber and coins wedged in, struck by your mouth hits. Roll 2 plays it in half-time.",
    {"kick": _fallback, "snare": _fallback, "hat": _fallback}, _fallback, params,
    {"kick": 1.0, "snare": 0.8, "hat": 0.5, "phrase": 0.5})
PALETTE.render_loop = render_loop
PALETTE.render_section = render_section
