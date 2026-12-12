"""Chaos: each hit kicks a feedback network of resonant filters into a burst that collapses.

No oscillator, no noise-and-envelope drum. Every sound is a small network of
three resonant state-variable filters, a saturator (tanh, or a wavefold for
the hats) and a short, wobbling delay, wired back on itself. Loop gain sits
below 1. A hit injects the mouth's own transient and briefly pushes the gain
far above 1: the network bursts into oscillation (attack), squeals while the
gain is high, then a damping envelope pulls the gain back down and it
collapses. What comes back differs every hit because the state carries over
from the one before, but it is deterministic for the roll.

The pattern is played half-time. Kicks stay on beat 1 and the founder's
syncopations (7 and 9); the backbeat moves from beats 2 and 4 to beat 3 of
every bar and the founder's hats stay. The space that opens up is filled by
the snare network's collapse, carved off on a 16th before the next hit. The
kick network has no bass voice behind it: between hits it is held just above
the edge of oscillation and tuned to the hum's current note, so the low end
is the chaos settling on the hum. Bars 5-8 push all of it: more injection,
less damping, more drive, longer tails, and extra ghost bursts from the
founder's off-beat snares. The last bar nearly runs away.

Stability: filters are linear and the feedback path is tanh/sin-bounded, so
the network cannot grow without bound; a DC blocker sits in the loop, and the
output has a hard clip and a NaN guard. Run at 2x and decimated, so the
saturators' aliasing is mostly kept out; the hat wavefold still folds, on
purpose.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402

OVER = 2
A_MINOR = (0, 2, 3, 5, 7, 8, 10)  # pitch classes relative to A
ESC = (0.0, 0.0, 0.0, 0.0, 0.2, 0.45, 0.72, 1.0)
LEVELS = {"kick": 1.0, "snare": 1.4, "ghost": 1.2, "hat": 2.0}


def vel_gain(v: float) -> float:
    return 10 ** ((v - 1) * 20 / 20)


def hz_of(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def scale_up(midi: int, steps: int) -> int:
    """Move `steps` tones up the A minor scale from the (in-key) note `midi`."""
    m = midi
    for _ in range(steps):
        m += 1
        while (m - 69) % 12 not in A_MINOR:
            m += 1
    return m


# ------------------------------------------------------------------ the network


@njit
def chaos(inj, G, F1, F2, F3, DR, A, q1, q2, q3, a1, a2, a3, cross, d0, mod, fold, sr, out):
    n = len(inj)
    buf = np.zeros(4096)
    wp = 0
    s1a = s2a = s1b = s2b = s1c = s2c = 0.0
    y3p = 0.0
    fb = 0.0
    dcx = 0.0
    dcy = 0.0
    ym = 0.0
    k1, k2, k3 = 1.0 / q1, 1.0 / q2, 1.0 / q3
    lim = 0.45 * sr
    for i in range(n):
        u = inj[i] + G[i] * fb
        # stage 1
        g = math.tan(math.pi * min(F1[i], lim) / sr)
        hp = (u - (k1 + g) * s1a - s2a) / (1 + k1 * g + g * g)
        bp = g * hp + s1a
        s1a = g * hp + bp
        lp = g * bp + s2a
        s2a = g * bp + lp
        y1 = k1 * bp
        # stage 2, fed through its own saturator, plus a little of stage 3's last output
        v = math.tanh(DR[i] * y1) + cross * y3p
        g = math.tan(math.pi * min(F2[i], lim) / sr)
        hp = (v - (k2 + g) * s1b - s2b) / (1 + k2 * g + g * g)
        bp = g * hp + s1b
        s1b = g * hp + bp
        lp = g * bp + s2b
        s2b = g * bp + lp
        y2 = k2 * bp
        # stage 3
        g = math.tan(math.pi * min(F3[i], lim) / sr)
        w = y2 + 0.35 * u
        hp = (w - (k3 + g) * s1c - s2c) / (1 + k3 * g + g * g)
        bp = g * hp + s1c
        s1c = g * hp + bp
        lp = g * bp + s2c
        s2c = g * bp + lp
        y3 = k3 * bp
        y3p = y3
        m = a1 * y1 + a2 * y2 + a3 * y3
        # a short delay whose length wobbles with the loop's own level
        buf[wp] = m
        dt = d0 * (1.0 + mod * ym)
        if dt < 2.0:
            dt = 2.0
        if dt > 4000.0:
            dt = 4000.0
        rp = wp - dt
        if rp < 0:
            rp += 4096.0
        i0 = int(rp)
        fr = rp - i0
        i1 = i0 + 1
        if i1 >= 4096:
            i1 = 0
        dl = buf[i0] * (1 - fr) + buf[i1] * fr
        wp += 1
        if wp >= 4096:
            wp = 0
        if fold:
            x = math.sin(1.4 * DR[i] * dl)
        else:
            x = math.tanh(DR[i] * dl)
        yb = x - dcx + 0.995 * dcy  # DC blocker in the loop
        dcx = x
        dcy = yb
        fb = yb
        ym = 0.9 * ym + 0.1 * math.tanh(m)
        o = m
        if o != o or abs(o) > 50.0:  # NaN or runaway: reset the state, silence this sample
            s1a = s2a = s1b = s2b = s1c = s2c = 0.0
            fb = 0.0
            dcx = 0.0
            dcy = 0.0
            ym = 0.0
            y3p = 0.0
            o = 0.0
            for j in range(4096):
                buf[j] = 0.0
        out[i] = A[i] * max(-1.5, min(1.5, o))


# ------------------------------------------------------------------ events and control curves


class Ev:
    """One burst: when, how hard, which tuning, and where it is carved off."""

    def __init__(self, t0, tc, vel, brt, hz, esc, mouth, kind):
        self.t0, self.tc, self.vel, self.brt, self.hz, self.esc, self.mouth, self.kind = t0, tc, vel, brt, hz, esc, mouth, kind


def build_system(n, evs, spec, fnote, rng, sr):
    """Control curves for one network from its events: gain, pitch, amplitude, injection."""
    fade = int(0.0015 * sr)
    G = np.full(n, spec["g_idle"])
    F1 = np.full(n, 200.0)
    A = np.zeros(n)
    DR = np.full(n, spec["drive"])
    inj = 1e-6 * rng.standard_normal(n)
    noise = rng.standard_normal(n)
    wob = signal.lfilter([0.02], [1, -0.98], rng.standard_normal(n))  # slow random walk, ~10 ms memory at 2x
    wob = wob / (np.abs(wob).max() + 1e-9)
    fw = signal.lfilter([0.004], [1, -0.996], rng.standard_normal(n))
    fw = fw / (np.abs(fw).max() + 1e-9)
    aw = signal.lfilter([0.0004], [1, -0.9996], rng.standard_normal(n))  # slower: ~40 ms memory at 2x
    aw = aw / (np.abs(aw).max() + 1e-9)
    evs = sorted(evs, key=lambda e: e.t0)
    for k, e in enumerate(evs):
        end = min(n, e.tc + fade)
        if k + 1 < len(evs):
            end = min(end, evs[k + 1].t0)
        a, b = e.t0, end
        if b <= a:
            continue
        t = np.arange(b - a) / sr
        es = e.esc
        base = fnote[a:b] if fnote is not None else e.hz
        F1[a:b] = base * (1 + spec["fwob"] * fw[a:b]) * (1 + spec["drop"] * (0.2 + 1.6 * e.brt) * np.exp(-t / spec["tau_drop"]))
        g_end = spec["g_end"] + (spec["g_end_max"] - spec["g_end"]) * es
        tau_g = spec["tau_g"] * (1 + 1.5 * es)
        G[a:b] = (g_end + (spec["g_pk"] * (0.8 + 0.4 * e.vel) - g_end) * np.exp(-t / tau_g)) * (1 + spec["wob"] * (1 + es) * wob[a:b])
        DR[a:b] = spec["drive"] * (1 + 0.6 * es) * (0.8 + 0.5 * e.brt)
        amp = spec["a_sus"] + (1 - spec["a_sus"]) * np.exp(-t / spec["tau_a"])
        A[a:b] = amp * vel_gain(e.vel) * (0.9 + 0.2 * es) * (1 + spec["awob"] * aw[a:b] * (1 - np.exp(-t / 0.05)))
        # carve: a short fade at the cut, silence and idle gain after it
        cut = e.tc - a
        if 0 < cut < b - a:
            f0 = max(0, cut - fade)
            A[a + f0 : a + cut] *= np.cos(np.linspace(0, np.pi / 2, cut - f0)) ** 2
            A[a + cut : b] = 0.0
            G[a + cut : b] = spec["g_idle"]
        # injection: the mouth's transient, plus noise that bursts and dies
        m = e.mouth[: int(0.03 * sr)] if e.mouth is not None else np.zeros(0)
        m = m[: n - a]
        inj[a : a + len(m)] += spec["inj_mouth"] * (1 + 0.7 * es) * e.vel * m
        pulse = int(spec["pulse"] * sr)
        if pulse > 2:
            inj[a : a + pulse] += spec["inj_pulse"] * e.vel * (1 + 0.7 * es) * np.sin(np.pi * np.arange(pulse) / pulse)[: n - a]
        tn = spec["noise_tau"]
        if tn > 0:
            nl = min(b - a, int(6 * tn * sr))
            inj[a : a + nl] += spec["noise"] * (0.4 + e.brt) * (1 + es) * e.vel * np.exp(-t[:nl] / tn) * noise[a : a + nl]
    # smooth the amplitude steps (onsets, re-triggers, truncation by the next event) over ~0.5 ms so none clicks
    w = max(3, int(0.0005 * sr))
    A = np.convolve(A, np.ones(w) / w, mode="same")
    # keep pitch continuous through idle stretches
    active = np.flatnonzero(A > 0)
    if len(active):
        F1 = np.where(A > 0, F1, np.interp(np.arange(n), active, F1[active]))
    return G, F1, A, DR, inj


def run_system(n, evs, spec, fnote, rng, sr):
    G, F1, A, DR, inj = build_system(n, evs, spec, fnote, rng, sr)
    out = np.zeros(n)
    chaos(inj, G, F1, F1 * spec["r2"], F1 * spec["r3"], DR, A, spec["q"][0], spec["q"][1], spec["q"][2],
          spec["mix"][0], spec["mix"][1], spec["mix"][2], spec["cross"], spec["delay"], spec["mod"], spec["fold"], float(sr), out)
    return out


# ------------------------------------------------------------------ params


def params(rng) -> dict:
    p = {
        "kick": dict(g_idle=0.3, g_pk=3.5, g_end=1.6, g_end_max=2.5, tau_g=0.05, drop=2.2, tau_drop=0.045, drive=3.0,
                     a_sus=0.15, tau_a=0.2, inj_mouth=1.5, pulse=0.004, inj_pulse=1.2, noise=2.0, noise_tau=1.0,
                     r2=2.76, r3=5.4, q=(10.0, 2.5, 2.0), mix=(0.8, 1.0, 0.9), cross=0.35, delay=37.0, mod=0.5, fold=True,
                     wob=0.4, fwob=0.09, awob=0.7),
        "snare": dict(g_idle=0.3, g_pk=4.5, g_end=1.2, g_end_max=2.0, tau_g=0.20, drop=0.15, tau_drop=0.03, drive=2.5,
                      a_sus=0.15, tau_a=0.15, inj_mouth=2.0, pulse=0.0, inj_pulse=0.0, noise=1.0, noise_tau=0.05,
                      r2=1.51, r3=2.37, q=(5.0, 3.0, 2.0), mix=(0.8, 0.8, 0.6), cross=0.4, delay=57.0, mod=0.9, fold=True,
                      wob=0.3, fwob=0.08, awob=0.6),
        "hat": dict(g_idle=0.3, g_pk=5.0, g_end=0.9, g_end_max=1.4, tau_g=0.012, drop=0.0, tau_drop=0.01, drive=3.0,
                    a_sus=0.5, tau_a=0.012, inj_mouth=3.0, pulse=0.0, inj_pulse=0.0, noise=0.4, noise_tau=0.004,
                    r2=1.505, r3=2.13, q=(8.0, 5.0, 4.0), mix=(0.9, 0.7, 0.6), cross=0.3, delay=9.0, mod=0.2, fold=True,
                    wob=0.2, fwob=0.03, awob=0.0),
        "steps": 2, "ghost_from": 4, "tail": 6, "oct": 0, "kick_top": 45, "seed": 0,
    }
    p["ghost"] = dict(p["snare"])
    p["ghost"].update(g_pk=3.5, tau_g=0.08, r2=1.34, r3=2.0, delay=33.0, mod=0.5, q=(11.0, 7.0, 5.0))
    if rng is not None:  # roll 2: same idea, different circuit
        p["seed"] = int(rng.integers(1, 1 << 30))
        p["steps"] = int(rng.integers(1, 4))
        p["tail"] = int(rng.integers(5, 8))
        p["ghost_from"] = int(rng.integers(3, 5))
        p["kick"].update(delay=float(rng.uniform(8, 30)), cross=float(rng.uniform(0.15, 0.45)), r2=float(rng.uniform(2.2, 3.3)),
                         r3=float(rng.uniform(4.6, 6.2)), drop=float(rng.uniform(1.6, 3.0)), drive=float(rng.uniform(2.2, 3.6)))
        p["snare"].update(delay=float(rng.uniform(30, 110)), mod=float(rng.uniform(0.2, 0.6)), r2=float(rng.uniform(1.3, 1.9)),
                          r3=float(rng.uniform(2.1, 3.1)), drive=float(rng.uniform(2.6, 4.2)), tau_g=float(rng.uniform(0.15, 0.3)))
        p["ghost"].update(delay=float(rng.uniform(15, 60)), mod=float(rng.uniform(0.3, 0.7)))
        p["hat"].update(delay=float(rng.uniform(5, 16)), r2=float(rng.uniform(1.35, 1.8)), r3=float(rng.uniform(1.9, 2.8)),
                        drive=float(rng.uniform(2.4, 3.8)))
    return p


# ------------------------------------------------------------------ the loop


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    sr_s = loop.sr * OVER
    n = loop.n * OVER + int(0.25 * loop.sr) * OVER  # a little extra, folded back by `wrap`
    six = loop.sixteenth * loop.sr
    seed = [roll, p["seed"]]

    def grid(slot):  # swung 16th position, take-rate samples
        return (slot + loop.swing * (slot % 2)) * six

    def slot_of(sample):
        c = int(sample / six)
        cands = range(max(0, c - 2), c + 3)
        return min(cands, key=lambda s: abs(grid(s) - sample))

    def mouth_of(h):
        m = np.asarray(h.mouth, float)
        if len(m) > 8:
            m = signal.resample_poly(m, OVER, 1)
        return sketch.norm(m) if len(m) else None

    def esc(slot):
        return ESC[min(slot // 16, 7)]

    bar_of = lambda h: h.slot // 16
    kicks = sorted((h for h in loop.hits if h.role == "kick"), key=lambda h: h.sample)
    snares = [h for h in loop.hits if h.role == "snare"]
    hats = [h for h in loop.hits if h.role == "hat"]

    # --- the hum, as notes: merge repeats, snap to the 16th grid
    notes = []
    for b in sorted(loop.bass, key=lambda b: b.start):
        if notes and notes[-1]["midi"] == b.midi and b.start - notes[-1]["end"] < 0.06 * loop.sr:
            notes[-1]["end"] = b.end
            continue
        notes.append(dict(start=b.start, end=b.end, midi=b.midi, vel=b.vel, brt=b.brt))
    for nt in notes:
        nt["s0"] = slot_of(nt["start"])
        nt["s1"] = max(slot_of(nt["end"]), nt["s0"] + 2)
    def low(m):  # the kick network sits on the hum's note, folded down to at most A2
        m = m + 12 * p["oct"]
        while m > p["kick_top"]:
            m -= 12
        return m

    fnote_raw = np.zeros(n)
    cur = hz_of(low(notes[-1]["midi"])) if notes else 55.0
    pos = 0
    for nt in notes:
        a = int(grid(nt["s0"]) * OVER)
        fnote_raw[pos:a] = cur
        cur = hz_of(low(nt["midi"]))
        pos = a
    fnote_raw[pos:] = cur
    c1 = math.exp(-1 / (0.012 * sr_s))
    fnote = signal.lfilter([1 - c1], [1, -c1], fnote_raw, zi=[fnote_raw[0] * c1])[0]

    def note_at(slot):
        for nt in notes:
            if nt["s0"] <= slot < nt["s1"]:
                return nt
        return None

    def midi_at(slot):
        last = notes[-1]["midi"] if notes else 45
        for nt in notes:
            if nt["s0"] <= slot:
                last = nt["midi"]
        return last

    def T(sample):
        return int(round(sample * OVER))

    # --- kick network: founder's kicks except beat 3, plus a nudge where the hum changes note and no kick falls
    kev = []
    kslots = set()
    for h in kicks:
        if h.slot % 16 == 8:
            continue
        nt = note_at(h.slot)
        end_slot = nt["s1"] if nt else h.slot + 3
        kev.append(Ev(T(h.sample), T(grid(end_slot)), h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "kick"))
        kslots.add(h.slot)
    for nt in notes:
        if all(abs(nt["s0"] - s) > 1 for s in kslots):
            kev.append(Ev(T(grid(nt["s0"])), T(grid(nt["s1"])), 0.45 * (0.5 + nt["vel"]), nt["brt"], 0.0, esc(nt["s0"]), None, "kick"))

    # --- snare network: one backbeat per bar on beat 3, carved on the grid; ghosts on their own network
    sev, gev = [], []
    for bar in range(8):
        bb = [h for h in snares if bar_of(h) == bar and h.slot % 16 in (4, 12)]
        if not bb:
            continue
        top = max(bb, key=lambda h: h.vel)
        slot = bar * 16 + 8
        dev = 0.5 * (top.sample - grid(top.slot))
        tail = p["tail"] + int(round(2 * ESC[bar])) - (1 if bar in (1, 3) else 0) + (1 if bar == 7 else 0)
        vel = min(1.0, 0.55 * top.vel + 0.45 * float(np.mean([h.vel for h in bb])) + 0.1)
        sev.append(Ev(T(grid(slot) + dev), T(grid(slot + tail)), vel, top.bright, 0.0, ESC[bar], mouth_of(top), "snare"))
    for h in snares:
        r = h.slot % 16
        if r in (4, 12, 8) or h.slot in kslots:
            continue
        if r in (7, 9, 10) and bar_of(h) < p["ghost_from"]:
            continue
        gev.append(Ev(T(h.sample), T(grid(h.slot + (2 if esc(h.slot) > 0.4 else 1))), 0.8 * h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "ghost"))
    # pitch: scale tones above the hum's current note, higher when brighter
    for e in sev + gev:
        slot = slot_of(e.t0 / OVER)
        base = midi_at(slot) + 24
        steps = 2 + int(round(e.brt * p["steps"] * (1.5 if e.kind == "ghost" else 1.0))) + (2 if e.kind == "ghost" else 0)
        e.hz = hz_of(scale_up(base, steps))
    hev = []
    for h in hats:
        base = midi_at(h.slot) + 60
        hz = hz_of(scale_up(base, int(round(h.bright * 8))))
        short = 0.011 + 0.018 * h.vel + 0.012 * esc(h.slot)
        hev.append(Ev(T(h.sample), T(h.sample) + int(short * sr_s), h.vel, h.bright, hz, esc(h.slot), mouth_of(h), "hat"))
    # in bars 5-8 some off-beat hats are doubled half a 16th later (a 32nd, on the grid)
    for h in hats:
        if esc(h.slot) >= 0.45 and h.slot % 16 in (6, 10):
            t1 = h.sample + 0.5 * six
            hev.append(Ev(T(t1), T(t1) + int(0.012 * sr_s), 0.6 * h.vel, min(1.0, h.bright + 0.2), hz_of(scale_up(midi_at(h.slot) + 60, 6)), esc(h.slot), None, "hat"))

    def rng_for(k):
        return np.random.default_rng(seed + [k])

    ko = run_system(n, kev, p["kick"], fnote, rng_for(0), sr_s)
    so = run_system(n, sev, p["snare"], None, rng_for(1), sr_s)
    go = run_system(n, gev, p["ghost"], None, rng_for(2), sr_s)
    ho = run_system(n, hev, p["hat"], None, rng_for(3), sr_s)

    def lvl(x, g):  # each voice to a fixed loudness (95th percentile of its active level), then its gain
        a = np.abs(x)
        ref = np.percentile(a[a > 1e-4], 95) if (a > 1e-4).any() else 1.0
        return x / ref * g

    if "_stems" in p:  # debugging hook: the four networks apart
        p["_stems"].update(kick=ko, snare=so, ghost=go, hat=ho)
    mix = lvl(ko, 0.5 * LEVELS["kick"]) + lvl(so, 0.5 * LEVELS["snare"]) + lvl(go, 0.5 * LEVELS["ghost"]) + lvl(ho, 0.5 * LEVELS["hat"])
    # the escalation, audible in level as well as density: a slow gain that rises with the bars (a ramp on the sum, not an effect)
    bar_x = np.arange(9) * 16 * six * OVER
    ramp = 1.0 + 0.3 * np.interp(np.arange(len(mix)), bar_x, np.array(ESC + (ESC[-1],)))
    y = signal.resample_poly(mix * ramp, 1, OVER)
    # remove DC only: a one-pole high-pass at 20 Hz
    y = signal.lfilter([1, -1], [1, -(1 - 2 * math.pi * 20 / loop.sr)], y)
    # safety only: a soft knee above 0.8 instead of a hard clip, so peaks round off rather than flatten
    a_ = np.abs(y)
    y = np.where(a_ > 0.8, np.sign(y) * (0.8 + 0.4 * np.tanh((a_ - 0.8) / 0.4)), y)
    return y


def phrase(c, p, rng, sr):
    return np.zeros(len(c.f))


def _fallback(h, p, rng, sr):
    return np.zeros(int(0.05 * sr))


PALETTE = sketch.Palette(
    name="chaos",
    blurb="Half-time drums that burst out of feedback, squeal and collapse, with the low end settling on your hummed notes and heat building toward bar 8.",
    hits={"kick": _fallback, "snare": _fallback, "hat": _fallback},
    phrase=phrase,
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
