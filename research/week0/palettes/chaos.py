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

Real chaos, not held notes: each stage's cutoff is pushed by another stage's
output (self-FM, wired one way round or the other), the two delay taps have
incommensurate lengths, the fold is cross-coupled to the filter outputs, the
coupling and the filter ratios random-walk inside each burst, and sample-rate
jitter on the cutoff keeps a squeal off any clean line. Snare and ghost run at
loop gain well above 1 with a hot fold, where the network has no stable
cycle; the kick's low band still settles onto the hum's note.

Rerolls are siblings, not copies. params(rng) picks "asplayed" (both
backbeats, short bursts, kick on every founder kick, reversed ring, tanh
kick) or "poly" (the snare network fires every 6 sixteenths, three against
four, long folds, wide ratios), then jitters inside it. Roll 1 is half-time.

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
LEVELS = {"kick": 3.2, "snare": 1.0, "ghost": 0.9, "hat": 2.2}


def vel_gain(v: float, k: float = 1.0) -> float:
    return 10 ** ((v - 1) * k)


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
def chaos(inj, G, F1, F2, F3, DR, A, FM, CR, q1, q2, q3, a1, a2, a3, d0, d1r, mod, fold, xf, dcr, ring, sr, out):
    n = len(inj)
    buf = np.zeros(4096)
    wp = 0
    s1a = s2a = s1b = s2b = s1c = s2c = 0.0
    y3p = 0.0
    fb = 0.0
    dcx = 0.0
    dcy = 0.0
    ym = 0.0
    y1p = 0.0
    y2p = 0.0
    k1, k2, k3 = 1.0 / q1, 1.0 / q2, 1.0 / q3
    lim = 0.45 * sr
    for i in range(n):
        u = inj[i] + G[i] * fb
        # stage 1
        # self-FM: each stage's centre frequency is pushed by the output of the stage before it in the ring
        fm = FM[i]
        if ring == 0:
            mA, mB, mC = y3p, y1p, y2p
        else:  # the ring wired the other way round: stage 1 is pushed by stage 2, stage 2 by 3, stage 3 by 1
            mA, mB, mC = y2p, y3p, y1p
        g = math.tan(math.pi * min(F1[i] * max(1.0 + fm * math.tanh(4.0 * mA), 0.35), lim) / sr)
        hp = (u - (k1 + g) * s1a - s2a) / (1 + k1 * g + g * g)
        bp = g * hp + s1a
        s1a = g * hp + bp
        lp = g * bp + s2a
        s2a = g * bp + lp
        y1 = k1 * bp
        # stage 2, fed through its own saturator, plus a little of stage 3's last output
        v = math.tanh(DR[i] * y1) + CR[i] * y3p
        g = math.tan(math.pi * min(F2[i] * max(1.0 + fm * math.tanh(4.0 * mB), 0.35), lim) / sr)
        hp = (v - (k2 + g) * s1b - s2b) / (1 + k2 * g + g * g)
        bp = g * hp + s1b
        s1b = g * hp + bp
        lp = g * bp + s2b
        s2b = g * bp + lp
        y2 = k2 * bp
        # stage 3
        g = math.tan(math.pi * min(F3[i] * max(1.0 + fm * math.tanh(4.0 * mC), 0.35), lim) / sr)
        w = y2 + 0.35 * u
        hp = (w - (k3 + g) * s1c - s2c) / (1 + k3 * g + g * g)
        bp = g * hp + s1c
        s1c = g * hp + bp
        lp = g * bp + s2c
        s2c = g * bp + lp
        y3 = k3 * bp
        y3p = y3
        y1p = y1
        y2p = y2
        m = a1 * y1 + a2 * y2 + a3 * y3
        # a short delay whose length wobbles with the loop's own level
        buf[wp] = m
        dt = d0 * (1.0 + mod * ym)
        if dt < 2.0:
            dt = 2.0
        if dt > 2400.0:
            dt = 2400.0
        rp = wp - dt
        if rp < 0:
            rp += 4096.0
        i0 = int(rp)
        fr = rp - i0
        i1 = i0 + 1
        if i1 >= 4096:
            i1 = 0
        dl = buf[i0] * (1 - fr) + buf[i1] * fr
        # a second tap at an incommensurate length, wobbling the other way
        dt2 = d0 * d1r * (1.0 - 0.7 * mod * ym)
        if dt2 < 2.0:
            dt2 = 2.0
        if dt2 > 2400.0:
            dt2 = 2400.0
        rp = wp - dt2
        if rp < 0:
            rp += 4096.0
        i0 = int(rp)
        fr = rp - i0
        i1 = i0 + 1
        if i1 >= 4096:
            i1 = 0
        dl = 0.6 * dl + 0.5 * (buf[i0] * (1 - fr) + buf[i1] * fr)
        wp += 1
        if wp >= 4096:
            wp = 0
        if fold:
            x = math.sin(1.4 * DR[i] * (dl + xf * G[i] * (y1p - y2p)))  # cross-coupled fold
        else:
            x = math.tanh(DR[i] * dl)
        yb = x - dcx + dcr * dcy  # DC blocker in the loop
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
            y1p = 0.0
            y2p = 0.0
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
    FM = np.zeros(n)
    W2, W3 = np.ones(n), np.ones(n)  # the other two filters' frequencies drift against the first, so the ratios do not hold
    w2 = signal.lfilter([0.003], [1, -0.997], rng.standard_normal(n))
    w3 = signal.lfilter([0.003], [1, -0.997], rng.standard_normal(n))
    w2, w3 = w2 / (np.abs(w2).max() + 1e-9), w3 / (np.abs(w3).max() + 1e-9)
    CR = np.full(n, spec["cross"])
    cw = signal.lfilter([0.003], [1, -0.997], rng.standard_normal(n))  # coupling random walk, ~150 ms memory at 2x
    cw = cw / (np.abs(cw).max() + 1e-9)
    inj = 1e-6 * rng.standard_normal(n)
    noise = rng.standard_normal(n)
    jit = rng.standard_normal(n)  # sample-rate jitter on the cutoff: phase noise that keeps a squeal from settling to a clean line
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
        # self-FM depth and the coupling's random walk are strongest in the burst; both ease off as it collapses
        FM[a:b] = spec["fm"] * (1 + 0.5 * es) * (spec["fm_end"] + (1 - spec["fm_end"]) * np.exp(-t / (spec["fm_tau"] * (1 + es))))
        rw = spec["rwalk"] * (1 + es) * (spec["fm_end"] + (1 - spec["fm_end"]) * np.exp(-t / (spec["fm_tau"] * (1 + es))))
        W2[a:b] = 1 + rw * w2[a:b]
        W3[a:b] = 1 + rw * w3[a:b]
        F1[a:b] *= 1 + spec["fjit"] * (1 + 0.5 * es) * (0.3 + 0.7 * np.exp(-t / spec["fm_tau"])) * jit[a:b]
        CR[a:b] = spec["cross"] * (1 + spec["cwalk"] * (1 + es) * cw[a:b])
        DR[a:b] = spec["drive"] * (1 + 0.6 * es) * (0.8 + 0.5 * e.brt)
        amp = spec["a_sus"] + (1 - spec["a_sus"]) * np.exp(-t / spec["tau_a"])
        A[a:b] = amp * vel_gain(e.vel, spec["vexp"]) * (0.9 + 0.2 * es) * (1 + spec["awob"] * aw[a:b] * (1 - np.exp(-t / 0.05)))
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
        sus = spec["noise_sus"]
        if sus > 0:  # a little noise all through the burst keeps it off any limit cycle
            inj[a:b] += sus * e.vel * (1 + es) * noise[a:b] * np.exp(-t / 0.25)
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
    return G, F1, A, DR, FM, CR, W2, W3, inj


def run_system(n, evs, spec, fnote, rng, sr):
    G, F1, A, DR, FM, CR, W2, W3, inj = build_system(n, evs, spec, fnote, rng, sr)
    out = np.zeros(n)
    chaos(inj, G, F1, F1 * spec["r2"] * W2, F1 * spec["r3"] * W3, DR, A, FM, CR, spec["q"][0], spec["q"][1], spec["q"][2],
          spec["mix"][0], spec["mix"][1], spec["mix"][2], spec["delay"], spec["d1r"], spec["mod"], spec["fold"], spec["xf"], spec["dcr"], spec["ring"], float(sr), out)
    return out


# ------------------------------------------------------------------ params


def params(rng) -> dict:
    p = {
        "kick": dict(g_idle=0.3, g_pk=3.5, g_end=1.6, g_end_max=2.5, tau_g=0.05, drop=2.2, tau_drop=0.045, drive=3.0,
                     a_sus=0.05, tau_a=0.12, inj_mouth=1.5, pulse=0.004, inj_pulse=1.2, noise=2.0, noise_tau=1.0,
                     r2=7.6, r3=14.4, q=(10.0, 2.5, 2.0), mix=(1.5, 0.8, 0.6), cross=0.35, delay=37.0, mod=0.5, fold=True,
                     wob=0.4, fwob=0.15, awob=0.7),
        "snare": dict(g_idle=0.3, g_pk=4.5, g_end=2.0, g_end_max=2.8, tau_g=0.20, drop=0.15, tau_drop=0.03, drive=5.0,
                      a_sus=0.06, tau_a=0.18, inj_mouth=2.0, pulse=0.0, inj_pulse=0.0, noise=1.0, noise_tau=0.05,
                      r2=10.2, r3=16.2, q=(3.0, 2.5, 2.0), mix=(0.8, 0.8, 0.6), cross=0.4, delay=57.0, mod=0.9, fold=True,
                      wob=0.3, fwob=0.4, awob=0.6),
        "hat": dict(g_idle=0.3, g_pk=5.0, g_end=0.9, g_end_max=1.4, tau_g=0.012, drop=0.0, tau_drop=0.01, drive=3.0,
                    a_sus=0.5, tau_a=0.012, inj_mouth=3.0, pulse=0.0, inj_pulse=0.0, noise=0.4, noise_tau=0.004,
                    r2=1.505, r3=2.13, q=(8.0, 5.0, 4.0), mix=(0.9, 0.7, 0.6), cross=0.3, delay=9.0, mod=0.2, fold=True,
                    wob=0.2, fwob=0.03, awob=0.0),
        "mode": "half", "steps": 2, "ghost_from": 4, "tail": 6, "oct": 0, "kick_top": 45, "seed": 0,
    }
    for k, kw in dict(kick=dict(fm=2.0, fm_tau=0.25, fm_end=0.5, cwalk=1.5, rwalk=0.5, noise_sus=0.3, d1r=1.618, xf=0.6, dcr=0.995, ring=0, fjit=0.04, vexp=2.0),
                      snare=dict(fm=2.2, fm_tau=0.6, fm_end=1.0, cwalk=2.0, rwalk=0.7, noise_sus=0.3, d1r=1.47, xf=2.0, dcr=0.99, ring=0, fjit=0.3, vexp=1.6),
                      hat=dict(fm=0.3, fm_tau=0.02, fm_end=0.2, cwalk=0.5, rwalk=0.1, noise_sus=0.0, d1r=1.7, xf=0.5, dcr=0.96, ring=0, fjit=0.0, vexp=2.0)).items():
        p[k].update(kw)
    p["ghost"] = dict(p["snare"])
    p["ghost"].update(g_pk=3.5, tau_g=0.08, r2=9.3, r3=13.5, delay=33.0, mod=0.5, q=(11.0, 7.0, 5.0))
    if rng is not None:  # any reroll: a different relationship to the performance and a different circuit
        p["seed"] = int(rng.integers(1, 1 << 30))
        p["ghost_from"] = int(rng.integers(3, 5))
        U = lambda lo, hi: float(rng.uniform(lo, hi))  # noqa: E731
        if int(rng.integers(0, 2)) == 0:
            # variant B, "as played": both backbeat snares in every bar, the kick on every kick the founder played (beat 3 too).
            # Reverse-wired ring, tanh instead of folds, short busy delays, ratios nearer a bell.
            p["mode"] = "asplayed"
            p["levels"] = dict(kick=2.5, snare=2.2, ghost=1.0, hat=2.8)
            p["tail"] = int(rng.integers(2, 4))
            p["steps"] = int(rng.integers(0, 2))
            p["kick"].update(ring=1, fold=False, rwalk=0.6, noise_sus=0.4, delay=U(10, 24), d1r=U(1.3, 1.9), r2=U(1.9, 2.4), r3=U(3.4, 4.3), drive=U(3.2, 4.2), fm=U(1.0, 1.6),
                             cross=U(0.1, 0.25), xf=U(0.3, 0.9), tau_g=U(0.03, 0.05), g_pk=U(3.0, 4.0), q=(U(7, 12), 3.0, 2.5))
            p["snare"].update(ring=1, fold=True, rwalk=0.7, noise_sus=0.45, delay=U(12, 34), d1r=U(1.3, 2.1), r2=U(2.3, 3.1), r3=U(4.2, 6.0), drive=U(4.5, 6.0), fm=U(1.2, 2.0), xf=U(1.6, 2.6),
                              tau_g=U(0.06, 0.1), g_pk=U(4.5, 6.0), g_end=U(1.8, 2.6), g_end_max=3.0, q=(U(2.5, 4.0), 3.0, 2.5), fm_end=U(0.7, 1.0), dcr=0.985)
            p["ghost"].update(ring=1, fold=False, delay=U(8, 20))
            p["hat"].update(ring=1, fold=False, delay=U(4, 9), r2=U(1.9, 2.6), r3=U(2.8, 3.8), drive=U(2.6, 3.8))
        else:
            # variant C, "three against four": the snare network fires every 6 sixteenths across the bars, drifting against the
            # kicks and hats the founder played. Long-delay folds, slow ring, wide filter ratios.
            p["mode"] = "poly"
            p["levels"] = dict(kick=2.4, snare=1.5, ghost=1.0, hat=2.6)
            p["tail"] = int(rng.integers(4, 6))
            p["steps"] = int(rng.integers(2, 4))
            p["kick"].update(ring=0, fold=True, delay=U(40, 90), d1r=U(1.2, 1.5), r2=U(1.4, 1.9), r3=U(2.4, 3.3), drive=U(2.4, 3.2), fm=U(1.4, 2.2),
                             cross=U(0.3, 0.6), xf=U(0.6, 1.2), tau_g=U(0.06, 0.1), q=(U(5, 9), 3.0, 2.0))
            p["snare"].update(ring=0, fold=True, delay=U(70, 140), d1r=U(1.2, 1.9), r2=U(2.9, 3.8), r3=U(5.4, 7.6), drive=U(4.5, 6.5), fm=U(1.4, 2.4), xf=U(1.6, 2.6), g_end=U(1.9, 2.6), g_end_max=3.0,
                              tau_g=U(0.12, 0.2), g_pk=U(4.0, 5.5), q=(U(4, 7), 2.5, 2.0), fm_end=U(0.5, 0.9), noise_sus=U(0.2, 0.5))
            p["ghost"].update(ring=0, delay=U(40, 90), r2=U(2.3, 3.0))
            p["hat"].update(ring=0, delay=U(12, 26), r2=U(2.1, 2.9), r3=U(3.3, 4.6), drive=U(2.0, 3.0))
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
        if h.slot % 16 == 8 and p["mode"] == "half":
            continue
        nt = note_at(h.slot)
        end_slot = nt["s1"] if nt else h.slot + 3
        kev.append(Ev(T(h.sample), T(grid(end_slot)), h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "kick"))
        kslots.add(h.slot)
    for nt in notes:
        if all(abs(nt["s0"] - s) > 1 for s in kslots):
            kev.append(Ev(T(grid(nt["s0"])), T(grid(nt["s1"])), 0.45 * (0.5 + nt["vel"]), nt["brt"], 0.0, esc(nt["s0"]), None, "kick"))

    # --- snare network. half: one backbeat per bar on beat 3. asplayed: both backbeats, a short burst each.
    # poly: one burst every 6 sixteenths across the 8 bars. Ghosts are on their own network.
    sev, gev = [], []
    if p["mode"] == "asplayed":
        for h in snares:
            if h.slot % 16 not in (4, 12):
                continue
            tail = p["tail"] + int(round(2 * ESC[bar_of(h)]))
            sev.append(Ev(T(h.sample), T(grid(h.slot + tail)), h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "snare"))
    elif p["mode"] == "poly":
        sn_sorted = sorted(snares, key=lambda h: h.sample)
        for slot in range(2, 128, 6):
            near = min(sn_sorted, key=lambda h: abs(h.slot - slot))
            tail = p["tail"] + int(round(2 * esc(slot)))
            sev.append(Ev(T(grid(slot)), T(grid(slot + tail)), min(1.0, 0.45 + 0.55 * near.vel), near.bright, 0.0, esc(slot), mouth_of(near), "snare"))
    else:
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
        if r == 8 or h.slot in kslots:
            continue
        if r in (4, 12) and p["mode"] == "asplayed":
            continue
        if r in (4, 12):  # the founder's own backbeat hits: only a quick flicker, so the half-time stays half-time but their weight is heard
            gev.append(Ev(T(h.sample), T(grid(h.slot + 1)), 0.6 * h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "ghost"))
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
    lv = {**LEVELS, **p.get("levels", {})}
    mix = lvl(ko, 0.5 * lv["kick"]) + lvl(so, 0.5 * lv["snare"]) + lvl(go, 0.5 * lv["ghost"]) + lvl(ho, 0.5 * lv["hat"])
    # the escalation, audible in level as well as density: a slow gain that rises with the bars (a ramp on the sum, not an effect)
    bar_x = np.arange(9) * 16 * six * OVER
    ramp = 1.0 + 0.7 * np.interp(np.arange(len(mix)), bar_x, np.array(ESC + (ESC[-1],)))
    y = signal.resample_poly(mix * ramp, 1, OVER)
    # remove DC only: a one-pole high-pass at 20 Hz
    y = signal.lfilter([1, -1], [1, -(1 - 2 * math.pi * 20 / loop.sr)], y)
    # one static gain so the loop peaks at 0.95: no knee or limiter on the sum (the mix used to sit 8% of the time in a soft knee)
    y = y * (0.95 / (np.abs(y).max() + 1e-9))
    return y


def phrase(c, p, rng, sr):
    return np.zeros(len(c.f))


def _fallback(h, p, rng, sr):
    return np.zeros(int(0.05 * sr))


PALETTE = sketch.Palette(
    name="chaos",
    blurb="Feedback that never settles: bursts squeal, tear and collapse, low end resting on your hum. Roll 1 is half-time; roll 2 as you played it.",
    hits={"kick": _fallback, "snare": _fallback, "hat": _fallback},
    phrase=phrase,
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
