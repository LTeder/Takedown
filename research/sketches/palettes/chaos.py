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

For form.py's pieces: `render_loop` takes any even bar count of 4 or more (the escalation is spread over the
bars, so "bars 5-8" is the second half of whatever length; at 8 bars it is exactly the loop.py version), and `render_section` plays the
founder's hums, whistle and noise in the same world:

- hum and whistle: a lead network sits on the sung note (tuned by measurement, since the folded loop pulls a ring sharp)
  and is driven out of lock by the biggest changes in the founder's level; under it a pad of three networks sings the
  chord of the key that fits each bar, held just over the edge of oscillation.
- noise: one pair of networks for the whole section, kicked by every hit with the state carried between bursts; their
  loudness follows how busy the founder is, the body's pitch follows the brightness of the noise through the key, and in
  the last quarter the coupling and the self-FM are taken away and the filters are pulled onto A, E and A, which rings on
  as the piece's last sound.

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
from scipy import ndimage, signal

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

    nb = max(1, int(round(loop.n / (16 * six))))  # bars in this loop (8 in loop.py's loops; the form's beat sections have 4 or 6)
    bar_esc = [ESC[min(7, b * 8 // nb)] for b in range(nb)]  # the escalation spread over the bars: the second half is "bars 5-8"

    def esc(slot):
        return bar_esc[min(slot // 16, nb - 1)]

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
            tail = p["tail"] + int(round(2 * esc(h.slot)))
            sev.append(Ev(T(h.sample), T(grid(h.slot + tail)), h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "snare"))
    elif p["mode"] == "poly":
        sn_sorted = sorted(snares, key=lambda h: h.sample)
        for slot in range(2, 16 * nb, 6):
            near = min(sn_sorted, key=lambda h: abs(h.slot - slot))
            tail = p["tail"] + int(round(2 * esc(slot)))
            sev.append(Ev(T(grid(slot)), T(grid(slot + tail)), min(1.0, 0.45 + 0.55 * near.vel), near.bright, 0.0, esc(slot), mouth_of(near), "snare"))
    else:
        for bar in range(nb):
            bb = [h for h in snares if bar_of(h) == bar and h.slot % 16 in (4, 12)]
            if not bb:
                continue
            top = max(bb, key=lambda h: h.vel)
            slot = bar * 16 + 8
            dev = 0.5 * (top.sample - grid(top.slot))
            tail = p["tail"] + int(round(2 * bar_esc[bar])) - (1 if bar in (1, 3) else 0) + (1 if bar == nb - 1 else 0)
            vel = min(1.0, 0.55 * top.vel + 0.45 * float(np.mean([h.vel for h in bb])) + 0.1)
            sev.append(Ev(T(grid(slot) + dev), T(grid(slot + tail)), vel, top.bright, 0.0, bar_esc[bar], mouth_of(top), "snare"))
    for h in snares:
        r = h.slot % 16
        if r == 8 or h.slot in kslots:
            continue
        if r in (4, 12) and p["mode"] == "asplayed":
            continue
        if r in (4, 12):  # the founder's own backbeat hits: only a quick flicker, so the half-time stays half-time but their weight is heard
            gev.append(Ev(T(h.sample), T(grid(h.slot + 1)), 0.6 * h.vel, h.bright, 0.0, esc(h.slot), mouth_of(h), "ghost"))
            continue
        if r in (7, 9, 10) and bar_of(h) < p["ghost_from"] * nb / 8:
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
    bar_x = np.arange(nb + 1) * 16 * six * OVER
    ramp = 1.0 + 0.7 * np.interp(np.arange(len(mix)), bar_x, np.array(tuple(bar_esc) + (bar_esc[-1],)))
    y = signal.resample_poly(mix * ramp, 1, OVER)
    # remove DC only: a one-pole high-pass at 20 Hz
    y = signal.lfilter([1, -1], [1, -(1 - 2 * math.pi * 20 / loop.sr)], y)
    # one static gain so the loop peaks at 0.95: no knee or limiter on the sum (the mix used to sit 8% of the time in a soft knee)
    y = y * (0.95 / (np.abs(y).max() + 1e-9))
    return y


# ------------------------------------------------------------------ abstract sections
#
# The same network, played as a texture instead of a kit. Three jobs, one mechanism:
#   hum / whistle  a "lead" network sits on the sung note (locked: a steady, slightly wobbling tone) and is driven out of
#                  lock by changes in the founder's level (tears, squeals, then relaxes onto the next note), over a
#                  "pad" network whose three filters are a chord from the key and the notes of the bar, held just above
#                  the edge of oscillation so it breathes.
#   noise          the dense mouth noise is the event stream: every hit kicks the network, whose state carries from one
#                  burst to the next, so the section is one gesture. Loudness follows how busy the founder is; the pitch
#                  of the body follows the brightness of their noise, snapped to the key. In the last quarter the
#                  coupling, the self-FM and the random walks are taken away and the filters are pulled onto A, E and A:
#                  the chaos settles on the tonic and rings out as the last sound.

PAD_LO = 57
PAD_CHAOS = 1.0
PAD_W = (1.0, 0.75, 0.6)
G_REST = 1.0  # loop gain of a settled network: just over the edge, so it sings on A until the amplitude lets it go
SEC_TAIL = {"hum": 2.5, "whistle": 3.0, "noise": 4.0}  # seconds a section may ring past its end


def _gauss(x, sigma):
    return ndimage.gaussian_filter1d(np.asarray(x, float), max(sigma, 1e-3), mode="nearest")


def _up(c, n_s, sr_s):
    """A 200 Hz control curve onto the oversampled sample grid."""
    c = np.asarray(c, float)
    return np.interp(np.arange(n_s) * (200.0 / sr_s), np.arange(len(c)), c)


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _onepole(x, tau, sr_s):
    c = math.exp(-1.0 / (tau * sr_s))
    return signal.lfilter([1 - c], [1, -c], x)


def _flow(n_s, sr_s, spec, F1, r2, r3, G, A, DR, FM, CR, RW, inj, rng):
    """One network played through continuous control curves (all at the oversampled rate)."""
    def walk(a):
        w = signal.lfilter([a], [1, -(1 - a)], rng.standard_normal(n_s))
        return w / (np.abs(w).max() + 1e-9)
    w2, w3, cw, jit = walk(0.003), walk(0.003), walk(0.003), rng.standard_normal(n_s)
    fw = walk(0.004)
    W2, W3 = 1 + RW * w2, 1 + RW * w3
    CRm = CR * (1 + spec["cwalk"] * (0.3 + 3 * RW) * cw)
    F1j = F1 * (1 + spec["fjit"] * (RW > 0.2) * RW * jit) * (1 + spec["fwob"] * fw)
    out = np.zeros(n_s)
    inj = inj + 1e-6 * rng.standard_normal(n_s)
    chaos(np.ascontiguousarray(inj), np.ascontiguousarray(G), np.ascontiguousarray(F1j), np.ascontiguousarray(F1 * r2 * W2),
          np.ascontiguousarray(F1 * r3 * W3), np.ascontiguousarray(DR), np.ascontiguousarray(A), np.ascontiguousarray(FM),
          np.ascontiguousarray(CRm), spec["q"][0], spec["q"][1], spec["q"][2], spec["mix"][0], spec["mix"][1], spec["mix"][2],
          spec["delay"], spec["d1r"], spec["mod"], spec["fold"], spec["xf"], spec["dcr"], spec["ring"], float(sr_s), out)
    return out


def _tuner(spec, sr_s, ratios, g, drive, fm, rw):
    """Map a wanted pitch to the filter setting that makes this network sing it.

    The folded loop pulls a ring sharp at low pitches (about 4% at 110 Hz); two networks on the same note would beat.
    So the network is rung at a grid of settings, its pitch measured, and the setting corrected by interpolation."""
    grid = np.geomspace(80.0, 1400.0, 9)
    n_t = int(1.0 * sr_s)
    rng = np.random.default_rng(5)
    got = []
    for f0 in grid:
        one = lambda v: np.full(n_t, float(v))  # noqa: E731
        y = _flow(n_t, sr_s, spec, one(f0), one(ratios[0]), one(ratios[1]), one(g), one(1.0), one(drive), one(fm), one(spec["cross"]), one(rw),
                  0.03 * rng.standard_normal(n_t), np.random.default_rng(6))[n_t // 2 :]
        z = np.abs(np.fft.rfft(y * np.hanning(len(y)), 8 * len(y)))
        fr = np.fft.rfftfreq(8 * len(y), 1 / sr_s)
        k = np.flatnonzero((fr > 0.8 * f0) & (fr < 1.25 * f0))
        j = k[np.argmax(z[k])]
        if 0 < j < len(z) - 1:
            a_, b_, c_ = np.log(z[j - 1] + 1e-12), np.log(z[j] + 1e-12), np.log(z[j + 1] + 1e-12)
            d = 0.5 * (a_ - c_) / (a_ - 2 * b_ + c_ + 1e-12)
            got.append(fr[j] + d * (fr[1] - fr[0]))
        else:
            got.append(fr[j])
    got = np.array(got)
    ratio = grid / np.maximum(got, 1.0)
    ratio = np.where(np.abs(np.log(ratio)) > 0.2, 1.0, ratio)  # a measurement that failed leaves that point alone

    def fix(hz):
        return hz * np.interp(np.log(hz), np.log(grid), ratio)
    return fix


def _bursts(n_s, sr_s, times, weights, tau):
    """Sum of decaying exponentials, one per hit: the shared burst shape for gain, level and escalation."""
    imp = np.zeros(n_s)
    for t, w in zip(times, weights):
        if 0 <= t < n_s:
            imp[t] += w
    return _onepole(imp, tau, sr_s) / (1 - math.exp(-1.0 / (tau * sr_s)))  # unit-height at the hit


def _mouth_inj(n_s, hits, scale_fn, mouth_of, sr_s):
    inj = np.zeros(n_s)
    for h in hits:
        m = mouth_of(h)
        if m is None:
            continue
        a = int(h.sample * OVER)
        m = m[: int(0.04 * sr_s)][: max(0, n_s - a)]
        inj[a : a + len(m)] += scale_fn(h) * m
    return inj


def _end_env(n_s, sr_s, n_sec, tau_after, down_db=8.0, ramp=0.9):
    """1 through the section, easing to -down_db at its end (a handover, not a cut), then a slow exponential ring-out."""
    t = np.arange(n_s) / sr_s
    te = n_sec / sr_s
    e = np.ones(n_s)
    k = (t > te - ramp) & (t <= te)
    e[k] = 10 ** (-down_db / 20 * _smoothstep((t[k] - (te - ramp)) / ramp))
    post = t > te
    e[post] = 10 ** (-down_db / 20) * np.exp(-(t[post] - te) / tau_after)
    return e


def _start_env(n_s, sr_s, ms=40):
    e = np.ones(n_s)
    k = int(ms / 1000 * sr_s)
    e[:k] = np.sin(0.5 * np.pi * np.arange(k) / k) ** 2
    return e


def _sec_spec(p, kind, roll):
    """Network settings for the abstract voices: designed defaults, jittered for rerolls from the palette's own seed."""
    rr = np.random.default_rng([roll, p["seed"], 7])
    U = (lambda lo, hi: float(rr.uniform(lo, hi))) if roll != 1 else (lambda lo, hi: 0.5 * (lo + hi))
    lead = dict(g_idle=0.3, drive=3.0, q=(10.0, 4.0, 3.0), mix=(1.2, 0.35, 0.2), cross=U(0.15, 0.3), delay=U(3, 6), d1r=1.618, mod=0.3, fold=False,
                xf=0.5, dcr=0.995, ring=int(U(0, 2)), cwalk=1.0, fjit=0.02, fwob=0.01)
    pad = dict(g_idle=0.3, drive=2.0, q=(14.0, 12.0, 10.0), mix=(1.0, 0.3, 0.2), cross=U(0.1, 0.2), delay=U(4, 8), d1r=1.47, mod=0.0, fold=False,
               xf=0.3, dcr=0.998, ring=int(U(0, 2)), cwalk=0.3, fjit=0.0, fwob=0.0)
    body = dict(g_idle=0.3, drive=U(3.5, 5.0), q=(U(7, 9), 4.0, 3.0), mix=(0.9, 0.8, 0.6), cross=U(0.3, 0.45), delay=U(12, 24), d1r=1.47, mod=0.7, fold=True,
                xf=U(1.2, 2.0), dcr=0.99, ring=int(U(0, 2)), cwalk=2.0, fjit=0.2, fwob=0.15)
    grit = dict(g_idle=0.3, drive=U(2.5, 3.5), q=(8.0, 5.0, 4.0), mix=(0.9, 0.7, 0.6), cross=0.3, delay=U(8, 14), d1r=1.7, mod=0.2, fold=True,
                xf=0.5, dcr=0.96, ring=int(U(0, 2)), cwalk=0.5, fjit=0.0, fwob=0.03)
    return dict(lead=lead, pad=pad, body=body, grit=grit)


def _chords(sec, form):
    """Per bar: the triad of the key that best covers the bar's notes (stable: it changes when another clearly does better)."""
    bar = sec.n / sec.bars
    triads = []
    for r in form.scale:
        third = 3 if (r + 3) % 12 in form.scale else 4
        triads.append((r, (r + third) % 12, (r + 7) % 12))
    out, cur = [], 0
    for b in range(sec.bars):
        w = np.zeros(12)
        for nt in sec.notes:
            ov = min(nt.end, (b + 1) * bar) - max(nt.start, b * bar)
            if ov > 0:
                w[(nt.midi - form.root) % 12] += ov / bar * (0.3 + nt.vel)
        sc = [1.2 * w[t[0]] + w[t[1]] + w[t[2]] for t in triads]
        best = int(np.argmax(sc)) if max(sc) > 0.02 else cur
        if sc[best] > 1.25 * sc[cur] + 0.01:
            cur = best
        out.append(triads[cur])
    return out


def _fold_into(m, lo, hi):
    while m < lo:
        m += 12
    while m >= hi:
        m -= 12
    return m


def _lead_pad(sec, form, p, roll, kind):
    sr_s = form.sr * OVER
    n = sec.n
    tail = int(SEC_TAIL[kind] * form.sr)
    n_s = (n + tail) * OVER
    nf = len(sec.level)
    sp = _sec_spec(p, kind, roll)
    rr = np.random.default_rng([roll, p["seed"], 11, len(sec.notes)])
    ctl_n = int(math.ceil((n + tail) / form.sr * 200)) + 2

    def pad_ctl(c, fill):
        c = np.asarray(c, float)
        return np.concatenate([c, np.full(max(0, ctl_n - len(c)), fill)])[:ctl_n]

    level = pad_ctl(sec.level, 0.0)
    # --- notes: merge repeats and specks, hold through gaps
    notes = []
    for nt in sorted(sec.notes, key=lambda x: x.start):
        if notes and notes[-1]["midi"] == nt.midi and nt.start - notes[-1]["end"] < 0.3 * form.sr:
            notes[-1]["end"] = nt.end
            continue
        notes.append(dict(start=nt.start, end=nt.end, midi=nt.midi, pitch=nt.pitch, vel=nt.vel))
    notes = [x for i, x in enumerate(notes) if x["end"] - x["start"] >= ({"hum": 0.16, "whistle": 0.13}[kind] if sec.n > 8 * form.sr else {"hum": 0.08, "whistle": 0.11}[kind]) * form.sr or i == 0 or i == len(notes) - 1]
    # --- level, stress, lock
    Ls = _gauss(level, 2.0)  # ~10 ms
    slow = _gauss(level, 100.0)  # ~0.5 s
    dev = np.abs(_gauss(level, 10.0) - slow)
    lo_d, hi_d = np.percentile(dev, [50, 97])
    dn = np.clip((dev - lo_d) / max(hi_d - lo_d, 2.0), 0, 1)
    # out of lock at the biggest changes of level, about one in 2.5 s, each a swell of about half a second; a little wobble elsewhere
    pk, _ = signal.find_peaks(_gauss(dn, 6.0), distance=int(1.3 * 200))
    pk = sorted(pk, key=lambda i: -dn[i])[: max(1, int(round(sec.n / form.sr / 2.5)))]
    stress = 0.12 * dn
    x_ = np.arange(ctl_n)
    for i in pk:
        stress = np.maximum(stress, np.exp(-0.5 * ((x_ - i - 20) / 36.0) ** 2) * (0.6 + 0.4 * dn[i]))
    stress = np.clip(stress, 0, 1)
    gate = _gauss(np.clip((Ls - 12.0) / 16.0, 0, 1) ** 1.5, 20.0)
    # --- pitch path of the lead: the note (locked) or the sung contour (out of lock)
    if not notes:
        return np.zeros(n + tail)
    mids_ = np.array([x["midi"] for x in notes])
    shift = 0 if kind == "whistle" else 12 * int(round((58.0 - float(np.median(mids_))) / 12.0))  # the whole melody moves by octaves, its shape kept
    lo, hi = (70, 100) if kind == "whistle" else (45, 87)
    snapped = np.full(ctl_n, np.nan)
    for x in notes:
        a, b = int(x["start"] / form.sr * 200), int(x["end"] / form.sr * 200)
        snapped[a:b] = _fold_into(x["midi"] + shift, lo, hi)
    cont = pad_ctl(sec.contour, np.nan)
    sh = np.zeros(ctl_n)
    # shift of the octave per note is the same for snapped and sung pitch
    for x in notes:
        a, b = int(x["start"] / form.sr * 200), int(x["end"] / form.sr * 200)
        sh[a:b] = _fold_into(x["midi"] + shift, lo, hi) - x["midi"]
    idx = np.flatnonzero(~np.isnan(snapped))
    if len(idx) == 0:
        return np.zeros(n + tail)
    hold = np.maximum.accumulate(np.where(np.isnan(snapped), 0, np.arange(ctl_n)))  # hold the last note through gaps and dropped specks
    hold = np.where(np.arange(ctl_n) < idx[0], idx[0], hold)
    snap_i = snapped[hold]
    sh_i = sh[hold]
    cidx = np.flatnonzero(~np.isnan(cont))
    cont_i = np.interp(np.arange(ctl_n), cidx, cont[cidx]) + sh_i if len(cidx) else snap_i
    cont_i = np.where(np.abs(cont_i - snap_i) > 2.0, snap_i, cont_i)  # the contour never leaves the note by more than a tone
    # a note change is a step; lock glides the step over ~30 ms, out of lock the sung contour's own movement shows
    m_ctl = snap_i + (1 - np.clip(1.5 * (1 - np.exp(-3 * stress)) , 0, 1)) * 0 + stress * (cont_i - snap_i)
    m_s = _up(m_ctl, n_s, sr_s)
    m_s = _onepole(m_s, ({"hum": 0.06, "whistle": 0.08}[kind] if sec.n > 8 * form.sr else 0.04), sr_s)
    F1 = _tuner(sp["lead"], sr_s, (2.0, 3.0), 1.12, sp["lead"]["drive"], 0.05, 0.03)(440.0 * 2 ** ((m_s - 69) / 12))
    st_s = _up(stress, n_s, sr_s)
    gate_s = _up(gate, n_s, sr_s)
    # --- events: note starts (a nudge) and the section's own hits (a kick of the network)
    long_ = [x for x in notes if x["end"] - x["start"] >= 0.4 * form.sr]  # only a held note gets a nudge; a run of short ones just moves
    nudge = _bursts(n_s, sr_s, [int(x["start"] * OVER) for x in long_], [0.6] * len(long_), 0.1)
    hit_t = [int(h.sample * OVER) for h in sec.hits]
    hb = _bursts(n_s, sr_s, hit_t, [h.vel for h in sec.hits], 0.25)
    mouth_of = lambda h: sketch.norm(signal.resample_poly(np.asarray(h.mouth, float), OVER, 1)) if len(h.mouth) > 8 else None  # noqa: E731
    end = _end_env(n_s, sr_s, n * OVER, {"hum": 0.9, "whistle": 1.0}[kind], 12.0, 1.4)
    # --- lead
    sl = sp["lead"]
    g_lock = 1.12
    G = g_lock + (1.5 - g_lock) * st_s + 1.4 * nudge + 2.5 * hb
    A = (0.04 + 0.96 * gate_s) * (0.8 + 0.4 * np.minimum(1, st_s + 0.4 * nudge)) * (1 + 0.6 * np.minimum(hb, 1)) * end * _start_env(n_s, sr_s)
    DR = sl["drive"] * (0.8 + 0.8 * st_s)
    FM = 0.05 + 0.7 * st_s ** 1.2
    CR = np.full(n_s, sl["cross"])
    RW = 0.03 + 0.12 * st_s
    inj = 0.05 * np.ones(n_s) * 0
    rng = np.random.default_rng([roll, p["seed"], 21, len(sec.notes)])
    inj = inj + 0.03 * rng.standard_normal(n_s) * (0.3 + gate_s) + 1.5 * nudge * rng.standard_normal(n_s) * 0.1
    inj = inj + _mouth_inj(n_s, sec.hits, lambda h: 2.0 * h.vel, mouth_of, sr_s)
    r2 = np.full(n_s, 2.0 if kind == "hum" else 2.0) * 1.0
    r3 = np.full(n_s, 3.0)
    lead = _flow(n_s, sr_s, sl, F1, r2, r3, G, A, DR, FM, CR, RW, inj, rng)
    # --- pad: the chord of the key that fits the bar, three networks (root, fifth, third), each held just over the edge of oscillation
    ch = _chords(sec, form)
    bar = n / sec.bars
    tones = np.zeros((3, n_s))
    for b, (r, t, f) in enumerate(ch):
        root = _fold_into(form.root + r, PAD_LO, PAD_LO + 12)
        third = root + 12 + ((t - r) % 12)
        fifth = root + 7
        s0 = int(b * bar * OVER)
        s1 = n_s if b == len(ch) - 1 else int((b + 1) * bar * OVER)
        tones[0, s0:s1], tones[1, s0:s1], tones[2, s0:s1] = root, fifth, third
    sq = sp["pad"]
    slow_gate = _up(_gauss(np.clip((Ls - 6.0) / 20.0, 0, 1), 130.0), n_s, sr_s)  # phrases, not notes: a breath of under half a second does not stop the pad
    st_slow = _onepole(st_s, 0.3, sr_s)
    Gp = 1.04 + 0.3 * st_slow + 0.2 * _onepole(hb, 0.1, sr_s)
    Ap = (0.04 + 0.96 * slow_gate) * end * _start_env(n_s, sr_s, 120)
    pad = np.zeros(n_s)
    fix = _tuner(sq, sr_s, (2.0, 3.0), 1.04, sq["drive"], 0.004, 0.002)
    for i, wgt in enumerate(PAD_W):
        mi = _onepole(tones[i], 0.35, sr_s)  # a chord change glides over about a third of a second
        hz = 440.0 * 2 ** ((mi - 69) / 12)
        inj_p = 0.0005 * np.random.default_rng([roll, p["seed"], 31, i]).standard_normal(n_s)  # only enough to start the ring: more is heard as a flutter
        pad += wgt * _flow(n_s, sr_s, sq, fix(hz), np.full(n_s, 2.0), np.full(n_s, 3.0), Gp, Ap, np.full(n_s, sq["drive"]), PAD_CHAOS * (0.004 + 0.15 * st_slow),
                           np.full(n_s, sq["cross"]), PAD_CHAOS * (0.002 + 0.03 * st_slow), inj_p, np.random.default_rng([roll, p["seed"], 41, i]))

    def lvl(x, g):  # to a fixed RMS over the section (a spike of the network must not decide how loud the sustained tone is)
        seg_ = x[: n * OVER]
        return x / (np.sqrt(np.mean(seg_**2)) + 1e-9) * g * 0.25
    mix = lvl(lead, 1.0) + lvl(pad, p.get("pad_level", 0.4))
    y = signal.resample_poly(mix, 1, OVER)
    y = signal.lfilter([1, -1], [1, -(1 - 2 * math.pi * 20 / form.sr)], y)
    if "_stems" in p:
        p["_stems"].update(lead=lead, pad=pad)
    return y * (0.9 / (np.abs(y).max() + 1e-9))


def _noise(sec, form, p, roll):
    sr_s = form.sr * OVER
    n = sec.n
    tail = int(SEC_TAIL["noise"] * form.sr)
    n_s = (n + tail) * OVER
    sp = _sec_spec(p, "noise", roll)
    hits = sorted(sec.hits, key=lambda h: h.sample)
    mouth_of = lambda h: sketch.norm(signal.resample_poly(np.asarray(h.mouth, float), OVER, 1)) if len(h.mouth) > 8 else None  # noqa: E731
    ht = [int(h.sample * OVER) for h in hits]
    hv = np.array([h.vel for h in hits])
    hb_ = np.array([h.bright for h in hits])
    n_sec_s = n * OVER
    t = np.arange(n_s) / sr_s
    te = n / form.sr
    x_ = t / te
    # the founder's brightness as a slow curve, and how busy they are as a slow level
    bright = np.interp(np.arange(n_s), ht, hb_) if len(ht) else np.zeros(n_s)
    bright = _onepole(_onepole(bright, 0.10, sr_s), 0.10, sr_s)
    busy = _bursts(n_s, sr_s, ht, hv, 0.3) * (1 - math.exp(-1 / (0.3 * sr_s)))
    busy = busy / (np.percentile(busy[:n_sec_s], 90) + 1e-9)
    # the arc: it builds to about 70% of the section; the last quarter is the settling
    settle = _smoothstep((x_ - 0.76) / (1.0 - 0.76 + 0.02))
    settle = np.where(x_ > 1.0, 1.0, settle)
    arc = _smoothstep(x_ / 0.7) * (1 - settle)
    # --- body: pitch follows brightness through the key, in steps
    steps = np.round(bright * 11).astype(int)
    base = 45
    scale_midi = np.array([scale_up(base, k) for k in range(0, 12)], float)
    m_body = scale_midi[np.clip(steps, 0, 11)]
    m_body = _onepole(m_body, 0.025, sr_s)
    # settle onto A: the pitch path is pulled to the tonic as the settling goes
    m_body = m_body * (1 - settle ** 1.5) + (45.0 - 1.15) * settle ** 1.5  # a little flat: the folded loop pulls the ring about 115 cents sharp (measured over rolls 1-4: 14-31 cents sharp at 0.9)
    F1 = 440.0 * 2 ** ((m_body - 69) / 12)
    r2 = np.where(settle > 0, 2.0 + 2.3 * (1 - settle), 4.3)
    r3 = np.where(settle > 0, 3.0 + 6.1 * (1 - settle), 9.1)
    burst_w = 0.4 + 1.2 * np.clip((hv - 0.3) / 0.5, 0, 1.2)
    bu = _bursts(n_s, sr_s, ht, burst_w, 0.07)
    sb = sp["body"]
    G = (0.9 + 0.25 * arc) + (1 - settle) * (0.9 + 1.6 * arc) * np.minimum(bu, 2.5) + settle * (G_REST - 0.9)
    A = ((0.15 + 0.85 * np.clip(busy, 0, 1.2) ** 0.8) * (0.5 + 0.5 * arc + 0.5 * (1 - settle)) * (1 - settle) + 0.55 * settle) * _start_env(n_s, sr_s)
    DR = sb["drive"] * (0.8 + 0.5 * arc) * (1 - settle) + 1.1 * settle  # a settled network still sings: the fold keeps it going
    FM = (0.3 + 1.8 * arc) * (1 - settle) ** 2
    CR = sb["cross"] * (1 - 0.7 * settle)
    RW = (0.1 + 0.5 * arc) * (1 - settle)
    inj = _mouth_inj(n_s, hits, lambda h: 1.8 * h.vel * (0.6 + arc[min(int(h.sample * OVER), n_s - 1)]), mouth_of, sr_s)
    rng = np.random.default_rng([roll, p["seed"], 51])
    inj = inj + _bursts(n_s, sr_s, ht, 0.3 * hv, 0.004) * rng.standard_normal(n_s) * (1 - settle)
    # the last strike: one pulse into the settled network so it has something to ring with
    ks = int((n - 0.3 * form.sr) * OVER)
    G = G + 1.6 * _bursts(n_s, sr_s, [ks], [1.0], 0.1)
    inj[ks : ks + 400] += 3.0 * np.sin(np.pi * np.arange(400) / 400)
    end = _end_env(n_s, sr_s, n_sec_s, 1.5, 7.0, 1.2)
    body = _flow(n_s, sr_s, sb, F1, r2, r3, G, A * end, DR, FM, CR, RW, inj, rng)
    # --- grit: high, folded, the founder's own brightness steering it
    sg = sp["grit"]
    m_g = np.array([scale_up(69, k) for k in range(0, 12)], float)[np.clip(steps, 0, 11)]
    Fg = 440.0 * 2 ** ((_onepole(m_g, 0.02, sr_s) - 69) / 12)
    bg = _bursts(n_s, sr_s, ht, 0.5 + hv, 0.015)
    Gg = (0.8 + 0.3 * arc) + (1 - settle) * 3.0 * np.minimum(bg, 1.6)
    Ag = (0.1 + 0.9 * np.clip(busy, 0, 1.2)) * (1 - settle) * (0.3 + 0.7 * arc) * end * _start_env(n_s, sr_s)
    injg = _mouth_inj(n_s, hits, lambda h: 3.0 * h.vel, mouth_of, sr_s) * (1 - settle)
    grit = _flow(n_s, sr_s, sg, Fg, np.full(n_s, 1.505), np.full(n_s, 2.13), Gg, Ag, np.full(n_s, sg["drive"]), np.full(n_s, 0.3), np.full(n_s, sg["cross"]), np.full(n_s, 0.1), injg, np.random.default_rng([roll, p["seed"], 61]))

    def lvl(x, g):
        a = np.abs(x[:n_sec_s])
        ref = np.percentile(a[a > 1e-4], 95) if (a > 1e-4).any() else 1.0
        return x / ref * g
    mix = lvl(body, 1.0) + lvl(grit, p.get("grit_level", 0.8))
    if "_stems" in p:
        p["_stems"].update(body=body, grit=grit)
    y = signal.resample_poly(mix, 1, OVER)
    y = signal.lfilter([1, -1], [1, -(1 - 2 * math.pi * 20 / form.sr)], y)
    return y * (0.9 / (np.abs(y).max() + 1e-9))


def render_section(sec, form, p: dict, roll: int) -> np.ndarray:
    """An abstract section (hum, whistle, noise) in the chaos world; length sec.n plus a ringing tail."""
    if sec.kind == "noise":
        return _noise(sec, form, p, roll)
    return _lead_pad(sec, form, p, roll, "whistle" if sec.kind == "whistle" else "hum")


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
PALETTE.render_section = render_section
