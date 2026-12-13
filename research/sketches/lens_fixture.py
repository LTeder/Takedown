"""The lens parity fixture: a synthetic take, and what the sketches' lens makes of it.

    uv run python sketches/lens_fixture.py [--out ../crates/lens/tests/fixtures/lens.json]
    uv run python sketches/lens_fixture.py --wav take.wav     # only the take, for listening or analysis

Synthesises a beatboxed take from a counter-based hash, so the Rust test
(`crates/lens/tests/common/mod.rs`) rebuilds the same samples and no audio
is committed: six bars at 104 BPM with the odd 16ths a fifth of a 16th late
(kick, snare, hat and ghost snares, the last two bars a busier fill), then a
hummed phrase of five notes with a consonant inside it, four quiet clicks, a
noise bed with bursts on it, and four sparser bars at 92 BPM, all over the
room's noise and a fan's steady 100 Hz tone. The fan raises the loudness floor
but not the high bands' floors, so a quiet click is picked and then dropped
for peaking under 18 dB above the floor; small bursts on the bed are dropped
for being weak in both strength and rise. It runs `takedown analyze` on the take, then the lens of
`render.py` and `loop.py` step by step, in the order `loop.extract` runs it,
and writes each intermediate the Rust lens is compared with, the hum's notes, key and bass among them. The sketch's own
`loop.extract` is run too, and must agree with the step-by-step result.

Needs `cargo build --release -p takedown-cli` first. The synthesis is pure
arithmetic on integers and doubles (sin and exp are the only library calls),
so the Rust rebuild matches it to the last bit or within an ulp.
"""

from __future__ import annotations

import argparse
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from scipy.io import wavfile

import loop as lp
import precheck
import render

HERE = Path(__file__).resolve().parent
FORMAT = "takedown-lens-fixture"
VERSION = 1
SR = 48_000
SECONDS = 36.0
BPM = 104.0
SWING = 0.2  # 16ths
BEAT_START_S = 1.0
ROOM = 0.001  # room noise, uniform in +/- this
FAN_HZ, FAN = 100.0, 0.03  # a steady low tone under everything, as a fan puts in a room
MASK = (1 << 64) - 1

# One bar per row: (slot, role, base velocity). Bars 4 and 5 are the fill.
A1 = [(0, "kick", 1.0), (2, "hat", 0.6), (4, "snare", 0.9), (6, "hat", 0.55), (8, "kick", 0.85), (10, "hat", 0.6),
      (11, "kick", 0.7), (12, "snare", 0.9), (14, "hat", 0.55)]
A2 = [(0, "kick", 1.0), (2, "hat", 0.6), (4, "snare", 0.9), (6, "hat", 0.55), (7, "kick", 0.75), (10, "hat", 0.6),
      (12, "snare", 0.9), (14, "hat", 0.55), (15, "snare", 0.35)]
A3 = [(0, "kick", 1.0), (2, "hat", 0.6), (4, "snare", 0.9), (6, "hat", 0.55), (8, "kick", 0.85), (9, "snare", 0.3),
      (10, "hat", 0.6), (11, "kick", 0.7), (12, "snare", 0.9), (14, "hat", 0.55)]
B1 = [(0, "kick", 1.0), (2, "hat", 0.6), (3, "kick", 0.8), (4, "snare", 0.9), (6, "hat", 0.55), (8, "kick", 0.85),
      (10, "hat", 0.6), (12, "snare", 0.9), (13, "snare", 0.5), (14, "hat", 0.55)]
B2 = [(0, "kick", 1.0), (2, "hat", 0.6), (4, "snare", 0.9), (7, "snare", 0.45), (10, "kick", 0.8), (12, "snare", 0.9),
      (14, "snare", 0.6), (15, "snare", 0.7)]
BARS = [A1, A2, A3, A2, B1, B2]
HUM_START_S = 15.6
HUM = [(110.0, 0.8), (130.81, 0.8), (164.81, 0.8), (146.83, 0.8), (110.0, 1.2)]  # (Hz, seconds)
HUM_GAP_S = 0.06
CONSONANT_S = 18.0  # a "t" inside the fourth note
CLICKS = [(20.0, 0.4), (20.4, 0.3), (20.8, 0.2), (21.2, 0.1)]  # (s, velocity of a hat)
BED_START_S, BED_S, BED = 21.6, 2.3, 0.02  # a noise bed: start, length, level
BURSTS_DB = [6, 7, 8, 9, 10, 11, 12]  # 30 ms bursts over the bed, 0.3 s apart from 0.2 s in
SECOND_START_S, SECOND_BPM = 24.5, 92.0  # four straight bars of a sparser beat
SECOND = [(0, "kick", 1.0), (2, "hat", 0.6), (4, "snare", 0.9), (8, "kick", 0.85), (10, "hat", 0.6), (12, "snare", 0.9)]


def splitmix64(z: np.ndarray) -> np.ndarray:
    z = z + np.uint64(0x9E3779B97F4A7C15)
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return z ^ (z >> np.uint64(31))


def noise(stream: int, n: int) -> np.ndarray:
    """Uniform in [-1, 1): value i of a stream is a hash of (stream, i)."""
    with np.errstate(over="ignore"):
        z = splitmix64((np.uint64(stream) << np.uint64(32)) + np.arange(n, dtype=np.uint64))
    return 2.0 * ((z >> np.uint64(11)).astype(np.float64) * 2.0**-53) - 1.0


def kick(vel: float, stream: int) -> np.ndarray:
    n = np.arange(int(0.15 * SR))
    t = n / SR
    phase = 2 * math.pi * (50 * t + 110 * 0.03 * (1 - np.exp(-t / 0.03)))
    y = 0.8 * vel * np.sin(phase) * np.exp(-t / 0.035)
    y[:96] += 0.25 * vel * noise(stream, 96) * np.exp(-n[:96] / 12)
    return y


def snare(vel: float, stream: int) -> np.ndarray:
    """A tone at 330 Hz and noise shaped to sit between 1 and 8 kHz: a triangle low-pass with its null at
    8 kHz, then a first difference."""
    size = int(0.2 * SR)
    t = np.arange(size) / SR
    w = noise(stream, size)
    a = np.zeros(size)
    for k in range(6):
        a[k:] = a[k:] + w[: size - k]
    b = np.zeros(size)
    for k in range(6):
        b[k:] = b[k:] + a[: size - k]
    c = b - np.r_[0.0, b[:-1]]
    return vel * (0.25 * np.sin(2 * math.pi * 330 * t) * np.exp(-t / 0.05) + 0.08 * c * np.exp(-t / 0.07))


def hat(vel: float, stream: int) -> np.ndarray:
    """Noise through a second difference: most of its energy above 8 kHz."""
    size = int(0.08 * SR)
    t = np.arange(size) / SR
    w = noise(stream, size)
    h = w - 2 * np.r_[0.0, w[:-1]] + np.r_[0.0, 0.0, w[:-2]]
    return 0.12 * vel * h * np.exp(-t / 0.018)


def hum_note(hz: float, seconds: float) -> np.ndarray:
    size = int(seconds * SR)
    n = np.arange(size)
    t = n / SR
    edge = int(0.04 * SR)
    env = np.ones(size)
    env[:edge] = 0.5 - 0.5 * np.cos(math.pi * n[:edge] / edge)
    env[size - edge :] = env[:edge][::-1]
    y = np.zeros(size)
    for h in range(1, 7):
        y = y + np.sin(2 * math.pi * h * hz * t) / h
    return 0.2 * env * y


def events() -> list[tuple[float, str, float]]:
    """(time s, role, velocity) of every drum event, in the order their streams are numbered."""
    six = 60.0 / BPM / 4
    out = []
    i = 0
    for bar, spec in enumerate(BARS):
        for slot, role, base in spec:
            jitter = float(0.004 * noise(2, i + 1)[i])
            vel = base * (0.92 + 0.08 * float(noise(3, i + 1)[i]))
            t = BEAT_START_S + (bar * 16 + slot + (SWING if slot % 2 else 0.0)) * six + jitter
            out.append((t, role, vel))
            i += 1
    out.append((CONSONANT_S, "hat", 0.5))
    out += [(t, "hat", v) for t, v in CLICKS]
    six = 60.0 / SECOND_BPM / 4
    for bar in range(4):
        for slot, role, base in SECOND:
            jitter = float(0.004 * noise(2, i + 1)[i])
            vel = base * (0.92 + 0.08 * float(noise(3, i + 1)[i]))
            out.append((SECOND_START_S + (bar * 16 + slot) * six + jitter, role, vel))
            i += 1
    return out


def burst(db: float, stream: int) -> np.ndarray:
    size = int(0.03 * SR)
    t = np.arange(size) / SR
    return BED * 10 ** (db / 20) * noise(stream, size) * np.exp(-t / 0.01)


def synth() -> tuple[np.ndarray, list[dict]]:
    """The take (float64, to be stored as float32) and the truth: each drum event's start sample and role."""
    size = int(SECONDS * SR)
    x = ROOM * noise(1, size) + FAN * np.sin(2 * math.pi * FAN_HZ * np.arange(size) / SR)
    truth = []
    voices = dict(kick=kick, snare=snare, hat=hat)
    for i, (t, role, vel) in enumerate(events()):
        y = voices[role](vel, 1000 + i)
        s = int(round(t * SR))
        x[s : s + len(y)] += y[: len(x) - s]
        truth.append(dict(sample=s, role=role))
    s = int(round(HUM_START_S * SR))
    for hz, seconds in HUM:
        y = hum_note(hz, seconds)
        x[s : s + len(y)] += y
        s += len(y) + int(round(HUM_GAP_S * SR))
    s = int(round(BED_START_S * SR))
    bed = BED * noise(4, int(BED_S * SR))
    x[s : s + len(bed)] += bed
    truth.append(dict(sample=s, role="noise"))
    for j, db in enumerate(BURSTS_DB):
        y = burst(db, 2000 + j)
        b = int(round((BED_START_S + 0.2 + 0.3 * j) * SR))
        x[b : b + len(y)] += y
        truth.append(dict(sample=b, role="noise"))
    return x, truth


def fingerprint(x32: np.ndarray) -> dict:
    every = 997
    return dict(every=every, values=[float(v) for v in x32[::every]], sum_sq=float(np.sum(x32.astype(np.float64) ** 2)))


def nan_none(v: float):
    return None if not np.isfinite(v) else float(v)


def lens(binary: Path, wav: Path, out: Path, bars_list: tuple[int, ...] = (4, 8, 16)) -> dict:
    """The sketches' lens on `wav`, step by step as `loop.extract` runs it, with a loop of each length in
    `bars_list`."""
    fr, picked = precheck.analyze(binary, wav, out)
    sr, x = render.read_mono(wav)
    floor = float(np.percentile(fr["loudness_db"], render.FLOOR_PCT))
    tonal = render.tonal_mask(fr, floor)
    evs = render.onset_events(fr, picked, tonal, floor)
    hits = [e for e in evs if e["kind"] == "hit"]
    render.assign_roles(hits, x, sr)
    hit_rows = [dict(sample=h["sample"], role=h["role"], low_rise=h["low_rise"], vel=h["vel"], bright=h["bright"])
                for h in hits]
    n = len(fr)

    regions = lp.beat_regions(fr, hits, tonal)
    parts = [q for s, e in regions for q in lp.steady_parts(s, e, hits, n)]
    tracked = []
    best = None
    for s, e in parts:
        rh = [h for h in hits if s <= h["t"] * render.FRAME_HZ < e]
        env = lp.pulse(rh, n)[s:e]
        period = lp.beat_period(env)
        beats = lp.track_beats(env, period) + s
        tracked.append(dict(region=[int(s), int(e)], period=float(period), beats=[float(v) for v in beats]))
        if len(beats) < 10:
            continue
        grid = lp.sixteenths(beats)
        for b in range(0, len(beats) - 9):
            sc = lp.window_score(rh, grid, b)
            if best is None or sc > best[0]:
                best = (sc, b, grid, rh, (s, e))
    if best is None:
        raise SystemExit("the synthetic take has no trackable beat region")
    score, b, grid, rh, region = best
    fills = [(lp.window_score(rh, grid, c), c) for c in range(0, (len(grid) - 1) // 4 - 8) if abs(c - b) >= 8]
    fill_b = max(fills)[1] if fills else b
    first = lp.take_pattern(rh, grid, b)  # the pattern as the first roles placed it, which the split reads
    rest = {id(h) for h in rh if h["role"] != "kick"}
    back = [lp.hf_ratio(x, sr, p["hit"]["sample"]) for p in first if p["slot"] % 8 == 4 and id(p["hit"]) in rest]
    off = [lp.hf_ratio(x, sr, p["hit"]["sample"]) for p in first if p["slot"] % 4 == 2 and id(p["hit"]) in rest]
    note = lp.split_snare_hat(rh, first, x, sr)
    method = "backbeat" if note.startswith("snare by backbeat") else "clusters" if "clusters" in note else "too_few"
    split = dict(method=method, note=note, backbeat_db=float(np.median(back)) if back else None,
                 offbeat_db=float(np.median(off)) if off else None)
    pat = lp.take_pattern(rh, grid, b)
    fill = lp.take_pattern(rh, grid, fill_b)
    bpm = 60.0 * render.FRAME_HZ / float(np.mean(np.diff(grid[4 * b : 4 * b + 33])) * 4)
    odd = [p["dev"] for p in pat if p["slot"] % 2 == 1]
    even = [p["dev"] for p in pat if p["slot"] % 2 == 0]
    swing = float(np.clip((np.median(odd) if odd else 0.0) - (np.median(even) if even else 0.0), -0.1, 0.4))

    six = 60.0 / bpm / 4
    notes = lp.hum_notes(fr, tonal)  # what `loop.extract` reads the hum as
    loops = {}
    for bars in bars_list:
        loop_hits = []
        for bar in range(0, bars, 2):
            src_pat = fill if bar == bars - 2 else pat
            for p in src_pat:
                slot = bar * 16 + p["slot"]
                dev = (swing if p["slot"] % 2 else 0.0) + 0.5 * (p["dev"] - (swing if p["slot"] % 2 else 0.0))
                h = p["hit"]
                loop_hits.append(dict(sample=max(0, int(round((slot + dev) * six * sr))), src=int(h["sample"]),
                                      role=h["role"], vel=float(h["vel"]), bright=float(h["bright"]),
                                      dur=float(min(h["dur"], 4 * six)), slot=int(slot)))
        # the sketch's own run must agree with the steps above
        whole, _ = lp.extract(wav, out, bars, binary)
        if not (abs(whole.bpm - bpm) < 1e-12 and abs(whole.swing - swing) < 1e-12
                and [(h.sample, h.role, h.slot) for h in whole.hits] == [(h["sample"], h["role"], h["slot"]) for h in loop_hits]):
            raise SystemExit(f"the step-by-step lens disagrees with loop.extract at {bars} bars")
        # the hum, the key and the bass of `loop.extract` itself, on the same evidence and the loop's kicks
        loops[str(bars)] = dict(
            n=int(round(bars * 16 * six * sr)), hits=loop_hits,
            hum_notes=[dict(start_s=float(s), end_s=float(e), midi=float(m), brt=float(b)) for s, e, m, b in notes],
            key=whole.key,
            bass=[dict(start=int(b.start), end=int(b.end), midi=int(b.midi), vel=float(b.vel), brt=float(b.brt))
                  for b in whole.bass])

    def slotted(ps):
        return [dict(slot=int(p["slot"]), dev=float(p["dev"]), sample=int(p["hit"]["sample"]), role=p["hit"]["role"])
                for p in ps]


    return dict(
        floor_db=floor,
        frames=n,
        tonal_runs=[[int(a), int(b)] for a, b in render.runs_of(tonal)],
        events=[dict(sample=int(e["sample"]), kind=e["kind"], dur=float(e["dur"]), peak_db=float(e["peak_db"]),
                     bright_hz=nan_none(e["bright_hz"]), tilt=nan_none(e["tilt"])) for e in evs],
        hits=hit_rows,
        regions=[[int(s), int(e)] for s, e in regions],
        tracked=tracked,
        window=dict(region=[int(region[0]), int(region[1])], b=int(b), fill_b=int(fill_b), score=float(score),
                    bpm=float(bpm), swing=swing, pattern_from_s=float(grid[4 * b] / render.FRAME_HZ),
                    fill_from_s=float(grid[4 * fill_b] / render.FRAME_HZ)),
        split=split,
        region_roles=[dict(sample=int(h["sample"]), role=h["role"]) for h in rh],
        pattern=slotted(pat),
        fill=slotted(fill),
        loops=loops,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=HERE.parents[1] / "crates" / "lens" / "tests" / "fixtures" / "lens.json")
    ap.add_argument("--wav", type=Path, help="write only the synthetic take here")
    ap.add_argument("--bin", type=Path, default=precheck.DEFAULT_BIN)
    args = ap.parse_args()
    x, truth = synth()
    x32 = x.astype(np.float32)
    if args.wav:
        wavfile.write(args.wav, SR, x32)
        print(f"wrote {args.wav}: {len(x32) / SR:.1f} s, peak {np.abs(x32).max():.3f}")
        return
    if not args.bin.exists():
        raise SystemExit(f"{args.bin} not found: run `cargo build --release -p takedown-cli` first")
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "lens-fixture.wav"
        wavfile.write(wav, SR, x32)
        result = lens(args.bin, wav, Path(tmp))
    take = dict(sr=SR, seconds=SECONDS, bpm=BPM, swing=SWING, peak=float(np.abs(x32).max()), fingerprint=fingerprint(x32),
                truth=truth)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dict(format=FORMAT, version=VERSION, take=take, **result), indent=0) + "\n")
    w = result["window"]
    roles = {r: sum(h["role"] == r for h in result["hits"]) for r in render.ROLES}
    print(f"{len(result['events'])} events, {len(result['hits'])} hits {roles}; regions {result['regions']}; "
          f"{w['bpm']:.2f} BPM, swing {w['swing']:.3f}, pattern from {w['pattern_from_s']:.2f} s, fill from "
          f"{w['fill_from_s']:.2f} s; {result['split']['note']}; {len(result['loops']['8']['hits'])} hits in 8 bars")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
