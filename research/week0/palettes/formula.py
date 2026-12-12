"""Formula: the whole loop as one-line integer formulas of a counter, in the bytebeat tradition.

There is no synth. A counter `t` ticks at 2048 / (one 16th) = 14.9 kHz, so bit 11
of `t` flips every 16th, bit 13 every beat and bit 15 every bar; the loop is
exactly 2**18 counts. The counter is warped inside each 8th so the odd 16ths
start late by the founder's swing. Every voice is a few shifts, multiplies,
XORs and masks of `t` (or of the counter's age since the last hit of that role,
read from tables the performance fills in). Kick, snare, hat and bass tables
hold the founder's pattern, velocity and brightness per 16th; the hum's note
becomes the multiplier that puts a term's fundamental on that note.

Everything is evaluated with integer arithmetic, summed, clipped to 8 bits
(silence is 128), then held for each output sample with no anti-alias filter:
the folded-back harmonics are the sound. Polymetric terms (every 3rd or 5th
16th, 32nd and 64th ratchets, a stutter in the last half bar) add activity the
performance did not ask for. Bars 5-8 swap operators and ratios.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402

STEP = 2048  # counts per 16th
P = 16  # phase bits: a term's saw has period 2**P in phase units


def params(rng):
    if rng is None:
        return dict(roll=1, kratio=(3, 2), sratio=(3, 2), mods=(5, 3), kd=11, hatbits=(5, 2), bassx=3, mut=1, seed=1, bv=0, bl=6500, stut=1024)
    pick = lambda xs: xs[int(rng.integers(len(xs)))]  # noqa: E731
    return dict(roll=2, kratio=pick([(5, 4), (7, 4), (5, 3), (9, 8)]), sratio=pick([(6, 5), (9, 5), (4, 3), (8, 5)]),
                mods=pick([(7, 3), (3, 7), (5, 6), (7, 5)]), kd=int(rng.integers(8, 16)), hatbits=pick([(4, 3), (6, 1), (3, 2)]),
                bassx=pick([5, 7, 9]), mut=pick([1, 2]), seed=int(rng.integers(1, 1000)), bv=1, bl=pick([4500, 8000]), stut=pick([512, 341]))


# ------------------------------------------------------------------ tables from the performance


NONE = -10**5  # "no hit yet" marker for the tables below


def tables(loop):
    """Per-16th tables, built circularly: a hit near the end of the loop still rings at the start of the repeat."""
    S = 128
    tab = {}
    for role in ("kick", "snare", "hat"):
        last = np.full(S, NONE, np.int64)
        vel = np.zeros(S)
        brt = np.zeros(S)
        hit_at = {}
        for h in loop.hits:
            if h.role == role and 0 <= h.slot < S:
                if h.slot not in hit_at or h.vel > hit_at[h.slot].vel:
                    hit_at[h.slot] = h
        cur, cv, cb = NONE, 0.0, 0.0
        for s in range(2 * S):  # first pass only primes the state
            if s % S in hit_at:
                cur, cv, cb = s, hit_at[s % S].vel, hit_at[s % S].bright
            if s >= S:
                last[s - S], vel[s - S], brt[s - S] = (cur - S if cur != NONE else NONE), cv, cb
        tab[role] = (last, vel, brt)
    # bass: note per 16th, and the slot where the current note was plucked
    sx = loop.sixteenth * loop.sr
    mb = np.zeros(S, np.int64)
    bl = np.full(S, NONE, np.int64)
    bv = np.zeros(S)
    notes = sorted(loop.bass, key=lambda b: b.start)
    notes = notes + [dataclasses.replace(b, start=b.start + loop.n) for b in notes]
    midi_now, cur, cvv = 45, NONE, 0.7
    j = 0
    for s in range(2 * S):
        while j < len(notes) and notes[j].start <= (s + 0.5) * sx:
            midi_now, cur, cvv = notes[j].midi, int(round(notes[j].start / sx)), notes[j].vel
            j += 1
        if s >= S:
            mb[s - S], bl[s - S], bv[s - S] = midi_now, (cur - S if cur != NONE else NONE), cvv
    return tab, mb, bl, bv


def mult(midi, r, octave=0):
    """Phase increment per tick that puts a 2**P-period saw on a MIDI note."""
    f = 440.0 * 2 ** ((midi - 69) / 12) * 2.0**octave
    return np.round(f * 2**P / r).astype(np.int64)


# ------------------------------------------------------------------ the formulas (integer arrays of t)


def tri(ph):
    w = (ph >> (P - 8)) & 255
    return np.abs(w - 128) * 2 - 128  # -128..127


def saw(ph):
    return ((ph >> (P - 8)) & 255) - 128


def env(age, L):
    e = np.maximum(0, L - age)
    return (e * e * 256) // (L * L)  # 0..256


def amp(vel):
    return 2 + (vel * 6).astype(np.int64)


def kick(age, vel, brt, m, q, p):
    L = 2700
    en = np.maximum(0, L - age)
    ratio = p["kratio"]
    mk = m // 2  # an octave under the bass note
    ph = age * mk - ((en * en * (p["kd"] * (2 + (brt * 6).astype(np.int64)) >> 2)) >> 6) * (1 + (q >= 2))
    a, b = tri(ph), tri(ph * ratio[0] // ratio[1])
    w1 = (a + (b >> 1)) & ~15  # a triangle plus its inharmonic partner, bit-reduced
    w2 = ((((saw(ph) + 128) + (b + 128)) & 255) ^ ((a >> 1) & 255))
    w2 = w2 & ~15
    w2 = np.where(w2 > 127, w2 - 256, w2)  # bars 5-8: saw folded against a triangle
    w = np.where(q < 2, w1, w2)
    return (w * env(age, L) * amp(vel)) >> 11


def snare(age, vel, brt, m, q, p):
    L = 3600
    x = age
    rate = 1 + (brt * 12).astype(np.int64)  # brighter mouth, faster chirp
    ra, rb = p["sratio"]
    c = (x * x * rate) >> 9  # accelerating chirp, aliases upward
    d = (x * (m * ra // rb // 4 + 1)) >> (P - 8)  # tuned to the note
    w1 = ((c ^ d) & 255) - 128
    w1 = w1 ^ (((x * (x >> 4)) >> 6) & 31)
    w2 = (((c | d) & 255) ^ ((x * 5 >> 3) & 255)) - 128
    w2 = (w2 & ~7) | ((x >> 5) & 7)
    w = np.where(q < 2, w1, w2)
    return (w * env(age, L) * amp(vel)) >> 11


def hat(age, vel, brt, m, q, p):
    L = np.where(q < 2, 1800, 2600)
    k1, k2 = p["hatbits"]
    x = age
    w1 = (((x * (0x5A5B + 16 * (m & 15))) >> 8) ^ ((x * x) >> (k1 + 2))) & 128  # near the Nyquist, jittered by a chirp
    w2 = (((x * 0x3335) >> 9) ^ (x >> k2)) & 64
    w3 = np.where(brt > 0.5, (((x * 0x7777) >> 7) ^ (x >> 1)) & 32, 0)  # the brighter hits get a third bit
    w = w1 + w2 + w3 - np.where(brt > 0.5, 112, 96)  # zero mean with or without the third bit
    return (w * env(age, L) * (1 + amp(vel) // 2)) >> 11


def bass(t, age, vel, m, q, p, r):
    mb = mult(m, r)
    ph = t * mb
    w1 = (((ph >> (P - 8)) & 255) ^ (((ph * 3) >> (P - 6)) & 255)) & 0xF8
    w2 = ((((ph >> (P - 8)) & (ph >> (P - 7))) & 255) ^ (((ph * p["bassx"]) >> (P - 5)) & 96)) & 0xFC
    if p["bv"] == 1:  # roll 2: a pulse whose width is another saw
        w1 = np.where(((ph >> (P - 8)) & 255) > ((ph * 7 >> (P - 3)) & 255) + 40, 0xE0, 0x18)
        w2 = ((ph >> (P - 8)) & (ph * 3 >> (P - 8))) & 0xF0
    w = np.where(q < 2, w1, w2) - 128
    return ((w * env(age, p["bl"]) * 3) >> 11)


def render_loop(loop, params, roll):
    sr = loop.sr
    r = STEP / loop.sixteenth
    tab, mb, bl, bv = tables(loop)
    nt = int(np.ceil(loop.n / sr * r)) + 2
    x = np.arange(nt) / r / loop.sixteenth  # in 16ths
    e = np.floor(x / 2)
    u2 = x - 2 * e
    sw = float(np.clip(loop.swing, 0.0, 0.5))
    pp = np.where(u2 < 1 + sw, u2 / (1 + sw), 1 + (u2 - 1 - sw) / (1 - sw))
    t = np.floor((2 * e + pp) * STEP).astype(np.int64) % (128 * STEP)
    s = t >> 11
    u = t & (STEP - 1)
    q = s >> 5  # quarter of the loop (2 bars each)
    # last half bar: stutter, the counter repeats a 32nd
    stut = s >= 120
    u_s = np.where(stut & ((s & 1) == 1), u % params["stut"], u)
    out = np.zeros(nt, np.int64)
    for role, fn in (("kick", kick), ("snare", snare), ("hat", hat)):
        last, vel, brt = tab[role]
        age = (s - last[s]) * STEP + (u_s if role != "kick" else u)
        age = np.where(last[s] <= NONE // 2, 10**6, age)
        out += fn(age, vel[s], brt[s], mult(mb[s], r), (last[s] % 128) >> 5, params)
    abass = np.where(bl[s] <= NONE // 2, 10**6, (s - bl[s]) * STEP + u)
    out += bass(t, abass, bv[s], mb[s], (bl[s] % 128) >> 5, params, r)  # a tail keeps the operators it started with
    # polymetric ghosts: a snare rasp on the odd 32nd every 3rd/5th 16th, hat ratchets on 64ths
    m5, m3 = params["mods"]
    mm = mult(mb[s], r)
    if True:
        g5 = ((s % m5) == 0) & (u >= 1024) & (((s >> 2) & 1) == (q & 1))
        ag = np.where(g5, u - 1024, 10**6)
        out += snare(ag * 1, np.full(nt, 0.3), np.full(nt, 0.9), mm, q, params) // 3
        g3 = ((s % m3) == 1) & (((s >> 3) & 1) == 1) & (q >= 1)
        ah = np.where(g3, (u & 511) * 2 + 0 * (s & 1), 10**6)
        out += hat(ah, np.full(nt, 0.2), np.full(nt, 0.5), mm, q, params) // 2
        # polymetric blip: a bass octave tick every 5th 16th, bars 5-8 every 3rd
        gb = ((s % np.where(q < 2, m5, m3)) == 0) & (u < 1024)
        blip = tri(t * mult(mb[s], r, 2)) * env(u, 1024) >> 11
        out += np.where(gb, blip * 5 // 2, 0)
    byte = np.clip(out, -128, 127) + 128  # silence is 128
    ticks = np.minimum((np.arange(loop.n) * r / sr).astype(np.int64), nt - 1)  # hold, no anti-alias filter
    y = (byte[ticks] - 128) / 128.0
    b, a = signal.butter(1, 12 / (sr / 2), "high")
    y = signal.lfilter(b, a, y)
    return 0.9 * y / max(1e-9, np.abs(y).max())


def _hit(h, p, rng, sr):  # fallback voices are not used: render_loop does the work
    return np.zeros(int(0.01 * sr))


PALETTE = sketch.Palette(
    name="formula",
    blurb="Crunchy 8-bit kicks, rasping snares and glittering hats built from nothing but counting maths, locked to your groove, with extra ratchets and a mutation halfway.",
    hits={"kick": _hit, "snare": _hit, "hat": _hit},
    phrase=lambda c, p, rng, sr: np.zeros(len(c.f)),
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
