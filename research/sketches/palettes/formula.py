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

Loops of any even bar count of 4 or more play (the second half of a shorter loop is what bars 5-8 are in an 8-bar one); a loop that
is not 8 bars returns a short tail past its end (the last hits and bass note ringing) for the caller to let into the next section.

`render_section` plays the founder's hums, whistle and noise as the same machine (see the block comment before it): the formula
sings the melody, a bit-masked drone sits under it, and in the noise section the counter itself runs wild and collapses.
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
S = 128  # slots (16ths) in an 8-bar loop; loops of other even bar counts use bars * 16, see loop_slots


def loop_slots(loop):
    """16ths in the loop. Even bar counts of 4 or more; 8 bars is 128, as in loop.py's loops."""
    return int(round(loop.n / (loop.sixteenth * loop.sr) / 32)) * 32


def slots_for(rel, off, k, S=S):
    """Where a performed hit at 16th k plays, for each relationship to the performance."""
    if rel == "asis":
        return [k]
    if rel == "half":  # one bar of the loop becomes two: only half the performance fits
        return [2 * (k - off)] if off <= k < off + S // 2 else []
    if rel == "double":  # the whole loop squeezed into half the length, played twice
        return [k // 2, k // 2 + S // 2]
    return [(k - (S - 32)) + 32 * j for j in range(S // 32)] if k >= S - 32 else []  # fill: the last two bars, repeated


def source(rel, off, s, S=S):
    """For a new 16th s: the performed 16th that sounds there, and age scale (new 16ths per performed 16th) as a fraction."""
    s = np.asarray(s)
    if rel == "asis":
        return s, 1, 1
    if rel == "half":
        return s // 2 + off, 2, 1
    if rel == "double":
        return (2 * s) % S, 1, 2
    return (S - 32) + s % 32, 1, 1


def tables(loop, rel="asis", off=0):
    """Per-16th tables, built circularly: a hit near the end of the loop still rings at the start of the repeat."""
    S = loop_slots(loop)
    off = off * S // 128  # a half-time window of the 8-bar loop's second half is the second half of a shorter loop
    tab = {}
    for role in ("kick", "snare", "hat"):
        last = np.full(S, NONE, np.int64)
        vel = np.zeros(S)
        brt = np.zeros(S)
        hit_at = {}
        for h in loop.hits:
            if h.role == role and 0 <= h.slot < S:
                for ns in slots_for(rel, off, h.slot, S):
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
    src, num, den = source(rel, off, ns, S)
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
    """Any even bar count of 4 or more. Bars 5-8 of an 8-bar loop are the second half of a shorter one.

    A loop that is not 8 bars returns a tail past loop.n (the last hits and the bass note still ringing, nothing new
    starts) for the caller to let into whatever comes next; 8 bars returns exactly loop.n samples, as in loop.py's loops."""
    sr = loop.sr
    r = STEP / loop.sixteenth
    S = loop_slots(loop)
    tab, mb, bl, bv = tables(loop, params["rel"], params["off"])
    tail_n = 0 if S == 128 else int(1.2 * sr)
    n_all = loop.n + tail_n
    nt = int(np.ceil(n_all / sr * r)) + 2
    x = np.arange(nt) / r / loop.sixteenth  # in 16ths
    e = np.floor(x / 2)
    u2 = x - 2 * e
    sw = float(np.clip(loop.swing, 0.0, 0.5))
    pp = np.where(u2 < 1 + sw, u2 / (1 + sw), 1 + (u2 - 1 - sw) / (1 - sw))
    raw = np.floor((2 * e + pp) * STEP).astype(np.int64)
    tail = (raw >= S * STEP) if tail_n else np.zeros(nt, bool)  # past the loop: nothing new starts, ages keep counting
    t = np.where(tail, raw, raw % (S * STEP))
    s = t >> 11
    sl = np.minimum(s, S - 1)  # table row: the last row's state carries into the tail
    u = t & (STEP - 1)
    q = sl * 4 // S  # quarter of the loop; the first two are the first half, the last two the second half
    # last half bar: stutter, the counter repeats a 32nd
    stut = (s >= S - 8) & ~tail
    u_s = np.where(stut & ((s & 1) == 1), u % params["stut"], u)
    out = np.zeros(nt, np.int64)
    for role, fn in (("kick", kick), ("snare", snare), ("hat", hat)):
        last, vel, brt = tab[role]
        age = (s - last[sl]) * STEP + (u_s if role != "kick" else u)
        age = np.where(last[sl] <= NONE // 2, 10**6, age)
        out += fn(age, vel[sl], brt[sl], mult(mb[sl], r), ((last[sl] % S) * 4 // S), params)
    abass = np.where(bl[sl] <= NONE // 2, 10**6, (s - bl[sl]) * STEP + u)
    out += bass(abass, bv[sl], mb[sl], ((bl[sl] % S) * 4 // S), params, r)  # a tail keeps the operators it started with
    # polymetric ghosts: a snare rasp on the odd 32nd every 3rd/5th 16th, hat ratchets on 64ths
    m5, m3 = params["mods"]
    mm = mult(mb[sl], r)
    g5 = ((s % m5) == 0) & (u >= 1024) & (((s >> 2) & 1) == (q & 1)) & ~tail
    ag = np.where(g5, u - 1024, 10**6)
    out += snare(ag, np.full(nt, 0.3), np.full(nt, 0.9), mm, q, params) // 3
    g3 = ((s % m3) == 1) & (((s >> 3) & 1) == 1) & (q >= 1) & ~tail
    ah = np.where(g3, (u & 511) * 2, 10**6)
    out += hat(ah, np.full(nt, 0.2), np.full(nt, 0.5), mm, q, params) // 2
    # polymetric blip: a bass octave tick every 5th 16th, bars 5-8 every 3rd
    gb = ((s % np.where(q < 2, m5, m3)) == 0) & (u < 1024) & ~tail
    blip = tri(t * mult(mb[sl], r, 2)) * env(u, 1024) >> 11
    out += np.where(gb, blip * 5 // 2, 0)
    # second half only: a bit-crushed buzz, the counter multiplied by its own top bits, a 64th-long gate stepping through it
    dr = (((t * (((t >> 12) & 7) | 9)) >> 2) & 63) ^ ((t >> 1) & 15)
    gate = np.where((t >> 7) & 1, 1, 0)
    out += np.where((q >= 2) & ~tail, (shed(dr, 2) - 32) * gate * params["mut"] // 2, 0)
    out = shed(np.clip(out, -128, 127), params["outbits"]) if params["outbits"] else out  # the output byte itself loses bits
    byte = np.clip(out, -128, 127) + 128  # silence is 128
    h = params["hold"]  # hold each byte for h counts: the output rate is r / h, with the images left in
    ticks = np.minimum((np.arange(n_all) * r / sr / h).astype(np.int64) * h, nt - 1)  # hold, no anti-alias filter
    y = (byte[ticks] - 128) / 128.0
    b, a = signal.butter(1, 12 / (sr / 2), "high")
    y = signal.lfilter(b, a, y)
    return 0.9 * y / max(1e-9, np.abs(y[: loop.n]).max())


# ------------------------------------------------------------------ abstract sections: the formula sings
#
# Same machine as the beat: a counter at STEP / 16th ticks a second, integer phases, bit operations, an 8-bit byte held
# for each output sample with no anti-alias filter. In a hum or whistle section the terms' periods follow the hummed
# notes: a phase accumulator whose increment is the note's multiplier, so the melody is the multiplier stepping, and
# AND/XOR of that saw with its fifth and octave are the timbre. The masks drift with the breath (sec.level) and
# the phrase. A bit-masked drone of two detuned saws sits on the root of each bar's weightiest note, with its fifth.
# In the noise section the counter itself runs the show: the founder's hits trigger bursts of chaotic bit operations
# whose shifts close in as the gesture rises, then the counter slows to a stop and sheds bits.


ONSET = [14]  # strength of the pluck at each phrase start
MIN_NOTE = 0.12  # seconds: shorter hummed notes are absorbed into the note before them


def _lp(y, sr, hz, order=2):
    b, a = signal.butter(order, hz / (sr / 2))
    return signal.lfilter(b, a, y)


def _frames(x, nt, R, nfr_hz=200.0):
    """A 200 Hz frame series resampled to the ticks."""
    return np.interp(np.arange(nt) / R * nfr_hz, np.arange(len(x)), x)


def _events(notes, sr, gap_s, min_s):
    """Merge notes separated by less than gap_s into events: [start, end, vel]. Fewer, longer."""
    ev = []
    for nt in sorted(notes, key=lambda n: n.start):
        if ev and nt.start - ev[-1][1] < gap_s * sr:
            ev[-1][1] = max(ev[-1][1], nt.end)
            ev[-1][2] = max(ev[-1][2], nt.vel)
        else:
            ev.append([nt.start, nt.end, nt.vel])
    return [e for e in ev if (e[1] - e[0]) >= min_s * sr] or ev


def _roots(sec, sr, lo, hi):
    """The root under each bar: the pitch class with the most (duration x velocity) in the bar, folded to lo..hi."""
    bar = sec.n / sec.bars
    roots = []
    prev = None
    for b in range(sec.bars):
        w = np.zeros(12)
        for nt in sec.notes:
            ov = min(nt.end, (b + 1) * bar) - max(nt.start, b * bar)
            if ov > 0:
                w[nt.midi % 12] += ov * (0.3 + nt.vel)
        if w.sum() > 0:
            pc = int(np.argmax(w))
        elif prev is not None:
            pc = prev
        else:
            pc = None
        prev = pc if pc is not None else prev
        roots.append(pc)
    first = next((p for p in roots if p is not None), 9)
    roots = [first if p is None else p for p in roots]
    return [lo + (p - lo) % 12 for p in roots]


def _drone(ph_inc, bits, det):
    """Two detuned saws ANDed (the beating is a slow pulse) XOR their own fifth's top bits: a bit-masked pad."""
    ph = np.cumsum(ph_inc)
    a = saw(ph) + 128
    b = saw(ph + (ph >> det)) + 128
    c = saw((ph * 3) >> 1) + 128
    w = ((((a >> 1) + (b >> 1)) ^ ((c >> 2) & bits)) & 0xF8)  # two detuned saws summed (chorus), the fifth's bits XORed in
    return w - 128


def _hold(w, h, outbits):
    """Hold each byte for h ticks and shed bits: the output byte at a coarser rate and depth."""
    w = np.clip(w, -128, 127)
    if outbits:
        w = shed(w, outbits)
    idx = (np.arange(len(w)) // h) * h
    return w[idx]


def _tonal(sec, form, params, roll, whistle):
    sr = form.sr
    R = STEP / form.sixteenth
    tail_n = 4 * sr
    n_all = sec.n + tail_n
    nt = int(np.ceil(n_all / sr * R)) + 2
    tt = np.arange(nt)
    ntk = int(sec.n / sr * R)  # section end in ticks
    hand = np.exp(-np.maximum(0, tt - (ntk - int(1.3 * R))) / (1.5 * R))  # hand over: already down 7 dB at the end, then rings out
    notes = sorted(sec.notes, key=lambda n: n.start)
    if not notes:  # nothing sung: a silent section rather than a crash
        return np.zeros(n_all)
    keep = [n for n in notes if n.end - n.start >= MIN_NOTE * sr]  # ornaments shorter than this ride the note before
    notes = keep or notes
    st = np.round([n.start / sr * R for n in notes]).astype(np.int64)
    mid = np.array([n.midi for n in notes], float)
    sung = np.array([n.pitch for n in notes])
    vel = np.array([n.vel for n in notes])
    ni = np.clip(np.searchsorted(st, tt, "right") - 1, 0, len(notes) - 1)
    # the lead's pitch: the note's multiplier, a little of the sung deviation left in, an octave shift for the whistle
    pitch = mid[ni] + 0.4 * np.clip(sung[ni] - mid[ni], -1, 1)
    inc = mult(pitch, R)
    ph = np.cumsum(inc)
    # drift: the masks move with the breath and with the phrase (every 4 notes), in integer steps
    lvl = np.convolve(sec.level, np.ones(100) / 100, "same")  # 0.5 s
    slow = np.convolve(sec.level, np.ones(500) / 500, "same")  # 2.5 s: the constants drift slowly, not with every breath
    lvq = _frames(np.clip(slow, 0, 47), nt, R).astype(np.int64) // 6 * 6  # 0..42 in steps of 6
    phrase = ni // 4
    m1 = 0x10 | ((lvq // 6) << 3 & 0x38) | ((phrase & 1) << 2)
    m2 = 0x70 | ((phrase & 3) << 2)
    a = ((ph >> (P - 8)) & 255)
    b = (((ph * 3) >> 1) >> (P - 8)) & 255  # the fifth
    c = ((ph * 2) >> (P - 8)) & 255  # the octave
    if whistle:  # glassy: triangles, one octave term XORed in, mostly masked away
        w = tri(ph) ^ ((tri((ph * 2) & 0xFFFFFF) >> 2) & (m1 & 0x3C))
        w = (w * 3) >> 2
    else:
        w = ((a & (b | m2)) ^ (c & m1)) & 255  # the saw, ANDed with its own fifth (mostly open), the octave's low bits XORed in
        w = (w - 128 - 24) * 3 // 4
    # gate: events (legato phrases) with a soft attack, slow sag, long release; each note start leans on it a little
    ev = _events(notes, sr, 0.3 if not whistle else 0.25, 0.0)
    es = np.round([e[0] / sr * R for e in ev]).astype(np.int64)
    ee = np.round([e[1] / sr * R for e in ev]).astype(np.int64)
    ei = np.searchsorted(es, tt, "right") - 1
    eic = np.clip(ei, 0, len(ev) - 1)
    age = tt - es[eic]
    after = tt - ee[eic]
    att = np.minimum(age * 256 // int(0.03 * R), 256)
    body = 256 - np.minimum(age, int(1.2 * R)) * 70 // int(1.2 * R)
    rel_len = int((0.35 if not whistle else 0.5) * R)
    rel = np.where(after <= 0, 256, np.maximum(0, 256 - after * 256 // rel_len))
    rel = (rel * rel) >> 8
    nage = tt - st[ni]
    acc = 256 + (48 * np.maximum(0, int(0.09 * R) - nage) // int(0.09 * R)) * (nage >= 0)
    gate = np.where(ei >= 0, (att * body >> 8) * rel >> 8, 0)
    gate = (gate * acc >> 8) * (96 + (vel[ni] * 64).astype(np.int64)) >> 8  # 0..~400
    lead = (w * gate) >> 8
    # each event starts with a short chaotic burst, the counter's age squared: a pluck that marks the phrase
    ob = (((age * age) >> 5) ^ (age * 3) ^ (a >> 1)) & 255
    lead += (((ob - 128) * env(age, int(0.04 * R)) * np.minimum(age * 256 // int(0.004 * R), 256) >> 8) * ONSET[0] >> 12) * (ei >= 0)
    lead = (lead * (hand * 256).astype(np.int64)) >> 8
    lead = _hold(lead, 1 if whistle else min(2, params["hold"]), 2 if params["outbits"] else 0)
    # drone: root of each bar, an octave under the lead's low range; its fifth is in the term
    roots = np.array(_roots(sec, sr, 45 if not whistle else 40, 56 if not whistle else 51))
    bar_t = sec.n / sec.bars / sr * R
    bi = np.minimum((tt / bar_t).astype(np.int64), sec.bars - 1)
    droot = roots[bi]
    dpitch = droot + 0.0
    dph = mult(dpitch, R)
    # swell: follows the breath, in from nothing at the start, out slowly in the tail
    swell = 0.12 + 0.88 * _frames(np.clip((lvl - 8) / 26, 0, 1.0), nt, R) ** 1.5  # nearly silent where the founder is
    fade_in = np.minimum(tt / (0.5 * R), 1.0)
    dg = (swell * fade_in * hand * (120 if not whistle else 55)).astype(np.int64)
    det = 8 if (roll == 1) else 7
    drone = _drone(dph, 0x38 | ((phrase & 3) << 2), det)
    # a second drone an octave up opens with the breath: loud hums bring the upper octave in
    up = _drone(dph * 2, 0x28, det + 1)
    dr_out = ((drone * dg) >> 8) + ((up * (dg * np.clip(lvq - 24, 0, 24) // 24)) >> 10)
    dr_out = _hold(dr_out, 1, 0)
    ticks = np.minimum((np.arange(n_all) * R / sr).astype(np.int64), nt - 1)
    y_lead = lead[ticks] / 128.0
    y_dr = dr_out[ticks] / 128.0
    y_lead = _lp(y_lead, sr, 2400 if not whistle else 4000, 4)
    y_dr = _lp(y_dr, sr, 1400, 4)
    # the sparse kicks the founder hummed between (first hum section): the beat's own kick
    kk = np.zeros(nt, np.int64)
    for h in sec.hits:
        if h.role != "kick":
            continue
        t0 = int(h.sample / sr * R)
        agek = np.where(tt >= t0, tt - t0, 10**6)
        kk += kick(agek, np.full(nt, h.vel), np.full(nt, h.bright), mult(np.full(nt, 45.0), R), np.zeros(nt, np.int64), params) // 2
    y_k = _lp(_hold(kk, 1, 0)[ticks] / 128.0, sr, 5000)
    y = 0.8 * y_lead + y_dr + 0.8 * y_k
    b_, a_ = signal.butter(1, 20 / (sr / 2), "high")
    y = signal.lfilter(b_, a_, y)
    f = int(0.012 * sr)
    y[:f] *= np.linspace(0, 1, f)
    return 0.9 * y / max(1e-9, np.abs(y[: sec.n]).max())


def _noise(sec, form, params, roll):
    sr = form.sr
    R = STEP / form.sixteenth
    n_all = sec.n + 4 * sr
    nt = int(np.ceil(n_all / sr * R)) + 2
    tt = np.arange(nt)
    ntk = int(sec.n / sr * R)
    hits = sorted(sec.hits, key=lambda h: h.sample)
    if not hits:
        return np.zeros(n_all)
    hs = np.round([h.sample / sr * R for h in hits]).astype(np.int64)
    hv = np.array([h.vel for h in hits])
    hb = np.array([h.bright for h in hits])
    hd = np.array([min(h.dur, 0.25) for h in hits])
    hr = np.array([("kick", "snare", "hat").index(h.role) for h in hits])
    hi = np.searchsorted(hs, tt, "right") - 1
    hic = np.clip(hi, 0, len(hits) - 1)
    age = np.where(hi >= 0, tt - hs[hic], 10**6)
    # the gesture: rises over the section (eased), then the counter collapses in the tail
    tn = np.minimum(tt / ntk, 1.0)
    g = np.clip(tn / 0.86, 0, 1) ** 1.6
    lvl = _frames(np.clip(np.convolve(sec.level, np.ones(40) / 40, "same") / 30, 0, 1.2), nt, R)
    gi = np.clip(g * (0.7 + 0.3 * lvl) * 8, 0, 7).astype(np.int64)  # 0..7
    hnd = int(0.9 * ntk)
    after = np.maximum(0, tt - hnd)  # the collapse starts in the last 10%: the section ends already falling
    # the counter: runs at 1 through the section, then slows (a tape stop made of integers) in the tail
    rate = np.exp(-after / (1.2 * R))
    tc = np.cumsum(rate).astype(np.int64)
    # chaotic bursts: a classic bytebeat family whose shifts close in with gi, gated by the hit's own envelope
    L = np.maximum(900, (hd[hic] * R * 1.6)).astype(np.int64)
    e = env(age, L)
    sa = 11 - gi
    sb = 14 - gi
    x = age + (tc & 0xFFF)
    c1 = ((x * ((tc >> sa) | (tc >> sb))) ^ (x >> 2)) & 255
    c2 = (((tc * (1 + ((tc >> 9) & 7))) & (tc >> 3)) ^ ((x * x) >> (6 + (7 - gi) // 2))) & 255
    pick = ((tc >> (8 + (roll & 1))) & 1) == 1
    chaos = np.where(pick, c1, c2) - 128
    chaos = (chaos * e * (2 + (hv[hic] * 6).astype(np.int64))) >> 11
    out = chaos.astype(np.int64)
    # the palette's own drums underneath, gated by role; their operators change as the gesture crosses the middle
    q = np.where(g > 0.55, 2, 0)
    m = mult(np.full(nt, float(form.root + 36 if form.root + 36 <= 50 else form.root + 24)), R)
    for role, fn in ((0, kick), (1, snare), (2, hat)):
        ar = np.where(hr[hic] == role, age, 10**6)
        out += fn(ar, hv[hic], hb[hic], m, q, params) // 2
    # a wash: the unleashed counter ungated, rising with the gesture and falling away with the counter
    wash_g = (g * 0.5 * np.exp(-after / (1.6 * R)) * 60).astype(np.int64)
    ww = (((tc * ((tc >> 6) | (tc >> (9 - gi // 2)))) ^ (tc >> 4)) & 255) - 128
    out += (ww * wash_g) >> 8
    # a drone on the tonic that the gesture brings up: the sub the whole thing stands on
    dph = mult(np.full(nt, 33.0 + ((form.root - 33) % 12)), R)
    dr = _drone(dph, 0x30, 7)
    out += (dr * (g * np.exp(-after / (1.8 * R)) * 110).astype(np.int64)) >> 8
    # collapse: the byte sheds bits as the counter stops
    bits = params["outbits"] + np.minimum(4, after * 5 // int(2.5 * R))
    arc = (0.35 + 0.65 * g) * np.exp(-after / (1.5 * R))  # louder as it rises, falling with the counter
    out = (out * (256 * arc).astype(np.int64)) >> 8
    out = shed(np.clip(out, -128, 127), bits)
    out = np.clip(out, -128, 127)
    hold = params["hold"]
    idx = (np.minimum(np.arange(n_all) * R / sr / hold, nt - 1).astype(np.int64) * hold)
    y = out[np.minimum(idx, nt - 1)] / 128.0
    # start clean
    f = int(0.02 * sr)
    y[:f] *= np.linspace(0, 1, f)
    b_, a_ = signal.butter(1, 20 / (sr / 2), "high")
    y = signal.lfilter(b_, a_, y)
    return 0.9 * y / max(1e-9, np.abs(y[: sec.n]).max())


def render_section(sec, form, params, roll):
    """Hum, whistle and noise sections: see the block comment above. Deterministic per roll; up to sec.n + 4 s long."""
    if sec.kind == "noise":
        return _noise(sec, form, params, roll)
    return _tonal(sec, form, params, roll, sec.kind == "whistle")


def _hit(h, p, rng, sr):  # fallback voices are not used: render_loop does the work
    return np.zeros(int(0.01 * sr))


PALETTE = sketch.Palette(
    name="formula",
    blurb="8-bit drums made only from one-line formulas: stepped kicks, rasping snares, glittering hats, a buzz halfway. Roll 2 plays it double-time and crunchier. Hums and whistles become integer-arithmetic melodies over a bit-masked drone; the noise becomes a formula that runs wild and stops.",
    hits={"kick": _hit, "snare": _hit, "hat": _hit},
    phrase=lambda c, p, rng, sr: np.zeros(len(c.f)),
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
PALETTE.render_section = render_section
