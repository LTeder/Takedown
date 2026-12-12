"""The whole take as a piece.

    uv run python sketches/form.py TAKE.wav --palettes formula pulsar:2 prepared:2 breath [--bars 36] [--out DIR]
    uv run python sketches/form.py TAKE.wav --from-form out/sketches/TAKE-form/form.pkl --palettes formula
    uv run python sketches/form.py TAKE.wav --from-form ... --piece "mix=beat:formula:2/pulsar:2;hum:breath;whistle:pulsar:2;noise:chaos:2"

The verdict on the six-idea loops: several renders worth using, but "I'm getting tired of
this beat and wish there were some more abstract sections". The loops
played two bars of a 179 s take. The take itself is a suite: beatboxed
stretches with different patterns, hummed phrases, low hums with sparse
kicks, a whistle and a dense noise passage. A piece follows that arc,
compressed to about 36 bars at the performed tempo, so the abstract
sections come from what the founder performed, not from invention, and the
performance still drives every section.

How (all lens-like decisions; evidence is untouched):

- **Sections.** Each 200 Hz frame is labelled from the evidence: *gap*
  when the loudest frame within 1 s is under 15 dB above the floor; *hum*
  or *whistle* when 40% of the surrounding second is pitched (whistle above
  500 Hz, smoothed over a second); *noise* when hits run at 6.5 a second or
  more over 4 s; *beat* at 1.5 a second or more over 2 s. Runs shorter than
  4 s join the section they touch; gaps of a second or more split sections,
  but sections of one kind less than 3 s apart join again (a breath between
  hummed phrases). A beat stretch longer than 40 s splits into parts of
  about 30 s, so a long beatboxed passage gives two or more patterns, not
  one looped. The thresholds were read off the founder's take; another take may
  need others.
- **Bars.** Each section gets bars in proportion to its length, beat
  sections at half weight (their patterns repeat; the founder asked for
  more of the abstract), scaled so the piece is about `--bars` long (at
  least 2; beat sections at least 4 and an even number, since patterns
  are 2 bars and a pattern that changes every 2 bars sounds restless). An
  abstract section plays its material at no less than 0.75 of the take's
  speed: when its bars are shorter than that allows, it keeps the window
  with the most pitched frames (hum, whistle) or hits (noise), so a
  melody is cropped, not rushed. Everything in a section is time-scaled by
  one factor.
- **Beat sections** get their own pattern: beat tracking and the 2-bar
  window score of `loop.py`, run inside that section, with its own
  snare/hat split by backbeat, its best window as the pattern and the next
  best at least 2 bars away as the fill (last 2 bars, when there are 4 or
  more). The score here (`groove`) prefers a groove to a flurry: loop.py's
  sums every on-grid hit, so the densest window won, and on the founder's
  take that put 27 hits with 20 snares into one pattern. Dense windows
  still turn up as fills, which makes them builds. The whole piece
  shares one tempo and swing, from the strongest beat section. The bassline
  (the take's most melodic 10 s, in its key) is spread over each beat
  section as in loop.py. Each beat section is a `loop.Loop` of its own
  length, so every palette's `render_loop` renders it.
- **Abstract sections** (hum, whistle, noise) carry the section's notes
  (snapped to the key, and as sung), its pitch contour and level above the
  floor on the 200 Hz grid, its hits, and the take's audio over the span.
  A palette renders them with `render_section(section, form, params, roll)`.
  `fit` is that audio time-stretched to the section (Rubber Band through
  pedalboard, pitch kept), so it lines up with the notes; the mouth
  reference plays it.

A piece names a palette and rolls per section kind. `--palettes NAME[:LEAD]`
makes one piece per palette: abstract sections play roll LEAD (default 1),
beat sections alternate LEAD and the other roll, since the founder heard the
second rolls as the new ones. Tails ring on into the next section for up to
4 s. A section more than 6 dB from the piece's median section level is
pulled to within 6 dB, so none disappears or blasts; that is a static gain
per section, for listening, like the final loudness match.

Writes `<piece>.wav` (loudness-matched), `mouth.wav` (the founder's own
material in the same form: their hits in each beat section, the take itself,
time-stretched to fit, at each abstract section), `form.pkl` (reuse with `--from-form`),
`piece_loop.pkl` (the whole piece as a `Loop`, for `measure.py --loop`),
`form.json` (the sections) and `index.html`.
"""

from __future__ import annotations

import argparse
import json
import pickle
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pedalboard
from scipy import ndimage
from scipy.io import wavfile

import loop as lp
import precheck
import render
import sketch

FRAME_HZ = lp.FRAME_HZ
KINDS = ("beat", "hum", "whistle", "noise")
WHISTLE_HZ = 500.0
NOISE_RATE = 7.0  # hits per second, over 4 s (the founder's densest beatbox peaks at 6.5, the noise passage averages 7.3)
BEAT_RATE = 1.5  # hits per second, over 2 s
MIN_SECTION_S = 4.0
SPLIT_GAP_S = 1.0
MERGE_GAP_S = 3.0  # sections of one kind closer than this become one (a breath between hummed phrases)
BEAT_PART_S = 30.0  # beat stretches longer than 40 s split into parts of about this, each with its own pattern
BEAT_WEIGHT = 0.5  # beat sections get bars at this weight per second, abstract ones at 1
MIN_SCALE = 0.75  # abstract material plays at no less than this speed; longer sections are cropped
TAIL_S = 4.0
LEVEL_SPREAD_DB = 6.0

# What a piece does with the abstract sections, for the listening page (the palettes' own blurbs describe their loops).
PIECE_BLURBS = {
    "breath": "Your hums and whistle become a breathing chord pad that follows your melody, struck by a few deep thumps "
              "or chimes on long notes. The noise section churns and collapses.",
    "formula": "Your hums and whistle turn into crunchy, buzzing melodies over a low drone that swells with your breath; "
               "the noise section then runs wild and winds down to a stop.",
    "pulsar": "In the hum and whistle parts your voice becomes a buzzing pulse-tone that slows into soft ticks between "
              "phrases, over a slow chord pad; the noise part is a tuned, flickering swarm.",
    "prepared": "Hummed notes are bowed on prepared piano strings with chords swelling underneath, the whistle becomes "
                "chiming coins and bolts, and the noise rattles screws and coins over a buzzing string bed.",
    "chaos": "Hums and the whistle become slowly swelling chord drones that follow your melody; the noise passage becomes "
             "one crackling gesture that settles into a ringing open fifth.",
    "mix": "Each kind of section from the idea that suited it: beats from formula and pulsar in turn, hums as the breath "
           "pad, the whistle as prepared-piano coins, the noise as chaos settling into an open fifth.",
}


@dataclass
class Note:
    start: int  # samples from the section's start
    end: int
    midi: int  # snapped to the key
    pitch: float  # as sung, fractional MIDI
    vel: float  # 0..1, loudness above the floor
    brt: float  # 0..1, brightness in harmonic units
    slot: int  # nearest 16th of the section's grid


@dataclass
class Section:
    kind: str  # beat, hum, whistle or noise
    src: tuple  # (start, end) samples in the take
    start: int  # sample in the piece where it starts
    n: int  # length in samples, whole bars
    bars: int
    scale: float  # piece time per take time; under 1 is compressed
    loop: lp.Loop | None = None  # beat sections: their own pattern, `bars` long
    notes: list = field(default_factory=list)  # Notes (hum and whistle; noise may have a few)
    hits: list = field(default_factory=list)  # LoopHits in the span, samples from the section's start
    contour: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))  # fractional MIDI per 200 Hz frame, NaN unpitched
    level: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))  # dB above the take's floor per 200 Hz frame
    audio: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))  # the take over `src`, not time-scaled
    fit: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))  # abstract sections: `audio` time-stretched to `n`, pitch kept
    info: dict = field(default_factory=dict)


@dataclass
class Form:
    sr: int
    n: int  # total samples
    bpm: float
    swing: float
    key: str
    root: int
    scale: tuple  # scale degrees, loop.MAJOR or loop.MINOR
    floor_db: float
    sections: list
    take: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))

    @property
    def sixteenth(self) -> float:
        return 60.0 / self.bpm / 4


# ------------------------------------------------------------------ sections


def labels(fr: np.ndarray, hits: list[dict], tonal: np.ndarray, floor: float) -> np.ndarray:
    n = len(fr)
    rate = np.zeros(n)
    for h in hits:
        rate[min(n - 1, int(round(h["t"] * FRAME_HZ)))] += 1
    rate2 = np.convolve(rate, np.ones(2 * FRAME_HZ) / 2.0, "same")
    rate4 = np.convolve(rate, np.ones(4 * FRAME_HZ) / 4.0, "same")
    tf = np.convolve(tonal.astype(float), np.ones(FRAME_HZ) / FRAME_HZ, "same")
    f0 = np.where(tonal, fr["f0_hz"], np.nan)
    idx = np.flatnonzero(np.isfinite(f0))
    f0s = np.interp(np.arange(n), idx, np.log(f0[idx])) if idx.size else np.zeros(n)
    f0s = np.exp(ndimage.median_filter(f0s, FRAME_HZ + 1, mode="nearest"))
    quiet = ndimage.maximum_filter1d(fr["loudness_db"], FRAME_HZ) < floor + 15
    out = np.full(n, "gap", dtype=object)
    out[rate2 >= BEAT_RATE] = "beat"
    out[rate4 >= NOISE_RATE] = "noise"
    pitched = tf > 0.4
    out[pitched] = np.where(f0s[pitched] > WHISTLE_HZ, "whistle", "hum")
    out[quiet] = "gap"
    return out


def segment(lab: np.ndarray) -> list[tuple[str, int, int]]:
    """Runs of labels as (kind, start frame, end frame); short runs join a neighbour, gaps split."""
    runs: list[list] = []
    for i, k in enumerate(lab):
        if runs and runs[-1][0] == k:
            runs[-1][2] = i + 1
        else:
            runs.append([k, i, i + 1])
    # short gaps between two runs of one kind close up
    merged: list[list] = []
    for r in runs:
        if merged and r[0] != "gap" and len(merged) >= 2 and merged[-1][0] == "gap" \
                and merged[-1][2] - merged[-1][1] < SPLIT_GAP_S * FRAME_HZ and merged[-2][0] == r[0]:
            merged.pop()
            merged[-1][2] = r[2]
        elif merged and merged[-1][0] == r[0]:
            merged[-1][2] = r[2]
        else:
            merged.append(list(r))
    # short sounding runs join the sounding run they touch (the previous one first)
    out: list[list] = []
    for r in merged:
        short = r[2] - r[1] < MIN_SECTION_S * FRAME_HZ
        if r[0] != "gap" and short and out and out[-1][0] != "gap" and out[-1][2] == r[1]:
            out[-1][2] = r[2]
        else:
            out.append(r)
    for i in range(len(out) - 1, 0, -1):  # a short first run of a pair joins the next
        a, b = out[i - 1], out[i]
        if a[0] != "gap" and b[0] != "gap" and a[2] == b[1] and a[2] - a[1] < MIN_SECTION_S * FRAME_HZ:
            b[1] = a[1]
            out.pop(i - 1)
    secs = [(k, s, e) for k, s, e in out if k != "gap" and e - s >= MIN_SECTION_S * FRAME_HZ]
    return consolidate(secs)


def consolidate(secs: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Join sections of one kind under MERGE_GAP_S apart; split long beat stretches into parts."""
    joined: list[list] = []
    for k, s, e in secs:
        if joined and joined[-1][0] == k and s - joined[-1][2] < MERGE_GAP_S * FRAME_HZ:
            joined[-1][2] = e
        else:
            joined.append([k, s, e])
    out = []
    for k, s, e in joined:
        parts = max(1, int(round((e - s) / FRAME_HZ / BEAT_PART_S))) if k == "beat" and e - s > 40 * FRAME_HZ else 1
        edges = np.linspace(s, e, parts + 1).astype(int)
        out += [(k, int(a), int(b)) for a, b in zip(edges[:-1], edges[1:])]
    return out


def notes_between(fr: np.ndarray, tonal: np.ndarray, floor: float, a: int, b: int) -> list[tuple]:
    """(start s, end s, midi float, brightness, velocity) of the pitched runs in frames [a, b)."""
    st = 69 + 12 * np.log2(np.clip(fr["f0_hz"], 20, None) / 440)
    st = ndimage.median_filter(st, 11, mode="nearest")
    ch, loud = fr["centroid_harm"], fr["loudness_db"]
    notes = []
    for s, e in render.runs_of(tonal[a:b]):
        s, e = s + a, e + a
        cut, ref, k = [s], st[s], s
        while k < e:
            if abs(st[k] - ref) > 0.8 and k + 16 <= e and np.all(np.abs(st[k : k + 16] - st[k]) < 0.8):
                cut.append(k)
                ref = st[k]
            k += 1
        cut.append(e)
        for p, q in zip(cut[:-1], cut[1:]):
            if q - p >= 16:
                c = ch[p:q]
                c = c[np.isfinite(c) & (c > 0)]
                brt = float(np.clip((np.log2(np.median(c)) - 1) / 3, 0, 1)) if c.size else 0.5
                vel = float(np.clip((np.percentile(loud[p:q], 90) - floor - 10) / 40, 0, 1))
                notes.append((p / FRAME_HZ, q / FRAME_HZ, float(np.median(st[p:q])), brt, vel))
    return notes


def bassline(notes: list[tuple], root: int, scale: tuple, hits: list, bars: int, six: float, sr: int) -> list:
    """loop.py's bassline: the notes spread over `bars`, plucked on every kick and note change."""
    if len(notes) < 2:
        return []
    mids = [lp.snap(m, root, scale) for _, _, m, *_ in notes]
    shift = 12 * round((np.median(mids) - 41.5) / 12)
    mids = [int(m - shift) for m in mids]
    lens = np.array([e - s for s, e, *_ in notes])
    bounds = np.r_[0, np.cumsum(lens) / lens.sum()] * bars * 16
    kicks = sorted({h.slot for h in hits if h.role == "kick"})
    trig = sorted(set(kicks) | {int(round(v)) for v in bounds[:-1]})
    out = []
    for i, s in enumerate(trig):
        k = int(np.clip(np.searchsorted(bounds, s, side="right") - 1, 0, len(notes) - 1))
        nxt = trig[i + 1] if i + 1 < len(trig) else bars * 16
        start = int(round(s * six * sr))
        end = int(round((s + min(nxt - s, 4)) * six * sr - 0.012 * sr))
        kick = [h.vel for h in hits if h.slot == s and h.role == "kick"]
        out.append(lp.BassNote(start=start, end=max(start + int(0.03 * sr), end), midi=mids[k],
                               vel=float(kick[0]) if kick else 0.75, brt=notes[k][3]))
    return out


def beat_analysis(fr_n: int, hits: list[dict], s: int, e: int):
    """Beat tracking inside frames [s, e): (score, pattern start, grid, hits, bpm), or None."""
    rh = [h for h in hits if s <= h["t"] * FRAME_HZ < e]
    if len(rh) < 8:
        return None
    env = lp.pulse(rh, fr_n)[s:e]
    beats = lp.track_beats(env, lp.beat_period(env)) + s
    if len(beats) < 10:
        return None
    grid = lp.sixteenths(beats)
    scored = [(lp.window_score(rh, grid, b), b) for b in range(0, len(beats) - 9)]
    sc, b = max(scored)
    bpm = 60.0 * FRAME_HZ / float(np.mean(np.diff(grid[4 * b : 4 * b + 33])) * 4)
    return sc, b, grid, rh, bpm, scored


def groove(pattern: list[dict], score: float) -> float:
    """loop.window_score, made to prefer a groove over a flurry: hits past 18 in the 2 bars count against it,
    and up to 2 downbeat kicks and 4 backbeat snares count for it (a window with fewer than 2 kicks loses 3)."""
    n = len(pattern)
    downs = sum(q["hit"]["role"] == "kick" and q["slot"] % 16 == 0 for q in pattern)
    kicks = sum(q["hit"]["role"] == "kick" for q in pattern)
    backs = sum(q["hit"]["role"] == "snare" and q["slot"] % 8 == 4 for q in pattern)
    return score - 0.6 * max(0, n - 18) + 1.5 * min(downs, 2) + 1.0 * min(backs, 4) + (0.0 if kicks >= 2 else -3.0)


def place_pattern(pat: list[dict], fill: list[dict], bars: int, swing: float, six: float, x: np.ndarray, sr: int) -> list:
    out = []
    for bar in range(0, bars, 2):
        src = fill if (bars >= 4 and bar == bars - 2) else pat
        for p in src:
            slot = bar * 16 + p["slot"]
            dev = (swing if p["slot"] % 2 else 0.0) + 0.5 * (p["dev"] - (swing if p["slot"] % 2 else 0.0))
            h = p["hit"]
            dur = float(min(h["dur"], 4 * six))
            out.append(lp.LoopHit(sample=max(0, int(round((slot + dev) * six * sr))), src=int(h["sample"]), role=h["role"],
                                  vel=h["vel"], bright=h["bright"], dur=dur, slot=slot, mouth=lp.mouth_of(x, sr, int(h["sample"]), dur)))
    return out


def best_window(kind: str, s: int, e: int, w: int, tonal: np.ndarray, hits: list[dict]) -> tuple[int, int]:
    """The `w`-frame window of [s, e) with the most pitched frames (hum, whistle) or hits (noise)."""
    v = np.zeros(e - s)
    if kind == "noise":
        for h in hits:
            f = int(round(h["t"] * FRAME_HZ)) - s
            if 0 <= f < len(v):
                v[f] += 1
    else:
        v = tonal[s:e].astype(float)
    c = np.r_[0, np.cumsum(v)]
    a = int(np.argmax(c[w:] - c[: len(c) - w]))
    return s + a, s + a + w


def resample_frames(v: np.ndarray, s: int, e: int, frames: int) -> np.ndarray:
    """Values over take frames [s, e) stretched to `frames` frames (NaN stays NaN where the nearest frame is NaN)."""
    pos = s + (np.arange(frames) + 0.5) * (e - s) / max(1, frames)
    near = v[np.clip(np.round(pos).astype(int), 0, len(v) - 1)]
    ok = np.isfinite(v)
    idx = np.flatnonzero(ok)
    smooth = np.interp(pos, idx, v[idx]) if idx.size else np.full(frames, np.nan)
    return np.where(np.isfinite(near), smooth, np.nan)


def build(wav: Path, out: Path, bars_total: int, binary: Path) -> tuple[Form, dict]:
    fr, picked = precheck.analyze(binary, wav, out)
    sr, x = render.read_mono(wav)
    floor = float(np.percentile(fr["loudness_db"][fr["loudness_db"] > -119.9], render.FLOOR_PCT))
    tonal = render.tonal_mask(fr, floor)
    events = render.onset_events(fr, picked, tonal, floor)
    hits = [e for e in events if e["kind"] == "hit"]
    render.assign_roles(hits, x, sr)
    nfr = len(fr)
    raw = segment(labels(fr, hits, tonal, floor))
    if not raw:
        raise SystemExit("no sections found")

    # one tempo and swing for the piece, from the strongest beat section
    beat_info = {i: beat_analysis(nfr, hits, s, e) for i, (k, s, e) in enumerate(raw) if k == "beat"}
    beat_info = {i: v for i, v in beat_info.items() if v is not None}
    for i, (k, s, e) in enumerate(raw):
        if k == "beat" and i not in beat_info:
            raw[i] = ("noise", s, e)  # no steady pulse: treat as texture
    if not beat_info:
        raise SystemExit("no beat section with a steady pulse")
    lead = max(beat_info, key=lambda i: beat_info[i][0])
    _, b, grid, rh, bpm, _ = beat_info[lead]
    lp.split_snare_hat(rh, lp.take_pattern(rh, grid, b), x, sr)
    pat = lp.take_pattern(rh, grid, b)
    odd = [p["dev"] for p in pat if p["slot"] % 2 == 1]
    even = [p["dev"] for p in pat if p["slot"] % 2 == 0]
    swing = float(np.clip((np.median(odd) if odd else 0.0) - (np.median(even) if even else 0.0), -0.1, 0.4))
    six = 60.0 / bpm / 4
    bar_s = 16 * six

    all_notes = lp.hum_notes(fr, tonal)
    for k, s, e in raw:
        if k in ("hum", "whistle"):
            all_notes += [n[:4] for n in notes_between(fr, tonal, floor, s, e) if k == "hum"]
    root, scale = lp.best_key(all_notes) if len(all_notes) >= 2 else (9, lp.MINOR)
    key = f"{lp.NAMES[root]} {'major' if scale == lp.MAJOR else 'minor'}"
    bass_src = lp.hum_notes(fr, tonal)

    durs = np.array([(e - s) / FRAME_HZ * (BEAT_WEIGHT if k == "beat" else 1.0) for k, s, e in raw])
    c = bars_total * bar_s / durs.sum()
    bars = [max(2, int(round(d * c / bar_s))) for d in durs]
    bars = [max(4, bb + (bb % 2)) if k == "beat" else bb for bb, (k, _, _) in zip(bars, raw)]

    sections, start = [], 0
    for (k, s, e), nb in zip(raw, bars):
        n = int(round(nb * bar_s * sr))
        if k != "beat" and n / sr * FRAME_HZ < MIN_SCALE * (e - s):
            s, e = best_window(k, s, e, int(round(n / sr * FRAME_HZ / MIN_SCALE)), tonal, hits)
        src = (int(s * sr / FRAME_HZ), min(len(x), int(e * sr / FRAME_HZ)))
        sc = n / max(1, src[1] - src[0])
        sec = Section(kind=k, src=src, start=start, n=n, bars=nb, scale=sc, audio=x[src[0] : src[1]].copy())
        nfrm = int(round(n / sr * FRAME_HZ))
        st = np.where(tonal, 69 + 12 * np.log2(np.clip(fr["f0_hz"], 20, None) / 440), np.nan)
        sec.contour = resample_frames(st, s, e, nfrm)
        sec.level = resample_frames(fr["loudness_db"] - floor, s, e, nfrm)
        span_hits = [h for h in hits if src[0] <= h["sample"] < src[1]]
        if k == "beat":
            _, bb, g, rhs, _, scored = beat_info[len(sections)]
            note = lp.split_snare_hat(rhs, lp.take_pattern(rhs, g, bb), x, sr)
            gs = [(groove(lp.take_pattern(rhs, g, cc), scv), cc) for scv, cc in scored]
            bb = max(gs)[1]
            p = lp.take_pattern(rhs, g, bb)
            fills = [(gv, cc) for gv, cc in gs if abs(cc - bb) >= 8]
            f = lp.take_pattern(rhs, g, max(fills)[1]) if fills else p
            lh = place_pattern(p, f, nb, swing, six, x, sr)
            sec.loop = lp.Loop(sr=sr, n=n, bpm=bpm, swing=swing, key=key, hits=lh,
                               bass=bassline(bass_src, root, scale, lh, nb, six, sr), take=x)
            sec.info = dict(roles=note, pattern_from_s=round(g[4 * bb] / FRAME_HZ, 2))
        else:
            for t0, t1, m, brt, vel in notes_between(fr, tonal, floor, s, e):
                a = int(round((t0 * sr - src[0]) * sc))
                z = int(round((t1 * sr - src[0]) * sc))
                sec.notes.append(Note(start=a, end=max(a + int(0.03 * sr), z), midi=lp.snap(m, root, scale), pitch=m,
                                      vel=vel, brt=brt, slot=int(round(a / (six * sr)))))
            fit = pedalboard.time_stretch(sec.audio[None].astype(np.float32), sr, stretch_factor=1 / sc)[0].astype(float)
            sec.fit = np.pad(fit, (0, max(0, n - len(fit))))[:n]
        for h in span_hits:
            smp = int(round((h["sample"] - src[0]) * sc))
            dur = float(min(h["dur"], 4 * six))
            sec.hits.append(lp.LoopHit(sample=smp, src=int(h["sample"]), role=h["role"], vel=h["vel"], bright=h["bright"],
                                       dur=dur, slot=int(round(smp / (six * sr))), mouth=lp.mouth_of(x, sr, int(h["sample"]), dur)))
        sections.append(sec)
        start += n
    form = Form(sr=sr, n=start, bpm=bpm, swing=swing, key=key, root=root, scale=scale, floor_db=floor,
                sections=sections, take=x)
    info = dict(bpm=round(bpm, 2), swing_16ths=round(swing, 3), key=key, floor_db=round(floor, 1),
                bars=sum(bars), seconds=round(start / sr, 1),
                sections=[dict(kind=sc.kind, bars=sc.bars, take_s=[round(sc.src[0] / sr, 1), round(sc.src[1] / sr, 1)],
                               piece_s=round(sc.start / sr, 2), scale=round(sc.scale, 2), notes=len(sc.notes),
                               hits=len(sc.loop.hits) if sc.loop else len(sc.hits), **sc.info) for sc in sections])
    return form, info


# ------------------------------------------------------------------ render


def mono(y) -> np.ndarray:
    y = np.asarray(y, float)
    if y.ndim == 2:
        y = y.mean(axis=0) if y.shape[0] <= 2 else y.mean(axis=1)
    return np.nan_to_num(y)


def parse_piece(text: str) -> tuple[str, dict]:
    """"name=KIND:PAL[:ROLL][/PAL[:ROLL]...];..." with KIND beat, hum, whistle, noise or * (the rest).

    The palette/roll pairs of a kind take turns over that kind's sections:
    "beat:formula:2/pulsar:2" plays the first beat section with formula
    roll 2, the second with pulsar roll 2, the third with formula again.
    """
    name, _, body = text.partition("=")
    spec = {}
    for part in filter(None, body.split(";")):
        kind, _, rest = part.partition(":")
        turns = []
        for t in rest.split("/"):
            pal, _, roll = t.partition(":")
            turns.append((pal, int(roll) if roll else 1))
        spec[kind] = turns
    return name, spec


def palette_piece(text: str) -> tuple[str, dict]:
    """"NAME[:LEAD]": abstract sections at roll LEAD, beat sections alternating LEAD and the other roll."""
    pal, _, lead = text.partition(":")
    r = int(lead) if lead else 1
    return pal, {"beat": [(pal, r), (pal, 2 if r == 1 else 1)], "*": [(pal, r)]}


def render_piece(form: Form, spec: dict, pals: dict, only: set | None = None) -> np.ndarray:
    """The piece `spec` describes; with `only`, sections of other kinds are silent."""
    sr = form.sr
    tail = int(TAIL_S * sr)
    parts, count = [], {}
    for sec in form.sections:
        turns = spec.get(sec.kind) or spec["*"]
        i = count.get(sec.kind, 0)
        count[sec.kind] = i + 1
        pname, roll = turns[i % len(turns)]
        pal = pals[pname]
        params = pal.params(None if roll == 1 else np.random.default_rng([zlib.crc32(pal.name.encode()), roll]))
        if only is not None and sec.kind not in only:
            y = np.zeros(sec.n)
        elif sec.kind == "beat":
            y = mono(pal.render_loop(sec.loop, params, roll))
        else:
            fn = getattr(pal, "render_section", None)
            if fn is None:
                print(f"  {pname} has no render_section: {sec.kind} section at {sec.start / sr:.1f} s is silent")
                y = np.zeros(sec.n)
            else:
                y = mono(fn(sec, form, params, roll))
        y = y[: sec.n + tail].copy()
        if len(y) > sec.n:  # the tail rings on, fading over its last half
            k = len(y) - sec.n
            y[sec.n + k // 2 :] *= np.cos(np.linspace(0, np.pi / 2, k - k // 2)) ** 2
        parts.append((sec, y))
    rms = np.array([np.sqrt(np.mean(y[: sec.n] ** 2)) + 1e-12 for sec, y in parts])
    ref = float(np.median(rms))
    out = np.zeros(form.n + tail)
    for (sec, y), r in zip(parts, rms):
        g = float(np.clip(ref / r, 10 ** (-LEVEL_SPREAD_DB / 20), 10 ** (LEVEL_SPREAD_DB / 20))) if r > 1e-9 else 1.0
        out[sec.start : sec.start + len(y)] += y * g
    return out


def mouth_piece(form: Form) -> np.ndarray:
    """The founder's own material in the form: their hits in beat sections, the take itself elsewhere."""
    sr = form.sr
    out = np.zeros(form.n + int(TAIL_S * sr))
    for sec in form.sections:
        if sec.kind == "beat":
            y = lp.mouth_kit(sec.loop)
        else:
            y = sec.fit.copy()
            f = min(len(y) // 4, int(0.05 * sr))
            if f:
                y[:f] *= np.linspace(0, 1, f)
                y[-f:] *= np.linspace(1, 0, f)
        out[sec.start : sec.start + len(y)] += y / (np.abs(y).max() + 1e-9) * 0.8
    return out


def piece_loop(form: Form) -> lp.Loop:
    """The whole piece as one Loop (every hit and note in piece time), for measure.py."""
    hits, bass = [], []
    six_s = form.sixteenth * form.sr
    for sec in form.sections:
        src = sec.loop.hits if sec.loop else sec.hits
        for h in src:
            hits.append(lp.LoopHit(sample=sec.start + h.sample, src=h.src, role=h.role, vel=h.vel, bright=h.bright,
                                   dur=h.dur, slot=int(round((sec.start + h.sample) / six_s)), mouth=h.mouth))
        for b in sec.loop.bass if sec.loop else []:
            bass.append(lp.BassNote(start=sec.start + b.start, end=sec.start + b.end, midi=b.midi, vel=b.vel, brt=b.brt))
        for nt in sec.notes:
            bass.append(lp.BassNote(start=sec.start + nt.start, end=sec.start + nt.end, midi=nt.midi, vel=nt.vel, brt=nt.brt))
    return lp.Loop(sr=form.sr, n=form.n, bpm=form.bpm, swing=form.swing, key=form.key, hits=hits, bass=bass, take=form.take)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("wav", type=Path)
    ap.add_argument("--palettes", nargs="*", default=[], metavar="NAME[:LEAD]")
    ap.add_argument("--piece", nargs="*", default=[], metavar="NAME=KIND:PAL[:ROLL][/PAL[:ROLL]];...")
    ap.add_argument("--bars", type=int, default=36, help="about how long the piece is")
    ap.add_argument("--only", nargs="*", choices=KINDS, help="render only these section kinds (the rest silent), to work on them")
    ap.add_argument("--out", type=Path, help="default: research/out/sketches/<take>-form/")
    ap.add_argument("--bin", type=Path, default=precheck.DEFAULT_BIN)
    ap.add_argument("--from-form", type=Path, metavar="FORM.pkl")
    args = ap.parse_args()
    out = args.out or precheck.OUT / f"{args.wav.stem}-form"
    out.mkdir(parents=True, exist_ok=True)
    if args.from_form:
        with args.from_form.open("rb") as f:
            form, info = pickle.load(f)
    else:
        if not args.bin.exists():
            raise SystemExit(f"{args.bin} not found: run `cargo build --release -p takedown-cli` first")
        form, info = build(args.wav, out, args.bars, args.bin)
        tmp = out / "form.pkl.tmp"  # written whole, then renamed: other runs may be reading it
        with tmp.open("wb") as f:
            pickle.dump((form, info), f)
        tmp.replace(out / "form.pkl")
    (out / "form.json").write_text(json.dumps(info, indent=1))
    with (out / "piece_loop.pkl").open("wb") as f:
        pickle.dump((piece_loop(form), info), f)
    sr = form.sr
    print(f"{args.wav.name}: {info['bpm']} BPM, swing {info['swing_16ths']}, {info['key']}, "
          f"{info['bars']} bars, {info['seconds']} s")
    for s in info["sections"]:
        print(f"  {s['piece_s']:6.1f} s  {s['kind']:8s} {s['bars']:2d} bars  from take {s['take_s'][0]:6.1f}-{s['take_s'][1]:6.1f} s"
              f"  x{s['scale']:.2f}  {s['notes']} notes, {s['hits']} hits")

    pieces = [palette_piece(p) for p in args.palettes] + [parse_piece(p) for p in args.piece]
    names = sorted({pal for _, spec in pieces for turns in spec.values() for pal, _ in turns})
    pals = lp.load_palettes(names) if names else {}
    ref, _ = render.for_listening(mouth_piece(form), sr)
    wavfile.write(out / "mouth.wav", sr, (ref * 32767).astype(np.int16))
    sources = [dict(id="mouth", label="Your take, in this form", palette="", roll=0, file="mouth.wav",
                    blurb="Your own hits in each beat section; your hums, whistle and noise as you performed them elsewhere.")]
    report = [f"{'file':16s} gain dB   <100 Hz  100-1k   1k-8k   >8k"]
    for name, spec in pieces:
        y = render_piece(form, spec, pals, set(args.only) if args.only else None)
        if not np.all(np.isfinite(y)) or np.abs(y).max() == 0:
            print(f"{name}: silent or non-finite, skipped")
            continue
        listen, gain = render.for_listening(y, sr)
        wavfile.write(out / f"{name}.wav", sr, (listen * 32767).astype(np.int16))
        line = f"{name:16s} {gain:+6.1f}   {render.balance(y, sr)}"
        print(line)
        report.append(line)
        used = "; ".join(f"{k if k != '*' else 'the rest'}: " + ", ".join(f"{p} {r}" for p, r in turns) for k, turns in spec.items())
        blurbs = {pals[p].blurb for turns in spec.values() for p, _ in turns}
        blurb = PIECE_BLURBS.get(name) or (" ".join(sorted(blurbs)) if len(blurbs) == 1 else f"Sections: {used}.")
        sources.append(dict(id=name, label=name.capitalize(), palette=name, roll=0, file=f"{name}.wav", blurb=blurb))
    (out / "report.txt").write_text("\n".join(report) + "\n")

    k = max(1, len(ref) // 1600)
    blk = ref[: len(ref) // k * k].reshape(-1, k)
    scale = float(np.abs(ref).max()) or 1.0
    pl = piece_loop(form)
    data = dict(take=f"{args.wav.stem} as a piece ({info['bpm']:.0f} BPM, {info['key']}, {info['seconds']:.0f} s)",
                duration=len(ref) / sr, sources=sources,
                peaks=[[round(float(a) / scale, 3), round(float(b) / scale, 3)] for a, b in zip(blk.min(1), blk.max(1))],
                tonal=[[round(s.start / sr, 3), round((s.start + s.n) / sr, 3)] for s in form.sections if s.kind != "beat"],
                hits=[[round(h.sample / sr, 3), h.role] for h in pl.hits])
    print(f"open {render.write_page(out, data, legend='abstract section (from your hums, whistle and noise)')}")


if __name__ == "__main__":
    import form  # run as the importable module, so pickled Sections load anywhere as `form.Section`

    form.main()
