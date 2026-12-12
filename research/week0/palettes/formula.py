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
performance did not ask for. Bars 5-8 swap operators and ratios, and a bit-crushed buzz
gated on 64ths starts under them.

Roll 1 plays the performance as it was. Roll 2 is a sibling built the same way: it picks one
of three variants (half-time, double-time, or the last two bars repeated), each with its own
kick family, bass operator, ratios, hold rate and bit depth. Every counter is held for `hold`
counts and the output byte can shed bits: coarser hold and fewer bits are the roll 2 grit.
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


# Roll 1 plays the performance as it was. Roll 2 is a sibling: it picks one of three designed variants, each
# a different relationship to the performance (half-time, double-time, built on the fill) AND a different
# setting of the machine (kick family, hat bits, bass operator, ratios, ghost periods), then jitters inside it.
BASE = dict(rel="asis", off=0, kick=0, kratio=(3, 2), sratio=(3, 2), mods=(5, 3), kd=11, hatbits=(5, 2), bassx=3, mut=2,
            bv=0, bl=6500, stut=1024, steps=(8, 6, 4, 3, 2), seg=420, reset=96, hold=1, outbits=0, tight=1.0)


def params(rng):
    if rng is None:
        return dict(BASE, roll=1)
    pick = lambda xs: xs[int(rng.integers(len(xs)))]  # noqa: E731
    v = int(rng.integers(3))
    if v == 0:  # half-time: bars 1-4 (or 5-8) of the performance stretched over the whole loop; kick resets its counter
        p = dict(BASE, rel="half", off=pick([0, 64]), kick=2, kratio=pick([(5, 4), (7, 4)]), sratio=pick([(6, 5), (9, 5)]),
                 mods=pick([(7, 3), (7, 5)]), hatbits=(4, 3), bv=1, bl=pick([3500, 4500]), stut=512, hold=2, outbits=2,
                 reset=int(rng.integers(70, 130)))
    elif v == 1:  # double-time: the performance squeezed into 4 bars and played twice; kick is bit-masked sub-octaves
        p = dict(BASE, rel="double", kick=1, kratio=pick([(5, 3), (9, 8)]), sratio=pick([(4, 3), (8, 5)]),
                 mods=pick([(3, 7), (5, 6)]), hatbits=pick([(6, 1), (3, 2)]), bv=2, bl=pick([3500, 4500]), stut=341, hold=2, outbits=2, tight=0.55,
                 kd=int(rng.integers(8, 16)))
    else:  # built on the fill: the last two bars repeat four times; kick is a new staircase
        p = dict(BASE, rel="fill", kick=0, kratio=pick([(5, 4), (9, 8)]), sratio=pick([(6, 5), (8, 5)]), mods=pick([(7, 5), (7, 6)]),
                 hatbits=pick([(6, 1), (4, 3)]), bv=1, bl=5000, hold=3, outbits=2, stut=pick([512, 341]), steps=pick([(10, 6, 4, 3, 2), (8, 5, 4, 3, 2)]),
                 seg=int(rng.integers(300, 560)))
    p["roll"] = 2
    p["var"] = v
    p["mut"] = pick([2, 3])
    return p


# ------------------------------------------------------------------ tables from the performance


NONE = -10**5  # "no hit yet" marker for the tables below
S = 128


def slots_for(rel, off, k):
    """Where a performed hit at 16th k plays, for each relationship to the performance."""
    if rel == "asis":
        return [k]
    if rel == "half":  # one bar of the loop becomes two: only half the performance fits
        return [2 * (k - off)] if off <= k < off + 64 else []
    if rel == "double":  # the whole loop squeezed into half the length, played twice
        return [k // 2, k // 2 + 64]
    return [(k - 96) + 32 * j for j in range(4)] if k >= 96 else []  # fill: the last two bars, four times


def source(rel, off, s):
    """For a new 16th s: the performed 16th that sounds there, and age scale (new 16ths per performed 16th) as a fraction."""
    s = np.asarray(s)
    if rel == "asis":
        return s, 1, 1
    if rel == "half":
        return s // 2 + off, 2, 1
    if rel == "double":
        return (2 * s) % S, 1, 2
    return 96 + s % 32, 1, 1


def tables(loop, rel="asis", off=0):
    """Per-16th tables, built circularly: a hit near the end of the loop still rings at the start of the repeat."""
    tab = {}
    for role in ("kick", "snare", "hat"):
        last = np.full(S, NONE, np.int64)
        vel = np.zeros(S)
        brt = np.zeros(S)
        hit_at = {}
        for h in loop.hits:
            if h.role == role and 0 <= h.slot < S:
                for ns in slots_for(rel, off, h.slot):
                    if ns not in hit_at or h.vel > hit_at[ns].vel:
                        hit_at[ns] = h
        cur, cv, cb = NONE, 0.0, 0.0
        for s in range(2 * S):  # first pass only primes the state
            if s % S in hit_at:
                cur, cv, cb = s, hit_at[s % S].vel, hit_at[s % S].bright
            if s >= S:
                last[s - S], vel[s - S], brt[s - S] = (cur - S if cur != NONE else NONE), cv, cb
        tab[role] = (last, vel, brt)
    # bass: note per 16th, and the slot where the current note was plucked, read through the same remapping
    sx = loop.sixteenth * loop.sr
    mb0 = np.zeros(S, np.int64)
    bl0 = np.full(S, NONE, np.int64)
    bv0 = np.zeros(S)
    notes = sorted(loop.bass, key=lambda b: b.start)
    notes = notes + [dataclasses.replace(b, start=b.start + loop.n) for b in notes]
    midi_now, cur, cvv = 45, NONE, 0.7
    j = 0
    for s in range(2 * S):
        while j < len(notes) and notes[j].start <= (s + 0.5) * sx:
            midi_now, cur, cvv = notes[j].midi, int(round(notes[j].start / sx)), notes[j].vel
            j += 1
        if s >= S:
            mb0[s - S], bl0[s - S], bv0[s - S] = midi_now, (cur - S if cur != NONE else NONE), cvv
    ns = np.arange(S)
    src, num, den = source(rel, off, ns)
    age = np.where(bl0[src] <= NONE // 2, 0, (src - bl0[src]) * num // den + (ns % 2 if rel == "half" else 0))
    bl = np.where(bl0[src] <= NONE // 2, NONE, ns - age)
    return tab, mb0[src], bl, bv0[src]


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


def shed(w, bits):
    """Drop the low `bits` bits of w, rounding, so the byte loses resolution as `bits` grows."""
    h = (1 << bits) >> 1
    return ((w + h) >> bits) << bits


def kick(age, vel, brt, m, q, p):
    """Three formula-native kicks. All keep the 'integer arithmetic of a counter' rule: no float chirp."""
    L = int(2700 * p["tight"])
    mk = m // 2  # an octave under the bass note
    kind = p["kick"]
    if kind == 0:
        # a staircase: the term's multiplier jumps in integer steps (8,6,4,3,2 x the note), each step a fixed
        # number of counts, so the pitch falls in audible stairs; the byte sheds a bit every few hundred counts
        steps = np.array(p["steps"], np.int64)
        d = p["seg"]
        cum = np.concatenate([[0], np.cumsum(steps * d)])
        sg = np.minimum(age // d, len(steps) - 1)
        ph = mk * (cum[sg] + steps[sg] * (age - sg * d))
        sub = tri(ph >> 1) >> 3  # the octave below, as a quiet floor
        w = shed(tri(ph) + sub, np.minimum(1 + age // 450, 6))
        w2 = ((saw(ph) ^ (tri(ph * p["kratio"][0] // p["kratio"][1]) >> 1)) & 255)  # bars 5-8: saw XOR inharmonic triangle
        w2 = shed(np.where(w2 > 127, w2 - 256, w2), np.minimum(2 + age // 300, 6))
        w = np.where(q < 2, w, w2)
    elif kind == 1:
        # bit-masked sub-octaves: the wave is the AND of the term and its halves and quarters, so each octave
        # down knocks bits out of the one above; a falling counter gives the fall
        en = np.maximum(0, L - age)
        ph = age * mk * 3 - ((en * en * (p["kd"] * (2 + (brt * 6).astype(np.int64)) >> 2)) >> 6)
        a = saw(ph) & 255
        b = saw(ph >> 1) & 255
        c = saw(ph >> 2) & 255
        w = ((a & (b | 0x40)) ^ (c & 0x30)) & 255
        w = w - np.where(q < 2, 64, 90)
        w = np.where(q < 2, w, ((a ^ b) & (c | 0x80)) - 100)
        w = shed(w, np.minimum(2 + age // 700, 5))
    else:
        # counter reset: a ramp that restarts every P counts, P growing by one every 16 counts, so each cycle
        # is an integer count longer than the last: a thump falling in integer steps, with a hard edge at each reset
        P0 = p["reset"] - (brt * 24).astype(np.int64) + (age >> 4) + (mk & 7)  # brighter mouth, higher start
        x = (age % P0) * 256 // P0
        w = np.where(q < 2, np.abs(x - 128) * 2 - 128, ((x * 3) & 255) - 128)
        w = shed(w ^ ((age // P0) & 3) * 8, np.minimum(1 + age // 600, 5))
    return (w * env(age, L) * amp(vel)) >> 11


def snare(age, vel, brt, m, q, p):
    L = int(3600 * p["tight"])
    x = age
    rate = 1 + (brt * 12).astype(np.int64)  # brighter mouth, faster chirp
    ra, rb = p["sratio"]
    c = (x * x * rate) >> 9  # accelerating chirp, aliases upward
    d = (x * (m * ra // rb // 3 + 1)) >> (P - 8)  # tuned to the note
    w1 = ((c ^ d) & 255) - 128
    w1 = w1 ^ (((x * (x >> 4)) >> 6) & 31)
    # bars 5-8: the chirp runs backwards and lower, a tuned square replaces the rasp
    c2 = (x * x * (rate + 3)) >> 12
    d2 = (x * (m * ra // rb // 6 + 1)) >> (P - 8)
    w2 = (((c2 | d2) & 255) ^ ((x * 5 >> 3) & 255)) - 128
    w2 = (w2 & ~7) | ((x >> 5) & 7)
    w = np.where(q < 2, w1, w2)
    return (w * env(age, L) * amp(vel)) >> 11


def hat(age, vel, brt, m, q, p):
    L = np.where(q < 2, 1800, 3400) * p["tight"]; L = L.astype(np.int64)  # bars 5-8: longer, and the bits move down: a darker, hissing hat
    k1, k2 = p["hatbits"]
    x = age
    w1 = (((x * (0x5A5B + 16 * (m & 15))) >> 8) ^ ((x * x) >> (k1 + 2))) & 128  # near the Nyquist, jittered by a chirp
    w2 = (((x * 0x3335) >> 9) ^ (x >> k2)) & 64
    w3 = np.where(brt > 0.5, (((x * 0x7777) >> 7) ^ (x >> 1)) & 32, 0)  # the brighter hits get a third bit
    w = w1 + w2 + w3 - np.where(brt > 0.5, 112, 96)  # zero mean with or without the third bit
    w1b = (((x * 0x1D1D) >> 8) ^ ((x * x) >> (k1 + 5))) & 64
    w2b = (((x * 0x0A0B) >> 8) ^ (x >> (k2 + 1))) & 32
    wb = w1b + w2b - 48 + ((x >> 6) & 7)
    w = np.where(q < 2, w, wb)
    return (w * env(age, L) * (1 + amp(vel) // 2)) >> 11


def bass(age, vel, m, q, p, r):
    """The phase is the age of the note, not the loop counter, so a note that rings over the loop seam stays continuous."""
    mb = mult(m, r)
    ph = age * mb
    w1 = (((ph >> (P - 8)) & 255) ^ (((ph * 3) >> (P - 6)) & 255)) & 0xF8
    w2 = ((((ph >> (P - 8)) & (ph >> (P - 7))) & 255) ^ (((ph * p["bassx"]) >> (P - 5)) & 96)) & 0xFC
    if p["bv"] == 1:  # a pulse whose width is another saw
        w1 = np.where(((ph >> (P - 8)) & 255) > ((ph * 7 >> (P - 3)) & 255) + 40, 0xE0, 0x18)
        w2 = ((ph >> (P - 8)) & (ph * 3 >> (P - 8))) & 0xF0
    elif p["bv"] == 2:  # a bit-masked square: sub-octaves ANDed, then stepped by the counter's age
        a = (ph >> (P - 8)) & 255
        b = (ph >> (P - 7)) & 255
        w1 = ((a & b) | 0x30) & 0xE0 | ((age >> 7) & 0x10)
        w2 = (a ^ (b >> 1) ^ ((ph * 5 >> (P - 4)) & 64)) & 0xF0
    w = np.where(q < 2, w1, w2) - 128
    return ((w * env(age, p["bl"]) * 2) >> 11)


def render_loop(loop, params, roll):
    sr = loop.sr
    r = STEP / loop.sixteenth
    tab, mb, bl, bv = tables(loop, params["rel"], params["off"])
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
    out += bass(abass, bv[s], mb[s], (bl[s] % 128) >> 5, params, r)  # a tail keeps the operators it started with
    # polymetric ghosts: a snare rasp on the odd 32nd every 3rd/5th 16th, hat ratchets on 64ths
    m5, m3 = params["mods"]
    mm = mult(mb[s], r)
    g5 = ((s % m5) == 0) & (u >= 1024) & (((s >> 2) & 1) == (q & 1))
    ag = np.where(g5, u - 1024, 10**6)
    out += snare(ag, np.full(nt, 0.3), np.full(nt, 0.9), mm, q, params) // 3
    g3 = ((s % m3) == 1) & (((s >> 3) & 1) == 1) & (q >= 1)
    ah = np.where(g3, (u & 511) * 2, 10**6)
    out += hat(ah, np.full(nt, 0.2), np.full(nt, 0.5), mm, q, params) // 2
    # polymetric blip: a bass octave tick every 5th 16th, bars 5-8 every 3rd
    gb = ((s % np.where(q < 2, m5, m3)) == 0) & (u < 1024)
    blip = tri(t * mult(mb[s], r, 2)) * env(u, 1024) >> 11
    out += np.where(gb, blip * 5 // 2, 0)
    # bars 5-8 only: a bit-crushed buzz, the counter multiplied by its own top bits, a 64th-long gate stepping through it
    dr = (((t * (((t >> 12) & 7) | 9)) >> 2) & 63) ^ ((t >> 1) & 15)
    gate = np.where((t >> 7) & 1, 1, 0)
    out += np.where(q >= 2, (shed(dr, 2) - 32) * gate * params["mut"] // 2, 0)
    out = shed(np.clip(out, -128, 127), params["outbits"]) if params["outbits"] else out  # the output byte itself loses bits
    byte = np.clip(out, -128, 127) + 128  # silence is 128
    h = params["hold"]  # hold each byte for h counts: the output rate is r / h, with the images left in
    ticks = np.minimum((np.arange(loop.n) * r / sr / h).astype(np.int64) * h, nt - 1)  # hold, no anti-alias filter
    y = (byte[ticks] - 128) / 128.0
    b, a = signal.butter(1, 12 / (sr / 2), "high")
    y = signal.lfilter(b, a, y)
    return 0.9 * y / max(1e-9, np.abs(y).max())


def _hit(h, p, rng, sr):  # fallback voices are not used: render_loop does the work
    return np.zeros(int(0.01 * sr))


PALETTE = sketch.Palette(
    name="formula",
    blurb="8-bit drums made only from one-line formulas: stepped kicks, rasping snares, glittering hats, a buzz halfway. Roll 2 plays it double-time and crunchier.",
    hits={"kick": _hit, "snare": _hit, "hat": _hit},
    phrase=lambda c, p, rng, sr: np.zeros(len(c.f)),
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
