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
nothing is added except the rolls between hits. That is roll 1 ("asis"). A
reroll (params(rng) not None) picks one of two designed variants: "double"
(every hit kept, hats doubled, bass an octave up and chopped into 16ths from
bar 1, a quiet tuned tick every 3 sixteenths against the founder's 4, rolls
everywhere, bright inharmonic partials) or "half" (backbeat moved to beat 3,
fills and hats thinned, wide low pulsarets, a deeper kick), then jitters
within it. The kick's pitch and formant both land on the bass note inside
about 100 ms and the bass is then a steady pulse train. Snare tones carry a
wandering formant, inharmonic partials and a noise burst per pulse. Per-voice drive (tanh) is
the only mangle; no bus effects. The hat pulsarets are narrow and a little
aliased on purpose (no oversampling).
"""

from __future__ import annotations

import copy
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


BASE = dict(
    variant="asis",  # how the founder's pattern is played: asis | half | double
    sub=1.0,  # kick drop target, octaves below the bass note
    hi_mul=2.0,  # kick sweep start above the target, scaled by velocity
    kick_tau=0.02, hold=0.03, lift_tau=0.022,  # the thud: fall, then lift onto the note, all inside ~100 ms
    f_tau=0.024,  # the formant's own sweep lands in the same ~100 ms, then the bass pulse train sits still
    k0=1.35, k1=2.6, duty=0.78, a2=0.45, a3=0.55, r2=2.41,
    duck=0.92, duck_tau=0.055, sus=0.1, hold_len=1.0, sub_mix=0.8, mask_from=4, mask_prob=0.65,
    masks=((1, 1, 1, 1), (1, 0, 1, 1), (1, 1, 0, 1), (1, 0, 1, 0), (1, 1, 1, 0)), mask_div=0.5,
    sn_deg=(2, 4), sn_walk=(2, 4, 6, 7, 4, 2), sn_dur=0.095, sn_r0=16.0, sn_tail=0.13,
    sn_k=1.4, sn_duty=0.55, sn_noise=0.9, sn_r2=2.7, sn_r3=4.3, sn_jit=0.07,
    hat_hi=5200.0, hat_ratio=1.47, hat_knock=0.35, hat_mouth=1.0, hat_extra=0,
    roll_a=0.3, roll_b=0.6, cross_b=0.8, roll_r0=9.0, roll_end=36.0, roll_mouth=0.8,
    drive_low=2.2, bass_oct=1.0, low_gain=1.0, sn_gain=1.3, tone_lo=52, ghosts=0.0, ghost_step=3,
)

# Designed variants: what the pattern does, and how the pulsarets are made.
VARIANTS = dict(
    # backbeat on beat 3, one snare per bar plus thinned fills, long held bass, wide low pulsarets, vowel-like partials
    half=dict(
        variant="half", sub=1.5, duty=1.0, r2=1.59, a2=0.6, a3=0.35, k0=1.0, k1=2.6, sub_mix=0.8, hold_len=0.7, sus=0.06, low_gain=0.8, sn_gain=1.7,
        sn_deg=(4, 7), sn_dur=0.16, sn_r0=10.0, sn_tail=0.2, sn_k=1.0, sn_duty=0.7, sn_noise=1.0, sn_r2=1.9, sn_r3=3.3,
        hat_ratio=1.83, hat_hi=4300.0, hat_knock=0.5, roll_a=0.2, roll_b=0.45, roll_r0=6.0, roll_end=22.0,
        mask_div=1.0, mask_prob=0.5, drive_low=2.7, tone_lo=45, duck=0.96,
    ),
    # every hit kept, hats doubled, bass chopped into 16ths from bar 1, a 3-against-4 tuned tick, rolls everywhere, bright metal partials
    double=dict(
        variant="double", sub=1.5, duty=0.4, r2=3.76, a2=0.55, a3=0.5, k0=2.1, k1=3.6, sub_mix=0.9, bass_oct=2.0, mask_from=0,
        mask_prob=0.85, mask_div=0.25, masks=((1, 1, 1, 0), (1, 0, 1, 1), (1, 1, 0, 1), (1, 0, 1, 0), (0, 1, 1, 1)),
        sn_deg=(5, 7), sn_walk=(5, 7, 9, 6, 7, 4), sn_dur=0.07, sn_r0=20.0, sn_tail=0.09, sn_k=1.8, sn_duty=0.4,
        sn_noise=1.2, sn_r2=3.1, sn_r3=5.2, hat_hi=6400.0, hat_ratio=1.31, hat_extra=2, hat_knock=0.2,
        roll_a=0.75, roll_b=0.9, cross_b=0.9, roll_r0=12.0, roll_end=50.0, drive_low=2.4, ghosts=0.45, ghost_step=3,
        duck=0.9, tone_lo=57, sn_gain=1.45, sus=0.09,
    ),
)


def params(rng) -> dict:
    d = dict(BASE)
    if rng is None:
        return d
    name = ("double", "half")[int(rng.integers(0, 2))]
    d.update(VARIANTS[name])
    u = rng.uniform
    d["sub"] = float(d["sub"] * u(0.85, 1.15))
    d["hi_mul"] = u(1.4, 3.0)
    d["kick_tau"] = u(0.016, 0.028)
    d["hold"] = u(0.02, 0.04)
    d["lift_tau"] = u(0.018, 0.028)
    d["f_tau"] = u(0.018, 0.03)
    d["k0"] = d["k0"] * u(0.8, 1.25)
    d["duty"] = float(np.clip(d["duty"] * u(0.85, 1.15), 0.4, 1.05))
    d["a2"] = float(np.clip(d["a2"] * u(0.8, 1.25), 0.2, 0.8))
    d["a3"] = float(np.clip(d["a3"] * u(0.8, 1.25), 0.2, 0.8))
    d["r2"] = d["r2"] * u(0.96, 1.04)
    d["sus"] = d["sus"] * u(0.8, 1.3)
    d["duck_tau"] = u(0.035, 0.08)
    d["sub_mix"] = d["sub_mix"] * u(0.85, 1.2)
    d["masks"] = tuple(tuple(int(v) for v in rng.integers(0, 2, 4)) for _ in range(5)) if rng.random() < 0.5 else d["masks"]
    d["masks"] = tuple(m if sum(m) >= 2 else (1, 1, 1, 0) for m in d["masks"])
    d["sn_walk"] = tuple(int(v) for v in rng.choice([2, 4, 5, 6, 7, 9], 6))
    d["sn_dur"] = d["sn_dur"] * u(0.85, 1.2)
    d["sn_r0"] = d["sn_r0"] * u(0.8, 1.25)
    d["sn_tail"] = d["sn_tail"] * u(0.85, 1.2)
    d["sn_k"] = d["sn_k"] * u(0.85, 1.2)
    d["sn_duty"] = d["sn_duty"] * u(0.85, 1.2)
    d["hat_hi"] = d["hat_hi"] * u(0.85, 1.15)
    d["hat_ratio"] = float(rng.choice([d["hat_ratio"], 1.47, 2.09]))
    d["roll_end"] = d["roll_end"] * u(0.8, 1.25)
    d["drive_low"] = d["drive_low"] * u(0.85, 1.15)
    d["low_gain"] = d["low_gain"] * u(0.9, 1.15)
    d["ghost_step"] = int(rng.choice([3, 3, 5]))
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
        self.six = loop.sixteenth
        self.bars = max(2, int(round(loop.n / (16 * self.six * self.sr))))  # 4, 6 or 8; what the loop version calls "bars 5-8" is the second half
        self.half = self.bars // 2
        self.mask_from = int(round(p["mask_from"] * self.bars / 8))
        self.hits = self.shape(sorted(loop.hits, key=lambda h: h.sample))
        self.sn_idx = {h.sample: i for i, h in enumerate(x for x in self.hits if x.role == "snare")}

    def shape(self, hits):
        """The relationship to the performance. asis and double keep every hit; half-time moves the backbeat to beat 3 and thins the rest."""
        if self.p["variant"] != "half":
            return hits
        out = []
        for h in hits:
            s = h.slot % 16
            if h.slot == self.half * 16:
                out.append(h)
            elif h.role == "snare":
                if s == 12:
                    h2 = copy.copy(h)
                    h2.sample = h.sample - int(round(4 * self.six * self.sr))
                    h2.slot = h.slot - 4
                    out.append(h2)
                elif s != 4 and self.rng("hs", h.sample).random() < 0.4:
                    out.append(h)
            elif h.role == "kick":
                if s not in (8, 9):
                    out.append(h)
            elif h.role == "hat":
                if s % 8 in (6, 7):
                    out.append(h)
            else:
                out.append(h)
        return out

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
        if self.bar(h.sample) >= self.half:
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
            late = self.bar(b.sample) >= self.half
            r = self.rng("roll", b.sample)
            pr = (p["roll_b"] if late else p["roll_a"]) * (0.6 if b.role == "hat" else 1.0)
            go = r.random() < pr
            cross = late and b.role in ("snare", "kick") and r.random() < p["cross_b"]
            if b.slot == self.half * 16:
                go, cross = True, True  # the riser into the second half
            if go:
                out[b.sample] = (a, cross)
        return out


# ------------------------------------------------------------------ voices

NG, NL = 8, 1200


def noise_tabs(bag: Bag, sc: Score) -> list:
    """Eight short bursts of filtered noise, made here (no recorded audio): pulsarets that read different ones sound different."""
    out = []
    for g in range(NG):
        key = 900000 + g
        if key not in bag.tab_at:
            x = sc.rng("noise", g).standard_normal(NL)
            x = filt(x, "hp", 700.0, 0.7, sc.sr)
            x = x / (np.abs(x).max() + 1e-9) * np.hanning(2 * NL)[NL:] ** 0.5
            bag.table(key, x)
        out.append(bag.tab_at[key])
    return out


def add_n(bag: Bag, sc: Score, st, t, amp, wid, fm, tg, tr=1.0, **kw) -> None:
    """bag.add with a noise burst per pulsaret, a different one for neighbouring pulses."""
    t = np.atleast_1d(np.asarray(t, float))
    tabs = noise_tabs(bag, sc)
    g = np.arange(t.size) % NG
    for i in range(NG):
        sel = g == i
        if not sel.any():
            continue

        def sl(v):
            return v[sel] if np.ndim(v) > 0 else v

        bag.add(st, t[sel], sl(amp), sl(wid), sl(fm), tab=tabs[i], tg=sl(tg), tr=tr, **{k: sl(v) for k, v in kw.items()})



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
        fm = np.clip(0.9 * rate[idx] + p["k0"] * (90.0 + 520.0 * b**1.2) * (0.45 + p["k1"] * 0.45 * np.exp(-tt / p["f_tau"])), 90.0, 3600.0)
        wid = np.clip(p["duty"] * (0.8 + 0.5 * b) / rate[idx], 0.0008, 0.03)
        att = 1.0 - np.exp(-tt / 0.0016)
        env = att * (p["sus"] + (1.0 - p["sus"]) * np.exp(-tt / 0.08))
        tail = np.minimum(1.0, (n / sr - tt) / 0.012)
        amp = env * tail * float(vel_gain(e["vel"]))
        k = np.arange(len(idx))
        amp = amp * np.where(k % 2 == 0, 1.0, 0.82)  # a faint sub-harmonic ghost: every other pulse a little softer
        if sc.bar(s) >= sc.mask_from and sc.rng("mask", s).random() < p["mask_prob"]:
            pat = p["masks"][int(sc.rng("maskpat", s).integers(0, len(p["masks"])))]
            step = (tt / (p["mask_div"] * sc.six)).astype(int) % len(pat)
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
            bag.add(SNARE, t0 + tau, amp, wid, fm, r2=p["sn_r2"], a2=0.5, r3=p["sn_r3"], a3=0.35, tab=tb, tg=0.5 * (1 - u) * p["hat_mouth"], tr=1.3)
        L = p["sn_tail"] * (0.7 + 0.6 * h.vel)  # the tone: the train has reached the pitch
        n = int(L * sr)
        rt = ft * (1.0 + 0.006 * np.exp(-np.arange(n) / sr / 0.02))
        idx, tmm = pulse_times(rt, sr)
        tt = idx / sr
        k = np.arange(len(idx))
        amp = 0.95 * v * np.exp(-tt / (L / 2.6)) * np.minimum(1.0, (L - tt) / 0.015) * (1 - 0.25 * (k % 2))
        wid = np.clip(p["sn_duty"] * (0.8 + 0.6 * b) / ft, 0.0006, 0.02)
        fm = np.minimum(0.5 * ft + p["sn_k"] * (150.0 + 1300.0 * b**1.4) * (1.0 - 0.3 * (1 - np.exp(-tt / 0.05))), 2800.0)
        jr = sc.rng("snj", h.sample)  # a formant that wanders and a noise burst per pulse: a snare's body, not a ping
        fm = fm * (1.0 + p["sn_jit"] * jr.standard_normal(len(idx)))
        amp = amp * (1.0 + 0.15 * jr.standard_normal(len(idx)))
        add_n(bag, sc, SNARE, t0 + d + tmm / sr, amp, wid, fm, p["sn_noise"] * (0.5 + 0.5 * np.exp(-tt / (L / 3.0))), tr=1.0,
              a2=0.6, r2=p["sn_r2"], a3=0.5, r3=p["sn_r3"])


def hat_voice(bag: Bag, sc: Score) -> None:
    p, sr = sc.p, sc.sr
    for h in [x for x in sc.hits if x.role == "hat"]:
        t0 = h.sample / sr
        v, b = float(vel_gain(h.vel)), h.bright
        npu = 1 + int(h.vel > 0.55) + int(h.dur > 0.2) + p["hat_extra"]
        tb = mouth_table(bag, h, sr, 2500.0, 6.0)
        base = p["hat_hi"] * (0.8 + 0.5 * b)
        wid0 = 0.0009 + 0.0026 * b  # width opened by brightness
        for j in range(npu):
            tj = t0 + j * (0.0028 + 0.0008 * j)
            f = min(base * p["hat_ratio"] ** (j % 4) * (1.0 + 0.04 * j * (p["hat_extra"] > 0)), 14000.0)
            bag.add(HAT, [tj], v * max(0.9 - 0.25 * j, 0.12), wid0 * (1 + 0.5 * j), f, a2=0.5, r2=1.9, skew=0.55,
                    tab=tb if j == 0 else None, tg=p["hat_mouth"] if j == 0 else 0.0, tr=2.2)
        # a tuned knock: a woody pulsaret on a chord tone, so even the hat belongs to the key
        kn = float(hz(sc.key.into(sc.key.step(sc.note_at(h.sample), 4), 76, 90)))
        bag.add(HAT, [t0 + 0.0005], p["hat_knock"] * v, 0.006, kn, a2=0.4, r2=1.5, skew=0.45)


def ghost_voice(bag: Bag, sc: Score) -> None:
    """Polymeter: a quiet tuned tick every `ghost_step` sixteenths across the bars, a grid that slides against the founder's four."""
    p, sr = sc.p, sc.sr
    if p["ghosts"] <= 0:
        return
    ht = np.array([h.sample for h in sc.hits])
    k = 0
    while True:
        smp = int(round(k * p["ghost_step"] * sc.six * sr))
        if smp >= sc.loop.n - int(0.1 * sr):
            break
        r = sc.rng("ghost", k)
        k += 1
        if r.random() > 0.8 or (len(ht) and np.abs(ht - smp).min() < 0.035 * sr) or sc.bar(smp) < 1:
            continue
        deg = (0, 2, 4, 5, 6)[int(r.integers(0, 5))]
        f = float(hz(sc.key.into(sc.key.step(sc.note_at(smp), deg), 62, 80)))
        a = p["ghosts"] * (0.5 + 0.5 * r.random())
        n = 2 + int(r.integers(0, 3))
        t = smp / sr + np.arange(n) * (1.0 / (f * 0.5))
        add_n(bag, sc, ROLL, t, a * 0.7 ** np.arange(n), 0.7 / f * 2, f * 2.0, 0.5, tr=1.4, a2=0.5, r2=p["sn_r2"], a3=0.3, r3=p["sn_r3"])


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
    ghost_voice(bag, sc)
    n = loop.n + sr  # a second of tail, returned past loop.n for the harness to ring into the next section
    st = bag.render(n, sr)
    out = np.zeros(n)
    for i in range(N_ST):
        x = filt(st[i], "hp", 28.0, 0.7, sr)  # the windows are slightly asymmetric: no DC
        ref = np.percentile(np.abs(x[np.abs(x) > 1e-6]), 99.0) if np.any(np.abs(x) > 1e-6) else 1.0
        x = np.tanh((p["drive_low"] if i == LOW else DRIVE[i]) * 0.45 * x / ref)
        out += STREAM_GAIN[i] * (p["low_gain"] if i == LOW else p["sn_gain"] if i == SNARE else 1.0) * x
    return out / (np.abs(out).max() + 1e-9) * 0.9


# ------------------------------------------------------------------ the abstract sections
#
# Hum, whistle and noise sections are the same pulsar world with the beat taken out. The founder's notes
# and level steer trains: a lead whose rate is the sung pitch (synthesised; the founder's audio is not
# played or used as an exciter here, only the notes, contour and level), which falls through the 20 Hz boundary into slow ticks at
# phrase ends and climbs back into pitch before the next note; a sub-octave train under it; a pad of slow
# trains on the chord the notes imply. Whistle adds high glints that roll into the whistled notes. Noise
# is the founder's hits as gated, stochastically masked trains tuned to a chord walk, over a Poisson
# swarm of pulsarets that thickens and thins with the founder's own level.

FS = 200  # control frames per second, the take's grid
S_LOW, S_LEAD, S_HIGH, S_PAD = 0, 1, 2, 3
S_GAIN = (0.8, 1.0, 0.7, 0.24)
S_DRIVE = (1.5, 1.2, 1.8, 1.0)
S_LP = (3500.0, 4500.0, 10000.0, 3000.0)  # per-voice tone: each voice's own top end, so no voice carries sparse partials into the 8 kHz range
TAIL_SEC = 4.0


class Sec:
    """What Score is to a loop: a deterministic rng per tag, the key and the rate, for the shared helpers."""

    def __init__(self, sec, form, p, roll):
        self.sec, self.form, self.p, self.roll, self.sr = sec, form, p, roll, form.sr
        self.key = Key(form.key)
        self.n_tot = sec.n + int(TAIL_SEC * self.sr)
        self.nf = int(self.n_tot / self.sr * FS) + 2

    def rng(self, tag: str, a: int = 0, b: int = 0):
        return np.random.default_rng([self.roll, zlib.crc32(tag.encode()), int(a), int(b)])


def smooth(x: np.ndarray, tau_up: float, tau_down: float | None = None) -> np.ndarray:
    """One-pole smoothing on the control grid, with separate rise and fall times (seconds)."""
    tau_down = tau_up if tau_down is None else tau_down
    out = np.empty(len(x))
    y = float(x[0])
    ku, kd = 1.0 - np.exp(-1.0 / (FS * max(tau_up, 1e-3))), 1.0 - np.exp(-1.0 / (FS * max(tau_down, 1e-3)))
    for i, v in enumerate(x):
        y += (ku if v > y else kd) * (v - y)
        out[i] = y
    return out


def smooth_back(x: np.ndarray, tau_up: float, tau_down: float | None = None) -> np.ndarray:
    return smooth(x[::-1], tau_up, tau_down)[::-1]


def level_curve(sc: Sec) -> np.ndarray:
    """The founder's level above the floor, 0..1 per frame, smoothed, padded with silence past the section."""
    lv = np.zeros(sc.nf)
    x = np.clip(np.asarray(sc.sec.level, float) / 42.0, 0.0, 1.0)[: sc.nf]
    lv[: len(x)] = x
    return smooth(lv, 0.10, 0.25)


def at_frames(x: np.ndarray, t_samples: np.ndarray, sr: int) -> np.ndarray:
    return np.interp(t_samples / sr * FS, np.arange(len(x)), x)


def phrase_curves(sc: Sec, shift_to: float, fold=(40.0, 80.0), breath=0.22):
    """Per-frame: lead pitch (fractional MIDI, shifted by whole octaves into the lead's register), activity 0..1 (1 inside a phrase,
    falling to 0 in gaps, rising again before the next note), the note's brightness, and an accent that blooms at note starts."""
    sec, sr = sc.sec, sc.sr
    nf = sc.nf
    notes = [n for n in sec.notes]
    pitch = np.full(nf, np.nan)
    brt = np.zeros(nf)
    acc = np.zeros(nf)
    if not notes:
        return pitch, np.zeros(nf), brt, acc, 0.0
    med = float(np.median([n.pitch for n in notes]))
    notes = [n for n in notes if abs(n.pitch - med) <= 13.0 or n.vel > 0.5]
    shift = 12.0 * np.round((shift_to - med) / 12.0)
    cont = np.asarray(sec.contour, float)
    for n in notes:
        a, b = int(n.start / sr * FS), max(int(n.start / sr * FS) + 1, int(n.end / sr * FS))
        b = min(b, nf)
        sung = np.full(b - a, n.pitch)
        c = cont[a:b] if a < len(cont) else np.full(0, np.nan)
        c = np.pad(c[: b - a], (0, max(0, b - a - len(c))), constant_values=np.nan)
        use = np.isfinite(c) & (np.abs(c - n.pitch) < 1.5)
        sung = np.where(use, c, sung)
        pitch[a:b] = n.midi + 0.2 * (sung - n.midi) + shift  # 80% on the key-snapped note, 20% the founder's own wobble
        brt[a:b] = n.brt
    p = np.clip(pitch, -1, 1e9)
    for _ in range(2):  # fold stray octaves into the register
        p = np.where(p > fold[1], p - 12, p)
        p = np.where(p < fold[0], p + 12, p)
    pitch = np.where(np.isfinite(pitch), p, np.nan)
    active = np.isfinite(pitch)
    idx = np.arange(nf)
    # close breaths shorter than 0.22 s; longer gaps are phrase ends
    runs, i = [], 0
    while i < nf:
        if not active[i]:
            j = i
            while j < nf and not active[j]:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    phrase = active.copy()
    for a, b in runs:
        if a > 0 and b < nf and (b - a) < breath * FS:
            phrase[a:b] = True
    good = np.isfinite(pitch)
    pf = np.interp(idx, idx[good], pitch[good])  # holds the ends, bridges gaps
    pf = np.convolve(np.pad(pf, 6, mode="edge"), np.ones(13) / 13.0, "valid")  # ~65 ms portamento: notes slur into each other
    a_f = smooth(phrase.astype(float), 0.10, 0.16)
    adv = np.r_[phrase[int(0.12 * FS) :], np.zeros(int(0.12 * FS), bool)]  # rise ahead of the note
    a_r = smooth(adv.astype(float), 0.05, 0.12)
    a = np.maximum(a_f, a_r)
    # accents at note starts that follow a pause
    for n in notes:
        s = int(n.start / sr * FS)
        if s <= 0 or s >= nf:
            continue
        before = active[max(0, s - 12) : s]
        if before.size and before.mean() > 0.5:
            continue
        k = np.arange(nf - s)
        acc[s:] = np.maximum(acc[s:], (0.3 + 0.4 * n.vel) * np.exp(-k / FS / 0.09))
    return pf, a, brt, acc, shift


def lead_voice(bag: Bag, sc: Sec, shift_to: float, kind: str) -> tuple:
    """The melodic train. Returns the lead's per-frame pitch, activity and the last pulse's time, for the voices that follow it."""
    p, sr, sec = sc.p, sc.sr, sc.sec
    pf, act, brt, acc, shift = phrase_curves(sc, shift_to, breath=0.6 if kind == 'whistle' else 0.45)
    if not sec.notes:
        return pf, act, brt, shift
    lv = level_curve(sc)
    r = sc.rng("lead")
    slow = 3.5 + 3.0 * r.random()  # where a phrase end comes to rest: pulses a few times a second
    fpitch = hz(pf)
    # gaps longer than a second go quiet instead of ticking on
    quiet = smooth(np.clip(act, 0, 1), 0.2, 0.9)
    f_s = np.interp(np.arange(sc.n_tot) / sr * FS, np.arange(sc.nf), np.log(fpitch))
    a_s = np.interp(np.arange(sc.n_tot) / sr * FS, np.arange(sc.nf), act)
    rate = np.exp(a_s * f_s + (1.0 - a_s) * np.log(slow))
    idx, tm = pulse_times(rate, sr)
    if len(idx) == 0:
        return pf, act, brt, shift
    tt = tm / sr
    fa = lambda x: at_frames(x, tm, sr)  # noqa: E731
    lvp, actp, accp, brp = fa(lv), fa(act), fa(acc), fa(brt)
    fp = fa(fpitch)
    gate = 0.12 + 0.88 * actp
    amp = gate * (0.05 + 0.95 * lvp**(2.2 if kind == 'whistle' else 1.7)) * (1.0 + 0.6 * accp) * fa(quiet) ** 0.5
    amp = amp * (1.0 - np.exp(-tt / 0.03)) * np.where(tm > sc.n_tot - 0.05 * sr, 0.0, 1.0)
    h = 1.1 + 2.6 * lvp + 1.5 * brp + 0.8 * accp
    fm = np.clip(fp * h * (0.55 + 0.45 * actp), 260.0, 2700.0)
    duty = float(np.clip(p["duty"], 0.55, 1.0))
    wid = np.clip(duty * (0.8 + 0.5 * np.clip(lvp, 0, 1)) / rate[np.minimum(idx, len(rate) - 1)], 0.0008, 0.03)
    k = np.arange(len(idx))
    amp = amp * np.where(k % 2 == 0, 1.0, 0.9)
    bag.add(S_LEAD, tt, amp, wid, fm, r2=p["r2"], a2=0.4 * p["a2"] / 0.45, r3=0.5, a3=0.35)
    # the sub train an octave under, the weight of the beat's own low voice
    rs = np.where(rate * 0.5 >= 30.0, rate * 0.5, rate)
    idx2, tm2 = pulse_times(rs, sr)
    if len(idx2):
        a2s = at_frames(act, tm2, sr)
        l2 = at_frames(lv, tm2, sr)
        amp2 = 1.3 * a2s**1.5 * (0.2 + 0.8 * l2) * (1.0 - np.exp(-tm2 / sr / 0.05))
        rr = rs[np.minimum(idx2, len(rs) - 1)]
        bag.add(S_LOW, tm2 / sr, amp2, np.clip(1.0 / rr, 0.002, 0.04), np.maximum(rr * 1.25, 60.0) * (1.0 + 1.5 * l2), a2=0.25, r2=2.0)
    return pf, act, brt, shift


def chords_for(sc: Sec, block_s: float, progression=None) -> list:
    """(t0, t1, [midi...]) per block: the diatonic seventh chord on the section's most-sung pitch class in the block."""
    sr, sec, key = sc.sr, sc.sec, sc.key
    scale = sorted(key.scale)
    blocks = []
    nb = max(1, int(round(sec.n / sr / block_s)))
    edges = np.linspace(0, sec.n, nb + 1)
    for b in range(nb):
        t0, t1 = edges[b], edges[b + 1]
        w = np.zeros(12)
        for n in sec.notes:
            ov = max(0.0, min(n.end, t1) - max(n.start, t0))
            if ov > 0:
                w[n.midi % 12] += ov * (0.3 + n.vel)
        rel = [(pc - key.root) % 12 for pc in range(12)]
        for pc in range(12):
            if rel[pc] not in scale:
                w[pc] = 0.0
        if progression is not None:
            root_pc = (key.root + progression[b % len(progression)]) % 12
        elif w.sum() <= 0:
            root_pc = key.root
        else:
            root_pc = int(np.argmax(w))
        i = scale.index((root_pc - key.root) % 12)
        deg = lambda k: (key.root + scale[(i + k) % 7]) % 12  # noqa: E731
        root = key.into(root_pc, 45, 56)
        fifth = key.into(deg(4), root + 5, root + 11)
        third = key.into(deg(2), 57, 68)
        seventh = key.into(deg(6), 64, 75)
        blocks.append((t0, t1, [root, fifth, third, seventh]))
    return blocks


def pad_voice(bag: Bag, sc: Sec, blocks: list, gains=(1.0, 0.28, 0.16, 0.1), attack=0.9, release=1.8) -> None:
    """The harmony: a slow train per chord tone (a tonic drone and its fifth, a third and a seventh above), each a pulsaret tone with its own wandering formant."""
    p, sr = sc.p, sc.sr
    lv = smooth(level_curve(sc), 0.6, 0.6)
    tones = {}
    for t0, t1, ms in blocks:
        for j, m in enumerate(ms):
            tones.setdefault((j, m), []).append((t0 / sr, t1 / sr))
    for (j, m), spans in sorted(tones.items()):
        mask = np.zeros(sc.nf)
        for a, b in spans:
            mask[int(a * FS) : int(b * FS)] = 1.0
        mask[-1] = 0.0
        env = smooth(mask, attack, release)
        r = sc.rng("pad", m, j)
        f0 = float(hz(m))
        ph = r.random() * 6.283
        lfo = r.uniform(0.07, 0.17)
        n = sc.n_tot
        tsec = np.arange(n) / sr
        det = 1.0 + 0.0025 * np.sin(6.283 * lfo * tsec + ph)
        rate = f0 * det
        idx, tm = pulse_times(rate, sr)
        if not len(idx):
            continue
        tt = tm / sr
        e = at_frames(env, tm, sr)
        if e.max() < 1e-3:
            continue
        lvp = at_frames(lv, tm, sr)
        h = (2.2 + 4.0 * lvp) * (1.0 + 0.3 * np.sin(6.283 * (lfo * 0.7) * tt + 2.0 * ph)) * (1.2 if j >= 2 else 1.0)
        fm = np.clip(f0 * h, 160.0, 1800.0)
        wid = np.clip(0.95 / rate[np.minimum(idx, n - 1)], 0.001, 0.03)
        amp = gains[j] * e * (0.2 + 0.8 * lvp**1.3) * np.where(tm > n - 0.05 * sr, 0.0, 1.0)
        bag.add(S_PAD, tt, amp, wid, fm, r2=p["r2"] * (1.0 + 0.02 * j), a2=0.3, r3=0.5, a3=0.4 + 0.1 * (j == 0), ph=ph)


def thud_hits(bag: Bag, sc: Sec, blocks: list, hits=None) -> None:
    """The few hits the founder made: a kick as the beat's rate drop onto the chord root, with the mouth's own click, a snare or hat as a tuned ping."""
    p, sr = sc.p, sc.sr
    for h in sorted(hits if hits is not None else sc.sec.hits, key=lambda x: x.sample):
        t0 = h.sample / sr
        chord = next((c for c in blocks if c[0] <= h.sample < c[1]), blocks[-1])[2]
        v = float(vel_gain(h.vel))
        tb = mouth_table(bag, h, sr, 1500.0 if h.role == "kick" else 2200.0, 4.0)
        if h.role == "kick":
            fb = float(hz(chord[0] + 12))
            lo = max(fb * 0.5, 36.0)
            n = int(0.45 * sr)
            t = np.arange(n) / sr
            rate = lo + lo * 2.2 * np.exp(-t / 0.022)
            lift = 1.0 - np.exp(-np.maximum(t - 0.03, 0.0) / 0.06)
            rate = rate * (1 - lift) + fb * lift
            idx, tm = pulse_times(rate, sr)
            tt = t[idx]
            amp = (1.0 - np.exp(-tt / 0.0016)) * (0.1 + 0.9 * np.exp(-tt / 0.12)) * np.minimum(1.0, (0.45 - tt) / 0.05) * v * 1.3
            fm = np.clip(0.9 * rate[idx] + 700.0 * (0.4 + 1.4 * np.exp(-tt / 0.03)), 90, 3000)
            bag.add(S_LOW, t0 + tm / sr, amp, np.clip(0.8 / rate[idx], 0.0008, 0.03), fm, r2=p["r2"], a2=p["a2"], a3=p["a3"])
            bag.add(S_HIGH, [t0], 0.8 * v, 0.0016, 1100.0 + 3400.0 * h.bright, a2=0.5, tab=tb, tg=0.8, tr=1.6)
        else:
            f = float(hz(key_into(sc.key, chord[1] + 12, 60, 84))) if h.role == "snare" else float(hz(key_into(sc.key, chord[2] + 12, 72, 90)))
            tau, rate = accel_times(0.09, 18.0, f)
            tau, rate = tau[:-1], rate[:-1]
            u = tau / 0.09
            bag.add(S_HIGH, t0 + tau, v * (0.25 + 0.6 * u**1.3), np.clip(0.0035 * (1 - u) + 0.6 / rate * u, 0.0012, 0.02),
                    (2300.0 + 1200.0 * h.bright) * (1 - u**0.8) + np.minimum(rate * 2.5, 2600.0) * u**0.8, a2=0.5, tab=tb, tg=0.5 * (1 - u), tr=1.3)
            L = 0.3
            rt = np.full(int(L * sr), f)
            idx, tm = pulse_times(rt, sr)
            tt = idx / sr
            bag.add(S_HIGH, t0 + 0.09 + tm / sr, 0.8 * v * np.exp(-tt / 0.1) * np.minimum(1.0, (L - tt) / 0.02),
                    np.clip(0.8 / f, 0.0006, 0.02), np.minimum(f * 3.0, 3800.0), a2=0.4, r2=1.5)


def key_into(key: Key, m: float, lo: int, hi: int) -> int:
    return key.into(m, lo, hi)


def glints(bag: Bag, sc: Sec, pf, shift) -> None:
    """Whistle: a short accelerating roll of high, narrow pulsarets into each whistled note that starts after a pause or is long."""
    sr, sec = sc.sr, sc.sec
    last = -1.0
    for n in sorted(sec.notes, key=lambda x: x.start):
        t0 = n.start / sr
        if t0 - last < 0.55 or (n.end - n.start) / sr < 0.2:
            continue
        last = t0
        r = sc.rng("glint", n.start)
        f = float(hz(n.midi))  # the whistled pitch itself
        cnt = 3 + int(r.integers(0, 3))
        gaps = np.geomspace(0.022, 0.006, cnt)
        t = t0 - gaps.sum() + np.concatenate([[0.0], np.cumsum(gaps[:-1])])
        t = np.maximum(t, 0.0)
        u = np.linspace(0, 1, cnt)
        fm = np.clip(f * (4.0 + 1.5 * r.random()), 2500.0, 4300.0) * (0.85 + 0.2 * u)
        bag.add(S_HIGH, t, n.vel * (0.25 + 0.7 * u) * 1.8, 0.0006 + 0.0008 * (1 - u), fm, a2=0.3, r2=1.5, skew=0.55)
        # and a bell on the note itself: a ringing pulsaret train at half the whistled pitch's rate (an octave below), formant at twice it
        L = min(1.6, (n.end - n.start) / sr + 0.5)
        rt = np.full(int(L * sr), min(f * 0.5, 600.0))
        idx, tm = pulse_times(rt, sr)
        tt = idx / sr
        bag.add(S_HIGH, t0 + tm / sr, 0.7 * n.vel * np.exp(-tt / (L / 3.0)) * np.minimum(1.0, (L - tt) / 0.05), 0.8 / rt[0], min(f * 2.0, 2400.0), a2=0.25, r2=2.41)


def finish(bag: Bag, sc: Sec, gain=S_GAIN, fade_in: float = 0.03) -> np.ndarray:
    st = bag.render(sc.n_tot, sc.sr)
    out = np.zeros(sc.n_tot)
    for i in range(N_ST):
        x = filt(st[i], "hp", 28.0, 0.7, sc.sr)
        a = np.abs(x)
        ref = np.percentile(a[a > 1e-6], 99.0) if np.any(a > 1e-6) else 1.0
        y = np.tanh(S_DRIVE[i] * 0.45 * x / ref)
        out += gain[i] * filt(filt(y, 'lp', S_LP[i], 0.7, sc.sr), 'lp', S_LP[i], 0.7, sc.sr)
    t = (np.arange(sc.n_tot) - sc.sec.n) / sc.sr  # the section hands over: a swell down to about -10 dB by its end, then a ring that dies away
    out *= np.where(t < -1.5, 1.0, np.where(t < 0, 0.32 + 0.68 * np.cos(0.5 * np.pi * (t + 1.5) / 1.5) ** 2, 0.32 * np.exp(-t / 1.1)))
    k = int(fade_in * sc.sr)
    out[:k] *= np.sin(np.linspace(0, np.pi / 2, k)) ** 2
    return out / (np.abs(out).max() + 1e-9) * 0.9


def hum_section(sc: Sec, kind: str) -> np.ndarray:
    bag = Bag()
    bar_s = 16 * sc.form.sixteenth
    shift_to = 60.0 if kind == "hum" else 62.0
    pf, act, brt, shift = lead_voice(bag, sc, shift_to, kind)
    blocks = chords_for(sc, bar_s * (2 if sc.sec.bars >= 6 else 1))
    blocks = [(a, b, ms) for a, b, ms in blocks]
    pad_voice(bag, sc, blocks, attack=1.0, release=2.0)
    thud_hits(bag, sc, blocks)
    if kind == "whistle":
        glints(bag, sc, pf, shift)
    return finish(bag, sc)


def noise_section(sc: Sec) -> np.ndarray:
    p, sr, sec, key = sc.p, sc.sr, sc.sec, sc.key
    bag = Bag()
    r = sc.rng("noise")
    bar_s = 16 * sc.form.sixteenth
    prog = (0, 8, 3, 10)  # i VI III VII: the walk the noise is tuned to
    blocks = chords_for(sc, bar_s, progression=prog)
    lv = level_curve(sc)
    lv = lv**1.5  # more contrast: the founder's loud runs are the gestures, the lulls are almost still
    # band-limited noise bursts for the trains to carry
    tabs = []
    for g in range(NG):
        x = sc.rng("ntab", g).standard_normal(NL)
        x = filt(filt(x, "hp", 600.0, 0.7, sr), "lp", 6500.0, 0.7, sr)
        x = x / (np.abs(x).max() + 1e-9) * np.hanning(2 * NL)[NL:] ** 0.5
        tabs.append(bag.table(950000 + g, x))
    hits = sorted(sec.hits, key=lambda h: h.sample)
    ts = np.array([h.sample for h in hits])
    for i, h in enumerate(hits):
        t0 = h.sample / sr
        nxt = (ts[i + 1] - h.sample) / sr if i + 1 < len(hits) else 0.3
        hr = sc.rng("burst", h.sample)
        blk = next((c for c in blocks if c[0] <= h.sample < c[1]), blocks[-1])[2]
        degree = int(np.clip(h.bright * 9.0 + hr.integers(-1, 2), 0, 11))
        m = key.into(key.step(blk[0] + 12, degree), 45, 83)
        f = float(hz(m))
        d = float(np.clip(1.6 * nxt, 0.05, 0.22))
        v = float(vel_gain(h.vel))
        r0, r1 = f * hr.uniform(0.6, 0.95), f * hr.uniform(1.0, 1.5)
        tau, rate = accel_times(d, r0, r1)
        u = tau / d
        keep = hr.random(len(tau)) < (0.45 + 0.5 * h.vel)  # the stochastic mask: pulses dropped at random
        keep[0] = True
        tau, rate, u = tau[keep], rate[keep], u[keep]
        if h.role == "kick":
            tb = mouth_table(bag, h, sr, 1200.0, 5.0)
        else:
            tb = mouth_table(bag, h, sr, 2000.0, 6.0)
        amp = v * (0.15 + 0.85 * lv[min(int(t0 * FS), sc.nf - 1)]) * np.exp(-u * 1.3) * 1.3
        fm = np.clip(450.0 + 1900.0 * h.bright + 0.8 * rate, 400.0, 3200.0) * (1.0 + 0.25 * u)
        wid = np.clip(0.9 * (0.7 + 0.6 * h.bright) / rate, 0.0007, 0.02)
        g = (np.arange(len(tau)) + i) % NG
        for q in range(NG):
            s = g == q
            if s.any():
                bag.add(S_LEAD, t0 + tau[s], amp[s], wid[s], fm[s], r2=p["r2"], a2=0.45, a3=0.35, tab=tabs[q], tg=0.7, tr=1.2)
        # the low tooth under a burst on a kick, or on every few snares: the beat's own thud, the rate falling to the chord root
        if h.role == "kick" or (h.role == "snare" and hr.random() < 0.18 and h.vel > 0.45):
            thud_hits(bag, sc, blocks, [h]) if h.role == "kick" else None
            fb = float(hz(blk[0]))
            rs = np.linspace(fb * 3.0, fb, 48) * 1.0
            ta = t0 + np.cumsum(1.0 / rs)
            bag.add(S_LOW, ta, 0.9 * v * np.exp(-np.arange(48) / 14.0), 0.9 / rs, np.minimum(rs * 3.0, 1800.0), a2=0.35, r2=2.0)
    # the swarm: Poisson pulsarets on noise, its density the founder's own level, its formant swept by where their hits are bright
    bright_t = np.zeros(sc.nf)
    for h in hits:
        k = min(int(h.sample / sr * FS), sc.nf - 1)
        bright_t[k] = h.bright
    last = 0.6
    for k in range(sc.nf):
        last = h_b if (h_b := bright_t[k]) > 0 else last
        bright_t[k] = last
    bright_t = smooth(bright_t, 0.12, 0.12)
    dens = 25.0 + 600.0 * lv  # pulsarets a second
    t = 0.0
    ts_, am_, fm_, wd_, tg_ = [], [], [], [], []
    rr = sc.rng("swarm")
    tmax = sc.n_tot / sr
    while t < tmax:
        k = min(int(t * FS), sc.nf - 1)
        t += rr.exponential(1.0 / dens[k])
        if t >= tmax:
            break
        if rr.random() < 0.35 * (1 - lv[k]):  # masked
            continue
        ts_.append(t)
        am_.append(0.35 * (0.3 + 0.7 * lv[k]) * rr.uniform(0.4, 1.0))
        fm_.append(float(np.clip(700.0 * np.exp(rr.uniform(0, 1.9) + 1.3 * bright_t[k]), 500.0, 3800.0)))
        wd_.append(rr.uniform(0.0006, 0.0022))
    ts_ = np.array(ts_)
    if len(ts_):
        gq = np.arange(len(ts_)) % NG
        for q in range(NG):
            s = gq == q
            if s.any():
                bag.add(S_HIGH, ts_[s], np.array(am_)[s], np.array(wd_)[s], np.array(fm_)[s], a2=0.3, r2=1.6, tab=tabs[q], tg=0.9, tr=1.0)
    pad_voice(bag, sc, blocks, gains=(1.0, 0.6, 0.4, 0.2), attack=0.7, release=2.0)
    return finish(bag, sc, gain=(0.9, 1.0, 0.3, 0.4))


def render_section(sec, form, p: dict, roll: int) -> np.ndarray:
    sc = Sec(sec, form, p, roll)
    if sec.kind == "noise":
        return noise_section(sc)
    return hum_section(sc, sec.kind)


PALETTE = sketch.Palette(
    name="pulsar",
    blurb="Everything is made of tiny pulses: rolls speed up into notes, kicks thud into a buzzing bass. Roll 2 chops it double-time.",
    hits={},
    phrase=lambda c, p, rng, sr: np.zeros(len(c.f)),
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
PALETTE.render_section = render_section
