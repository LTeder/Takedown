"""Pulsar: rhythm and pitch as one thing at two speeds (Roads' pulsar synthesis, Stockhausen's point).

Every sound is a train of pulsarets: tiny windowed bursts of a few sine
partials (a formant), or of the founder's own mouth transient squeezed into a
millisecond or two. A train has a rate (pulses per second), a pulsaret width
(duty cycle, which sets how open the formant is) and a mask (pulses dropped
by pattern). Below about 20 Hz the pulses are a roll of clicks; above it
they fuse into a tone, and a roll that accelerates crosses from one into the
other.

- Low voice: one train that is kick and bass in one. A kick is the rate
  dropping from a few times the root to the octave under the bass note; it
  then lifts, like a rubber band, into the hum's bass note and sustains as a
  buzzing formant that sweeps. From bar 5 its pulses are gated on a
  32nd-note pattern, so the bass chops itself.
- Snare: a click burst that accelerates into a tone on the third or fifth of
  the current bass note (from bar 5 the tones walk up the scale).
- Hat: one to three pulsarets, the first a shrunk copy of the mouth's own
  hat transient, width opened by brightness, plus a tuned knock.
- Rolls: some pairs of the founder's hits are joined by a roll that
  accelerates into the next hit. In bars 1-4 it stays a roll; later it
  crosses into pitch on a chord tone, so the beat turns melodic.

The pattern, swing, velocities and brightness are the founder's as played;
nothing is added except the rolls between hits. Per-voice drive (tanh) is
the only mangle; no bus effects. The hat pulsarets are narrow and a little
aliased on purpose (no oversampling).
"""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402
from sketch import filt  # noqa: E402

LOW, SNARE, HAT, ROLL, N_ST = 0, 1, 2, 3, 4
STREAM_GAIN = (0.65, 1.0, 0.85, 0.8)
DRIVE = (2.2, 1.8, 2.6, 1.6)
SCALE_MINOR = (0, 2, 3, 5, 7, 8, 10)
SCALE_MAJOR = (0, 2, 4, 5, 7, 9, 11)
PCS = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8,
       "A": 9, "A#": 10, "Bb": 10, "B": 11}


def hz(m):
    return 440.0 * 2.0 ** ((np.asarray(m, float) - 69.0) / 12.0)


def vel_gain(v):
    return 10 ** ((np.asarray(v, float) - 1) * 24 / 20)


# ------------------------------------------------------------------ the pulsaret renderer


@njit
def render_pulses(P, TAB, n, nst, sr):
    """Sum every pulsaret: window(u^skew) * (sine formant + two more partials + optional table), at fractional start times."""
    out = np.zeros((nst, n))
    for k in range(P.shape[0]):
        t, amp, wd, a = P[k, 0], P[k, 1], P[k, 2], P[k, 3]
        if wd <= 0.0 or amp == 0.0:
            continue
        fm, r2, a2, r3, a3, ph = P[k, 4], P[k, 5], P[k, 6], P[k, 7], P[k, 8], P[k, 9]
        t0, tl, tg, tr, st = int(P[k, 10]), int(P[k, 11]), P[k, 12], P[k, 13], int(P[k, 14])
        i0 = int(np.ceil(t * sr))
        i1 = min(int(np.floor((t + wd) * sr)), n - 1)
        for i in range(max(i0, 0), i1 + 1):
            tt = i / sr - t
            u = tt / wd
            if u < 0.0 or u >= 1.0:
                continue
            s = np.sin(np.pi * u**a)
            w = s * s
            x = np.sin(6.283185307179586 * fm * tt + ph)
            if a2 != 0.0:
                x += a2 * np.sin(6.283185307179586 * r2 * fm * tt + 1.7 * ph)
            if a3 != 0.0:
                x += a3 * np.sin(6.283185307179586 * r3 * fm * tt + 0.6 * ph)
            if tg != 0.0:
                pos = tt * sr * tr
                j = int(pos)
                if j < tl - 1:
                    fr = pos - j
                    x += tg * (TAB[t0 + j] * (1.0 - fr) + TAB[t0 + j + 1] * fr)
            out[st, i] += amp * w * x
    return out


class Bag:
    """Collects pulsarets (one row each) and the mouth tables they may carry."""

    def __init__(self):
        self.rows: list[np.ndarray] = []
        self.tabs: list[np.ndarray] = [np.zeros(2)]
        self.tab_at: dict[int, tuple[int, int]] = {}
        self.off = 2

    def table(self, key: int, x: np.ndarray) -> tuple[int, int]:
        if key not in self.tab_at:
            self.tab_at[key] = (self.off, len(x))
            self.tabs.append(x)
            self.off += len(x)
        return self.tab_at[key]

    def add(self, st, t, amp, wid, fm, skew=0.65, r2=2.41, a2=0.0, r3=0.5, a3=0.0, ph=0.0, tab=None, tg=0.0, tr=1.0):
        """Vectorised: every argument may be a scalar or an array the length of `t`."""
        t = np.atleast_1d(np.asarray(t, float))
        if t.size == 0:
            return
        tb0, tbn = tab if tab is not None else (0, 2)
        cols = [t, amp, wid, skew, fm, r2, a2, r3, a3, ph, tb0, tbn, tg, tr, st]
        arr = np.empty((t.size, 15))
        for c, v in enumerate(cols):
            arr[:, c] = v
        self.rows.append(arr)

    def render(self, n: int, sr: int) -> np.ndarray:
        P = np.concatenate(self.rows) if self.rows else np.zeros((0, 15))
        return render_pulses(P, np.concatenate(self.tabs), n, N_ST, float(sr))


# ------------------------------------------------------------------ timing of pulses


def pulse_times(rate: np.ndarray, sr: int):
    """Pulse positions of a train with a per-sample rate in Hz: (index of the sample after, exact time in samples)."""
    ph = np.cumsum(rate) / sr + (1.0 - 1e-9)
    prev = np.concatenate([[1.0 - 1e-9], ph[:-1]])
    f, fprev = np.floor(ph), np.floor(prev)
    idx = np.nonzero(f > fprev)[0]
    frac = (f[idx] - prev[idx]) / np.maximum(ph[idx] - prev[idx], 1e-12)
    return idx, idx - 1 + frac


def accel_times(d: float, r0: float, r1: float):
    """Pulse times (s from the start) of an exponential acceleration from r0 to r1 over d s, the last pulse exactly at d."""
    rho = r1 / r0
    lr = np.log(rho)
    ntot = r0 * d * (rho - 1.0) / lr
    j = np.arange(0, int(np.floor(ntot)) + 1)
    c = ntot - j
    tau = d * np.log1p(c * lr / (r0 * d)) / lr
    tau = tau[::-1]
    return tau, r0 * rho ** (tau / d)


# ------------------------------------------------------------------ the key


class Key:
    def __init__(self, key: str):
        name, _, mode = key.partition(" ")
        self.root = PCS.get(name, 9)
        self.scale = SCALE_MAJOR if mode.startswith("maj") else SCALE_MINOR
        self.notes = np.array([m for m in range(12, 110) if (m - self.root) % 12 in self.scale])

    def step(self, m: float, steps: int) -> int:
        i = int(np.argmin(np.abs(self.notes - m)))
        return int(self.notes[min(max(i + steps, 0), len(self.notes) - 1)])

    def into(self, m: float, lo: int, hi: int) -> int:
        while m < lo:
            m += 12
        while m > hi:
            m -= 12
        return int(m)


# ------------------------------------------------------------------ params


def params(rng) -> dict:
    d = dict(
        sub=1.0,  # kick drop target, octaves below the bass note
        hi_mul=2.0,  # kick sweep start above the target, scaled by velocity
        kick_tau=0.024, hold=0.085, lift_tau=0.035,
        k0=1.7, k1=2.6, duty=0.78, a2=0.45, a3=0.55, r2=2.41,
        duck=0.92, duck_tau=0.055, sus=0.08, hold_len=1.0, sub_mix=0.6, mask_from=4, mask_prob=0.65,
        masks=((1, 1, 1, 1), (1, 0, 1, 1), (1, 1, 0, 1), (1, 0, 1, 0), (1, 1, 1, 0)),
        sn_deg=(2, 4), sn_walk=(2, 4, 6, 7, 4, 2), sn_dur=0.095, sn_r0=16.0, sn_tail=0.13,
        sn_k=1.4, sn_duty=0.55,
        hat_hi=5200.0, hat_ratio=1.47, hat_knock=0.35, hat_mouth=1.0,
        roll_a=0.3, roll_b=0.6, cross_b=0.8, roll_r0=9.0, roll_end=36.0, roll_mouth=0.8,
        drive_low=2.2, bass_oct=1.0, low_gain=1.0, tone_lo=52,
    )
    if rng is None:
        return d
    d.update(
        sub=float(rng.choice([1.0, 1.0, 2.0])), hi_mul=rng.uniform(1.4, 3.0),
        kick_tau=rng.uniform(0.016, 0.035), hold=rng.uniform(0.06, 0.12), lift_tau=rng.uniform(0.02, 0.06),
        k0=rng.uniform(0.9, 2.8), k1=rng.uniform(2.0, 5.0), duty=rng.uniform(0.45, 1.0),
        a2=rng.uniform(0.2, 0.7), a3=rng.uniform(0.3, 0.8), r2=float(rng.choice([2.41, 1.59, 3.76, 2.0])),
        sus=rng.uniform(0.06, 0.2), duck=rng.uniform(0.75, 0.97), duck_tau=rng.uniform(0.035, 0.08), mask_prob=rng.uniform(0.5, 0.9),
        masks=tuple(tuple(int(v) for v in rng.integers(0, 2, 4)) for _ in range(5)),
        sn_deg=(int(rng.choice([2, 4, 5])), int(rng.choice([4, 6, 7]))),
        sn_walk=tuple(int(v) for v in rng.choice([2, 4, 5, 6, 7, 9], 6)),
        sn_dur=rng.uniform(0.075, 0.12), sn_r0=rng.uniform(11.0, 22.0), sn_tail=rng.uniform(0.09, 0.18),
        sn_k=rng.uniform(1.0, 1.9), sn_duty=rng.uniform(0.4, 0.8),
        hat_hi=rng.uniform(3800.0, 7200.0), hat_ratio=float(rng.choice([1.47, 1.83, 2.09, 1.31])),
        hat_knock=rng.uniform(0.15, 0.55),
        roll_a=rng.uniform(0.2, 0.4), roll_b=rng.uniform(0.45, 0.75), cross_b=rng.uniform(0.55, 0.9),
        roll_r0=rng.uniform(6.0, 14.0), roll_end=rng.uniform(26.0, 55.0), drive_low=rng.uniform(1.6, 3.0), low_gain=rng.uniform(0.85, 1.15), tone_lo=int(rng.choice([45, 52, 57])),
        bass_oct=float(rng.choice([1.0, 1.0, 0.5])),
    )
    d["masks"] = tuple(m if any(m) else (1, 1, 1, 1) for m in d["masks"])
    return d


# ------------------------------------------------------------------ helpers over the loop


def mouth_table(bag: Bag, h, sr: int, hp_hz: float, ms: float = 8.0) -> tuple[int, int]:
    key = h.src * 8 + int(hp_hz // 400) % 8
    key = key * 64 + int(ms)
    if key in bag.tab_at:
        return bag.tab_at[key]
    m = np.asarray(h.mouth, float)[: int(ms * 1e-3 * sr)].copy()
    if len(m) < 16:
        m = np.zeros(16)
    m = filt(m, "hp", hp_hz, 0.7, sr)
    m = m / (np.abs(m).max() + 1e-9)
    m *= np.hanning(2 * len(m))[len(m) :] ** 0.5  # fade the end so the grain never clicks
    return bag.table(key, m)


class Score:
    """What the loop asks for: where each hit is, the bass note under it, and which roll lands where."""

    def __init__(self, loop, p: dict, roll: int):
        self.loop, self.p, self.roll, self.sr = loop, p, roll, loop.sr
        self.key = Key(loop.key)
        self.bs = np.array([b.start for b in loop.bass])
        self.bm = np.array([b.midi for b in loop.bass])
        self.hits = sorted(loop.hits, key=lambda h: h.sample)
        self.six = loop.sixteenth
        self.sn_idx = {h.sample: i for i, h in enumerate(x for x in self.hits if x.role == "snare")}

    def rng(self, tag: str, a: int, b: int = 0):
        return np.random.default_rng([self.roll, zlib.crc32(tag.encode()), int(a), int(b)])

    def note_at(self, sample: int) -> int:
        if not len(self.bs):
            return 45
        i = int(np.searchsorted(self.bs, sample + int(0.03 * self.sr), "right")) - 1
        return int(self.bm[max(i, 0)])

    def bar(self, sample: int) -> int:
        return int(sample / (16 * self.six * self.sr))

    def tone_midi(self, h, deg_steps: int) -> int:
        lo = self.p["tone_lo"]
        return self.key.into(self.key.step(self.note_at(h.sample), deg_steps), lo, lo + 19)

    def snare_degree(self, h) -> int:
        """One degree per snare, shared by the snare's own tone and any roll that crosses into it (they must agree)."""
        if self.bar(h.sample) >= 4:
            return self.p["sn_walk"][self.sn_idx.get(h.sample, 0) % len(self.p["sn_walk"])]
        return self.p["sn_deg"][0] if (h.slot % 16) == 4 else self.p["sn_deg"][1]

    def plan_rolls(self) -> dict:
        """Pairs (A, B) of consecutive hits joined by a roll: B.sample -> (A, crosses into pitch)."""
        p, out = self.p, {}
        hs = self.hits
        for i in range(1, len(hs)):
            a, b = hs[i - 1], hs[i]
            gap = (b.sample - a.sample) / self.sr
            if gap < 0.2 or gap > 0.8:
                continue
            late = self.bar(b.sample) >= 4
            r = self.rng("roll", b.sample)
            pr = (p["roll_b"] if late else p["roll_a"]) * (0.6 if b.role == "hat" else 1.0)
            go = r.random() < pr
            cross = late and b.role in ("snare", "kick") and r.random() < p["cross_b"]
            if b.slot == 64:
                go, cross = True, True  # the riser into bar 5
            if go:
                out[b.sample] = (a, cross)
        return out


# ------------------------------------------------------------------ voices


def duck(ta: np.ndarray, hits_t: np.ndarray, depth: float, tau: float) -> np.ndarray:
    """Pulse masking by the beat: low-voice pulses just after a snare (or hat) are thinned so the hit is heard on its own."""
    if not len(hits_t):
        return np.ones_like(ta)
    i = np.searchsorted(hits_t, ta + 0.003, "right") - 1
    dt = ta - hits_t[np.maximum(i, 0)]
    g = np.where((i >= 0) & (dt > -0.003), 1.0 - depth * np.exp(-np.maximum(dt, 0.0) / tau), 1.0)
    return g


def low_voice(bag: Bag, sc: Score) -> None:
    """Kick and bass as one train: rate drops to the octave below the bass note, lifts into the note, sustains."""
    p, sr, loop = sc.p, sc.sr, sc.loop
    kicks = [h for h in sc.hits if h.role == "kick"]
    sn_t = np.array([h.sample / sr for h in sc.hits if h.role == "snare"])
    ev = {}
    for b in loop.bass:
        ev[b.start] = dict(midi=b.midi, vel=b.vel, brt=b.brt, kv=0.0, length=(b.end - b.start) / sr)
    for k in kicks:
        near = [s for s in ev if abs(s - k.sample) < 0.04 * sr]
        if near:
            e = ev[near[0]]
            e["kv"] = max(e["kv"], k.vel)
            e["vel"] = max(e["vel"], 0.6 * k.vel + 0.4 * e["vel"])
            e["brt"] = 0.5 * (e["brt"] + k.bright)
        else:
            ev[k.sample] = dict(midi=sc.note_at(k.sample), vel=k.vel, brt=k.bright, kv=k.vel, length=0.2)
    starts = sorted(ev)
    for n_, s in enumerate(starts):
        e = ev[s]
        nxt = starts[n_ + 1] if n_ + 1 < len(starts) else s + int(0.6 * sr)
        end = min(nxt, s + int(max(e["length"] * p["hold_len"], 0.16) * sr))
        n = end - s
        if n < 64:
            continue
        t = np.arange(n) / sr
        fb = float(hz(e["midi"])) * p["bass_oct"]
        d = e["kv"]
        lo = min(max(fb * 2.0 ** (-p["sub"] * d), 30.0), fb)
        hi = lo * (1.0 + p["hi_mul"] * (0.6 + 0.4 * d) * (0.8 + 0.4 * e["vel"]))
        tau = p["kick_tau"] * (1.3 - 0.6 * e["vel"])
        rate = lo + (hi - lo) * np.exp(-t / tau)
        lift = 1.0 - np.exp(-np.maximum(t - p["hold"] * (0.4 + 0.6 * d), 0.0) / p["lift_tau"])
        rate = rate * (1 - lift) + fb * lift
        idx, tm = pulse_times(rate, sr)
        if len(idx) == 0:
            continue
        tt = t[idx]
        b = e["brt"]
        # the formant is anchored in Hz by brightness, not by pitch, so a brighter mouth is a brighter kick whatever the note
        fm = np.clip(0.9 * rate[idx] + p["k0"] * (90.0 + 520.0 * b**1.2) * (0.45 + p["k1"] * 0.45 * np.exp(-tt / 0.09)), 90.0, 3600.0)
        wid = np.clip(p["duty"] * (0.8 + 0.5 * b) / rate[idx], 0.0008, 0.03)
        att = 1.0 - np.exp(-tt / 0.0016)
        env = att * (p["sus"] + (1.0 - p["sus"]) * np.exp(-tt / 0.08))
        tail = np.minimum(1.0, (n / sr - tt) / 0.012)
        amp = env * tail * float(vel_gain(e["vel"]))
        k = np.arange(len(idx))
        amp = amp * np.where(k % 2 == 0, 1.0, 0.82)  # a faint sub-harmonic ghost: every other pulse a little softer
        if sc.bar(s) >= p["mask_from"] and sc.rng("mask", s).random() < p["mask_prob"]:
            pat = p["masks"][int(sc.rng("maskpat", s).integers(0, len(p["masks"])))]
            step = (tt / (0.5 * sc.six)).astype(int) % len(pat)
            amp = amp * np.array(pat)[step]
        amp = amp * duck((s + tm) / sr, sn_t, p["duck"], p["duck_tau"])
        bag.add(LOW, (s + tm) / sr, amp, wid, fm, r2=p["r2"], a2=p["a2"], a3=p["a3"])
        # a second train an octave down, one cycle of a formant per pulse: the weight under the buzz
        rs = np.where(rate * 0.5 >= 30.0, rate * 0.5, rate)  # below ~30 Hz an octave down is subsonic mush (the 28 Hz high-pass eats it); stay at the rate instead
        idx2, tm2 = pulse_times(rs, sr)
        t2 = t[np.minimum(idx2, n - 1)]
        amp2 = p["sub_mix"] * (1.0 - np.exp(-t2 / 0.004)) * (p["sus"] + (1.0 - p["sus"]) * np.exp(-t2 / 0.14))
        amp2 = amp2 * np.minimum(1.0, (n / sr - t2) / 0.02) * float(vel_gain(e["vel"])) * duck((s + tm2) / sr, sn_t, 0.6 * p["duck"], p["duck_tau"])
        bag.add(LOW, (s + tm2) / sr, amp2, np.clip(1.0 / rs[np.minimum(idx2, n - 1)], 0.002, 0.04), rs[np.minimum(idx2, n - 1)] * 1.25, a2=0.25, r2=2.0)
    for k in kicks:  # the kick's click: the mouth's own transient, shrunk
        tb = mouth_table(bag, k, sr, 1500.0, 4.0)
        bag.add(ROLL, [k.sample / sr], 1.0 * float(vel_gain(k.vel)), 0.0016, 1100.0 + 3400.0 * k.bright, a2=0.5, tab=tb,
                tg=0.7 * p["roll_mouth"], tr=1.6)


def snare_voice(bag: Bag, sc: Score, rolls: dict) -> None:
    p, sr = sc.p, sc.sr
    sn = [h for h in sc.hits if h.role == "snare"]
    for h in sn:
        t0 = h.sample / sr
        v, b = float(vel_gain(h.vel)), h.bright
        ft = float(hz(sc.tone_midi(h, sc.snare_degree(h))))
        crossed = h.sample in rolls and rolls[h.sample][1]
        tb = mouth_table(bag, h, sr, 250.0, 10.0)
        # the attack: a wide pulsaret that carries the mouth's own snap
        bag.add(SNARE, [t0], 1.6 * v, 0.004, 1300.0 + 4400.0 * b, a2=0.6, r2=1.7, tab=tb, tg=1.1, tr=1.0, skew=0.5)
        d = 0.0 if crossed else float(np.clip(p["sn_dur"] * (1.0 + 0.4 * (1 - h.vel)), 0.06, 0.13))
        r0 = p["sn_r0"] * (0.8 + 0.5 * b)
        if d > 0:
            tau, rate = accel_times(d, r0, ft)
            tau, rate = tau[:-1], rate[:-1]  # the last pulse is the tone's first
            u = tau / d
            amp = v * (0.25 + 0.55 * u**1.3)
            fm = (2300.0 + 1500.0 * b) * (1 - u**0.8) + np.minimum(0.5 * rate + p["sn_k"] * (150.0 + 1300.0 * b**1.4), 2800.0) * u**0.8
            wid = np.clip(0.0035 * (1 - u) + p["sn_duty"] * (0.8 + 0.6 * b) / rate * u, 0.0015, 0.02)
            bag.add(SNARE, t0 + tau, amp, wid, fm, a2=0.5, a3=0.35, tab=tb, tg=0.5 * (1 - u) * p["hat_mouth"], tr=1.3)
        L = p["sn_tail"] * (0.7 + 0.6 * h.vel)  # the tone: the train has reached the pitch
        n = int(L * sr)
        rt = ft * (1.0 + 0.006 * np.exp(-np.arange(n) / sr / 0.02))
        idx, tmm = pulse_times(rt, sr)
        tt = idx / sr
        k = np.arange(len(idx))
        amp = 0.95 * v * np.exp(-tt / (L / 2.6)) * np.minimum(1.0, (L - tt) / 0.015) * (1 - 0.25 * (k % 2))
        wid = np.clip(p["sn_duty"] * (0.8 + 0.6 * b) / ft, 0.0006, 0.02)
        fm = np.minimum(0.5 * ft + p["sn_k"] * (150.0 + 1300.0 * b**1.4) * (1.0 - 0.3 * (1 - np.exp(-tt / 0.05))), 2800.0)
        bag.add(SNARE, t0 + d + tmm / sr, amp, wid, fm, a2=0.5, a3=0.4, r2=2.0)


def hat_voice(bag: Bag, sc: Score) -> None:
    p, sr = sc.p, sc.sr
    for h in [x for x in sc.hits if x.role == "hat"]:
        t0 = h.sample / sr
        v, b = float(vel_gain(h.vel)), h.bright
        npu = 1 + int(h.vel > 0.55) + int(h.dur > 0.2)
        tb = mouth_table(bag, h, sr, 2500.0, 6.0)
        base = p["hat_hi"] * (0.8 + 0.5 * b)
        wid0 = 0.0009 + 0.0026 * b  # width opened by brightness
        for j in range(npu):
            tj = t0 + j * (0.0028 + 0.0008 * j)
            f = min(base * p["hat_ratio"] ** j, 14000.0)
            bag.add(HAT, [tj], v * (0.9 - 0.25 * j), wid0 * (1 + 0.5 * j), f, a2=0.5, r2=1.9, skew=0.55,
                    tab=tb if j == 0 else None, tg=p["hat_mouth"] if j == 0 else 0.0, tr=2.2)
        # a tuned knock: a woody pulsaret on a chord tone, so even the hat belongs to the key
        kn = float(hz(sc.key.into(sc.key.step(sc.note_at(h.sample), 4), 76, 90)))
        bag.add(HAT, [t0 + 0.0005], p["hat_knock"] * v, 0.006, kn, a2=0.4, r2=1.5, skew=0.45)


def roll_voice(bag: Bag, sc: Score, rolls: dict) -> None:
    """Join A to B with a roll that accelerates and lands on B; some cross into a pitch and keep ringing."""
    p, sr = sc.p, sc.sr
    for bs_, (a, cross) in sorted(rolls.items()):
        b = next(h for h in sc.hits if h.sample == bs_)
        gap = (b.sample - a.sample) / sr
        ta = a.sample / sr + max(0.04, 0.35 * gap)
        d = b.sample / sr - ta
        if d < 0.08:
            continue
        v = float(vel_gain(b.vel))
        if cross:
            if b.role == "snare":
                m = sc.tone_midi(b, sc.snare_degree(b))
            else:
                m = sc.key.into(sc.note_at(b.sample) + 12, 48, 66)
            r1 = float(hz(m))
        else:
            r1 = p["roll_end"] * (0.8 + 0.5 * b.bright)
        r0 = p["roll_r0"] * (0.8 + 0.5 * (1 - b.bright))
        tau, rate = accel_times(d, r0, r1)
        u = tau / d
        tb = mouth_table(bag, b, sr, 800.0, 6.0)
        amp = v * (0.2 + 0.4 * u**1.6)
        fm = (2600.0 + 1200.0 * b.bright) * (1 - u**0.7) + np.clip(rate * 3.6, 500.0, 2400.0) * u**0.7
        wid = np.clip(0.0045 * (1 - u) + 0.8 / np.maximum(rate, 1.0) * u, 0.0012, 0.02)
        if cross:
            s = slice(0, -1)  # the last pulse is the tone's first
            bag.add(ROLL, ta + tau[s], amp[s], wid[s], fm[s], a2=0.5, a3=0.3, tab=tb, tg=p["roll_mouth"] * (1 - u[s]), tr=1.2)
            L = 0.16 + 0.1 * b.vel
            n = int(L * sr)
            rt = r1 * (1.0 - 0.02 * np.arange(n) / n)
            idx, tmm = pulse_times(rt, sr)
            tt = idx / sr
            a_ = 0.9 * v * np.exp(-tt / (L / 2.4)) * np.minimum(1.0, (L - tt) / 0.015)
            bag.add(ROLL, ta + d + tmm / sr, a_, float(np.clip(0.8 / r1, 0.0008, 0.02)), min(r1 * 3.4, 2400.0), a2=0.5, r2=2.0, a3=0.4)
        else:
            bag.add(ROLL, ta + tau, amp, wid, fm, a2=0.5, a3=0.3, tab=tb, tg=p["roll_mouth"] * (1 - u), tr=1.2)


# ------------------------------------------------------------------ the loop


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    sr = loop.sr
    sc = Score(loop, p, roll)
    bag = Bag()
    rolls = sc.plan_rolls()
    low_voice(bag, sc)
    snare_voice(bag, sc, rolls)
    hat_voice(bag, sc)
    roll_voice(bag, sc, rolls)
    n = loop.n + sr  # a second of tail; wrap folds it onto the start
    st = bag.render(n, sr)
    out = np.zeros(n)
    for i in range(N_ST):
        x = filt(st[i], "hp", 28.0, 0.7, sr)  # the windows are slightly asymmetric: no DC
        ref = np.percentile(np.abs(x[np.abs(x) > 1e-6]), 99.0) if np.any(np.abs(x) > 1e-6) else 1.0
        x = np.tanh((p["drive_low"] if i == LOW else DRIVE[i]) * 0.45 * x / ref)
        out += STREAM_GAIN[i] * (p["low_gain"] if i == LOW else 1.0) * x
    return out / (np.abs(out).max() + 1e-9) * 0.9


PALETTE = sketch.Palette(
    name="pulsar",
    blurb="Everything is a train of tiny pulses: drum rolls speed up into notes of the key, and the kick sweeps into a buzzing bass.",
    hits={},
    phrase=lambda c, p, rng, sr: np.zeros(len(c.f)),
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
