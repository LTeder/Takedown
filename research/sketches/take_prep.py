"""Read a take the way the workbench asks: crop, quantise, speed, transpose, then level it.

The result is what every sound world renders from (world_api.py): mono, 48 kHz, -16 LUFS with
render.for_listening's soft clip, the same as the stretches worlds_material.py cuts. Prepared
takes are cached by their source's content and the settings, so moving a world's knob never
prepares the take again.

Quantise cuts the take just before each onset and moves each slice toward the nearest grid
line by `strength` (0 leaves the timing as played, 1 puts every onset on the grid). A slice
moved later leaves a short silence before it; a slice moved earlier cuts the one before it
short. Any run of exact digital silence (a quantise gap, or a gated recording) is filled with
the take's own room tone: the analyser has no brightness or breathiness for a frame with no
signal, and a world fed such frames can fall silent. The tempo is found from the onsets (a lag that best lines them up, with a mild pull
toward 100 BPM) unless one is given. Swing delays every second grid line by a share of a step.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from pedalboard import time_stretch
from scipy.io import wavfile
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402
import world_api  # noqa: E402

SR = 48000
OUT = world_api.ROOT / "out" / "workbench" / "prepared"
GRIDS = {"off": 0.0, "1/4": 1.0, "1/8": 0.5, "1/16": 0.25, "1/8T": 1 / 3, "1/16T": 1 / 6}  # in beats
MIN_S, MAX_S = 2.0, 90.0
MAX_READ_S = 120.0  # the take as read (after speed): what a world renders
SPEEDS = (0.25, 4.0)
HERE = Path(__file__).resolve().parent
# the code that was imported (this file and what it reads through), not whatever is on disk later
CODE = hashlib.blake2b("".join(world_api.file_key(HERE / f) for f in ("take_prep.py", "world_api.py", "render.py")).encode(), digest_size=10).hexdigest()
PRE = 0.005  # a slice starts this long before its onset, so the attack moves whole
FADE = 0.004
TAIL_S = 2.0  # room tone after the last bar, for a world to ring out over
BARS = (0, 1, 2, 4, 8, 16)


@dataclass(frozen=True)
class Prep:
    """How the take is read before a world plays it."""

    start: float = 0.0  # crop, seconds into the source
    end: float = 25.0
    grid: str = "off"  # one of GRIDS
    strength: float = 1.0  # 0..1, how far onsets move toward the grid
    swing: float = 0.0  # 0..0.5 of a grid step, on every second line
    bpm: float = 0.0  # 0 finds the tempo from the onsets
    speed: float = 1.0  # SPEEDS, faster without changing pitch
    transpose: float = 0.0  # semitones, -12..12, without changing speed
    fit_bpm: float = 0.0  # a track's tempo: when set, the speed is the one that brings the take's tempo to it, and `speed` is ignored
    bars: float = 0.0  # when set, the take as read is this many whole 4/4 bars from the beat nearest the crop's start, then a tail

    def check(self, length_s: float) -> Prep:
        if not (0 <= self.start < self.end <= length_s + 0.05):  # the page rounds to 0.1 s
            raise ValueError(f"crop {self.start:.2f} to {self.end:.2f} s does not fit a {length_s:.2f} s take")
        if not (MIN_S <= self.end - self.start <= MAX_S):
            raise ValueError(f"crop to between {MIN_S:.0f} and {MAX_S:.0f} s (asked {self.end - self.start:.1f} s)")
        if self.grid not in GRIDS:
            raise ValueError(f"grid {self.grid!r} is not one of {list(GRIDS)}")
        for name, v, lo, hi in [("strength", self.strength, 0, 1), ("swing", self.swing, 0, 0.5), ("speed", self.speed, *SPEEDS),
                                ("transpose", self.transpose, -12, 12)]:
            if not (np.isfinite(v) and lo <= v <= hi):
                raise ValueError(f"{name} {v} is outside {lo} to {hi}")
        if (self.end - self.start) / self.speed > MAX_READ_S + 1e-6:
            raise ValueError(f"at {self.speed:.2f}× the stretch would last {(self.end - self.start) / self.speed:.0f} s: crop it to {MAX_READ_S * self.speed:.0f} s or less")
        if not (self.bpm == 0 or 40 <= self.bpm <= 240):
            raise ValueError(f"bpm {self.bpm} is outside 40 to 240 (0 finds it)")
        if not (self.fit_bpm == 0 or 40 <= self.fit_bpm <= 240):
            raise ValueError(f"a track's tempo {self.fit_bpm} is outside 40 to 240 (0 for none)")
        if self.bars not in BARS:
            raise ValueError(f"bars is one of {BARS} (0 keeps the crop)")
        return self


def load(path: Path) -> np.ndarray:
    """Any WAV as mono float at 48 kHz."""
    sr, x = render.read_mono(path)
    if sr != SR:
        g = np.gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g)
    return x.astype(np.float64)


def write(path: Path, y: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
    wavfile.write(tmp, SR, (np.clip(y, -1, 1) * 32767).astype(np.int16))
    tmp.replace(path)


def write_text(path: Path, text: str) -> None:
    """Written whole or not at all, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def find_bpm(onsets: np.ndarray, dur: float) -> float:
    """The tempo whose beat best lines up the onsets: autocorrelation of a smoothed onset train, 60 to 180 BPM, pulled toward 100."""
    if len(onsets) < 4:
        return 0.0
    rate = 200
    n = int(dur * rate) + 1
    train = np.zeros(n)
    train[np.clip((onsets * rate).astype(int), 0, n - 1)] = 1.0
    k = np.exp(-0.5 * (np.arange(-6, 7) / 2.0) ** 2)
    train = np.convolve(train, k, mode="same")
    ac = np.correlate(train, train, mode="full")[n - 1 :]
    bpms = np.arange(60.0, 180.01, 0.25)
    lags = 60.0 / bpms * rate
    score = np.interp(lags, np.arange(len(ac)), ac) * np.exp(-0.5 * (np.log2(bpms / 100.0) / 0.6) ** 2)
    return float(bpms[int(np.argmax(score))])


def grid_times(onsets: np.ndarray, step: float, swing: float, dur: float, beat: float, beat_at: float | None = None) -> np.ndarray:
    """Grid lines `step` apart, phased to sit under the most onsets.

    Swing delays every second line counted from the beat (the line of each beat's group that sits
    under the most onsets at the beat's period), so it lands on the off-beats wherever the crop
    starts. A triplet grid is not swung. With `beat_at`, a beat sits there and nothing is searched for
    (a take cut to whole bars starts on its beat).
    """

    def phase(period: float, cands: np.ndarray) -> float:
        sig = period / 6 if period == step else period / 12
        def fit(ph: float) -> float:
            d = (onsets - ph) % period
            d = np.minimum(d, period - d)
            return float(np.exp(-((d / sig) ** 2)).sum())
        return float(cands[int(np.argmax([fit(c) for c in cands]))])

    if beat_at is not None:
        ph = beat_at
    elif len(onsets) == 0:
        ph = 0.0
    else:
        ph = phase(step, np.linspace(0, step, 200, endpoint=False))
        d = (onsets - ph + step / 2) % step - step / 2  # refine: the mean offset of the onsets near a line
        near = np.abs(d) < step / 4
        if near.any():
            ph += float(d[near].mean())
    per_beat = beat / step
    straight = abs(per_beat - round(per_beat)) < 1e-6 and round(per_beat) % 3 != 0
    if beat_at is None and straight and len(onsets) and round(per_beat) > 1:  # which of the lines in a beat is the beat
        ph = phase(beat, ph + step * np.arange(round(per_beat)))
    k = np.arange(int(np.floor((0 - ph) / step)) - 1, int(np.ceil((dur - ph) / step)) + 2)
    lines = ph + k * step
    return lines + (np.where(k % 2 == 1, swing * step, 0.0) if straight else 0.0)

def quantise(x: np.ndarray, onsets: np.ndarray, grid: np.ndarray, strength: float) -> tuple[np.ndarray, float, np.ndarray]:
    """Move each onset's slice toward its nearest grid line. Returns the audio, the median move in ms, and where each onset went.

    A hit whose nearest line is the same as the hit before it (a flam, a double) is not cut off:
    it stays in that slice and moves with it. Slices keep their order; where one moves earlier it
    cuts the one before short, where one moves later it leaves a gap. Joins fade only where a slice
    actually moved, so strength 0 returns the take exactly as played.
    """
    if len(onsets) == 0 or strength == 0:
        return x.copy(), 0.0, onsets.copy()
    idx = np.abs(grid[None, :] - onsets[:, None]).argmin(axis=1)
    lead = [0] + [i for i in range(1, len(onsets)) if idx[i] != idx[i - 1]]
    shift = strength * (grid[idx[lead]] - onsets[lead])
    bounds = np.maximum(0, np.round((onsets[lead] - PRE) * SR).astype(int))
    for i in range(1, len(bounds)):
        bounds[i] = max(bounds[i], bounds[i - 1] + 1)
    starts = np.maximum(0, bounds + np.round(shift * SR).astype(int))
    for i in range(1, len(starts)):  # slices keep their order
        starts[i] = max(starts[i], starts[i - 1] + 1)
    f = int(FADE * SR)
    ramp = np.linspace(0, 1, f)
    y = np.zeros(len(x))
    ends = np.append(bounds[1:], len(x))
    head_joined = starts[0] == bounds[0]  # the stretch before the first hit is placed as played
    pre = x[: min(bounds[0], starts[0])].copy()
    if not head_joined and len(pre) > f:
        pre[-f:] *= ramp[::-1]
    y[: len(pre)] = pre
    for i, (b, e, st) in enumerate(zip(bounds, ends, starts)):
        room = (starts[i + 1] if i + 1 < len(starts) else len(y)) - st
        seg = x[b:e][: max(0, room)].copy()
        joined_before = head_joined if i == 0 else st - starts[i - 1] == b - bounds[i - 1]
        joined_after = i + 1 < len(starts) and starts[i + 1] - st == ends[i] - b
        if len(seg) > 2 * f:
            if not joined_before:
                seg[:f] *= ramp
            if not joined_after and (len(seg) < e - b or i + 1 < len(starts)):
                seg[-f:] *= ramp[::-1]
        y[st : st + len(seg)] = seg
    each = np.repeat((starts - bounds) / SR, np.diff(np.append(lead, len(onsets))))  # where the audio really went
    return y, float(np.median(np.abs(each) * 1000)), onsets + each

def room_tone(x: np.ndarray, n: int) -> np.ndarray:
    """`n` samples of the take's quietest 200 ms that has signal, repeated with short crossfades."""
    w, hop = int(0.2 * SR), int(0.01 * SR)
    best, at = np.inf, -1
    for i in range(0, max(1, len(x) - w), hop):
        seg = x[i : i + w]
        if len(seg) == w and np.count_nonzero(seg == 0) < w // 100:
            r = float(np.sqrt(np.mean(seg**2)))
            if 0 < r < best:
                best, at = r, i
    if at < 0:  # no stretch with signal: a whisper of noise instead
        return np.random.default_rng(0).standard_normal(n) * 1e-5 * (np.abs(x).max() or 1.0)
    tone = x[at : at + w].copy()
    xf = int(0.01 * SR)
    ramp = np.linspace(0, 1, xf)
    out = np.zeros(n + w)
    pos = 0
    while pos < n:
        seg = tone.copy()
        seg[:xf] *= ramp
        seg[-xf:] *= ramp[::-1]
        out[pos : pos + w] += seg
        pos += w - xf
    return out[:n]


def fill_silence(x: np.ndarray, min_len: int = int(0.002 * SR)) -> tuple[np.ndarray, int]:
    """Runs of exact zeros at least `min_len` long, filled with room tone. Returns the audio and the samples filled."""
    z = np.concatenate(([0], (x == 0).astype(np.int8), [0]))
    edges = np.flatnonzero(np.diff(z))
    runs = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= min_len]
    if not runs:
        return x, 0
    tone = room_tone(x, sum(b - a for a, b in runs))
    y, k, f = x.copy(), 0, int(0.002 * SR)
    for a, b in runs:
        seg = tone[k : k + b - a].copy()
        k += b - a
        if len(seg) > 2 * f:
            seg[:f] *= np.linspace(0, 1, f)
            seg[-f:] *= np.linspace(1, 0, f)
        y[a:b] = seg
    return y, sum(b - a for a, b in runs)


def key(source: Path, prep: Prep) -> str:
    """The prepared take's name: the source's content, the settings, and this file's own code (a change here prepares again)."""
    h = hashlib.blake2b(digest_size=10)
    h.update(world_api.file_key(source).encode())
    h.update(CODE.encode())
    h.update(json.dumps(asdict(prep), sort_keys=True).encode())
    return h.hexdigest()


def bar_window(onsets: np.ndarray, crop_start: float, crop_s: float, bpm: float, bars: float, take_s: float) -> tuple[float, float]:
    """Where whole bars start and how long they last, in seconds of the take: from the beat nearest the crop's start
    (the beat phased to the crop's onsets, as quantise phases its grid), `bars` bars of four beats at `bpm`."""
    beat = 60.0 / bpm
    lines = grid_times(onsets, beat, 0.0, crop_s, beat=beat)
    a = crop_start + float(lines[np.argmin(np.abs(lines))])
    if a < 0:
        a += beat
    length = bars * 4 * beat
    if a + length > take_s + 1e-9:
        raise ValueError(f"{bars:.0f} bars at {bpm:.1f} BPM need {length:.1f} s from {a:.1f} s, past the take's end: start earlier or choose fewer bars")
    return a, length


def onsets_in(x: np.ndarray, name: str) -> np.ndarray:
    """The analyser's picked onsets in `x`, seconds from its start (peak-normalised first: it reads levels against the take's own floor)."""
    tmp = OUT / f"{name}.{os.getpid()}.{threading.get_ident()}.wav"
    write(tmp, x / max(1e-9, np.abs(x).max()) * 0.9)
    try:
        _, picked = world_api.analysis(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    return np.asarray(picked["time_s"], float) if len(picked) else np.zeros(0)


def prepare(source: Path, prep: Prep) -> tuple[Path, dict]:
    """The prepared take for `source` read with `prep`: its path (cached) and what was done."""
    out = OUT / f"{key(source, prep)}.wav"
    info_path = out.with_suffix(".json")
    if out.exists() and info_path.exists():
        return out, json.loads(info_path.read_text())
    whole = load(source)
    prep.check(len(whole) / SR)
    x = whole[int(prep.start * SR) : int(prep.end * SR)]
    if np.sqrt(np.mean(x**2)) < 1e-5:  # under -100 dBFS: levelling it would only raise the noise floor
        raise ValueError(f"the stretch from {prep.start:.1f} to {prep.end:.1f} s is silent: choose another")
    info: dict = {"seconds": len(x) / SR}
    speed, beat_at = prep.speed, None
    if prep.grid != "off" or prep.fit_bpm or prep.bars:
        onsets = onsets_in(x, f"{key(source, prep)}.crop")
        bpm = prep.bpm or find_bpm(onsets, len(x) / SR)
        info.update(onsets=len(onsets), bpm=round(bpm, 2), bpm_found=prep.bpm == 0)
        if (prep.fit_bpm or prep.bars) and not bpm:
            raise ValueError("no tempo found in this stretch to fit or cut to bars: type or tap one, or choose a stretch with more hits")
        counted = bpm
        if prep.fit_bpm and bpm:  # the take's tempo counted in half or double time, whichever needs the least change of speed
            counted = bpm * 2.0 ** round(np.log2(prep.fit_bpm / bpm))
            speed = float(np.clip(prep.fit_bpm / counted, *SPEEDS))
            info.update(counted_bpm=round(counted, 2), speed_fitted=round(speed, 4))
        if prep.bars and counted:
            a, length = bar_window(onsets, prep.start, len(x) / SR, counted, prep.bars, len(whole) / SR)
            x = whole[int(round(a * SR)) : int(round(a * SR)) + int(round(length * SR))]
            onsets = onsets_in(x, f"{key(source, prep)}.bars")
            beat_at = 0.0
            info.update(bars=int(prep.bars), bar_start=round(a, 3), seconds=len(x) / SR)
        if prep.grid != "off" and counted and len(onsets):
            step = 60.0 / counted * GRIDS[prep.grid]
            lines = grid_times(onsets, step, prep.swing, len(x) / SR, beat=60.0 / counted, beat_at=beat_at)
            x, moved, went = quantise(x, onsets, lines, prep.strength)
            info["median_move_ms"] = round(moved, 1)
            info["step_ms"] = round(step * 1000, 1)
            info["hits"] = [round(float(t), 3) for t in onsets]  # for the page to draw, in seconds into the crop
            info["moved_to"] = [round(float(t), 3) for t in went]
            info["grid"] = [round(float(t), 3) for t in lines if 0 <= t <= len(x) / SR]
        elif prep.grid != "off":
            info["note"] = "too few onsets to find a tempo: left as played"
        if counted:
            info["read_bpm"] = round(counted * speed, 3)  # the tempo of the take as read, after speed
    if len(x) / SR / speed > MAX_READ_S + 1e-6:  # a fitted speed or whole bars can lengthen what the crop allowed
        raise ValueError(f"read at {speed:.2f}× this would last {len(x) / SR / speed:.0f} s, over {MAX_READ_S:.0f}: crop less, choose fewer bars or a faster tempo")
    x, filled = fill_silence(x)
    if filled:
        info["room_tone_ms"] = round(filled / SR * 1000)
    if speed != 1.0 or prep.transpose != 0.0:
        x = time_stretch(x[None].astype(np.float32), SR, stretch_factor=speed, pitch_shift_in_semitones=prep.transpose)[0].astype(np.float64)
        info["seconds"] = len(x) / SR
    if prep.bars and info.get("read_bpm"):  # exactly the bars, then room tone to ring out over
        n = int(round(prep.bars * 4 * 60.0 / info["read_bpm"] * SR))
        x = np.concatenate([x[:n], np.zeros(max(0, n - len(x)))])
        tail = room_tone(x, int(TAIL_S * SR))
        f = int(0.01 * SR)
        tail[:f] *= np.linspace(0, 1, f)
        x = np.concatenate([x, tail])
        info.update(bars_s=round(n / SR, 6), tail_s=TAIL_S, seconds=len(x) / SR)
    y, gain = render.for_listening(x, SR)
    info["gain_db"] = round(gain, 1)
    write(out, y)
    write_text(info_path, json.dumps(info))
    return out, info


def peaks(x: np.ndarray, n: int = 2000) -> list[list[float]]:
    """Min and max per column, scaled to the loudest, for drawing a waveform."""
    k = max(1, len(x) // n)
    blk = x[: len(x) // k * k].reshape(-1, k)
    s = float(np.abs(x).max()) or 1.0
    return [[round(float(a) / s, 3), round(float(b) / s, 3)] for a, b in zip(blk.min(1), blk.max(1))]


def check() -> None:
    """Quantise and swing on a synthetic take of noise bursts at known times: no audio or hit lost, nothing touched at strength 0, swing on the off-beats wherever the crop starts."""
    rng = np.random.default_rng(1)
    beat = 0.5  # 120 BPM
    step = beat / 2  # 1/8

    def take(onsets: np.ndarray, dur: float) -> np.ndarray:
        x = rng.standard_normal(int(dur * SR)) * 1e-3
        for t in onsets:
            a = int(t * SR)
            x[a : a + int(0.02 * SR)] += rng.standard_normal(int(0.02 * SR))[: len(x) - a]
        return x

    def bursts(y: np.ndarray) -> np.ndarray:
        e = np.abs(y) > 0.1
        rises = np.flatnonzero(e[1:] & ~e[:-1]) + 1
        keep = np.concatenate(([True], np.diff(rises) > int(0.01 * SR))) if len(rises) else rises
        return rises[keep] / SR

    played = np.array([0.31, 0.57, 0.83, 1.06, 1.33, 1.58, 1.80, 1.83, 2.04, 2.32, 2.55, 2.81])  # 1.80 and 1.83 are a flam
    x = take(played, 3.0)
    grid = grid_times(played, step, 0.0, 3.0, beat=beat)

    y, _, _ = quantise(x, played, grid, 0.0)
    assert np.array_equal(y, x), "strength 0 must leave the take exactly as played"

    y, _, went = quantise(x, played, grid, 1.0)
    assert np.all(np.diff(went) >= 0), "onsets keep their order"
    assert len(y) == len(x)
    found = bursts(y)
    assert len(found) == len(played), f"strength 1 lost hits: {len(played)} played, {len(found)} in the result"
    lead_found = found[[k for k in range(len(found)) if k == 0 or found[k] - found[k - 1] > step / 2]]
    dist = np.abs(lead_found[:, None] - grid[None]).min(1)
    assert np.all(dist < 0.002), f"strength 1 must put each hit on the grid (worst {dist.max() * 1000:.1f} ms off)"
    assert abs(np.sum(y**2) / np.sum(x**2) - 1) < 0.03, "quantise must keep the take's energy"

    # swing delays the off-beats, not the beats, wherever the crop starts
    beats = 0.30 + beat * np.arange(12)
    offs = beats[::2] + step  # fewer off-beats than beats, as in most grooves
    on = np.sort(np.concatenate([beats, offs]))
    for shift in (0.0, 0.25, 0.37):
        o = on[on >= shift] - shift
        g = grid_times(o, step, 0.2, 6.0, beat=beat)
        b = beats[beats >= shift] - shift
        near_beat = np.abs(g[:, None] - b[None]).min(0)
        assert np.all(near_beat < 1e-6), f"crop shifted {shift} s: swing moved the beats (by up to {near_beat.max() * 1000:.0f} ms)"

    # triplet grids are not swung
    g = grid_times(on, beat / 3, 0.3, 6.0, beat=beat)
    assert np.allclose(np.diff(g), beat / 3), "a triplet grid must stay even"
    # whole bars start on the beat nearest the crop's start, wherever the crop starts
    beats = 0.13 + 0.5 * np.arange(40)  # 120 BPM, first beat at 0.13 s
    for crop_start, want in ((1.0, 1.13), (1.3, 1.13), (1.4, 1.63), (0.0, 0.13)):
        o = beats[beats >= crop_start] - crop_start
        a, length = bar_window(o[o < 8], crop_start, 8.0, 120.0, 2, 30.0)
        assert abs(a - want) < 0.002 and abs(length - 4.0) < 1e-9, f"crop from {crop_start}: bars start at {a:.3f}, want {want}"
    try:
        bar_window(beats - 18.0, 18.0, 8.0, 120.0, 8, 25.0)
        raise AssertionError("bars past the take's end must be refused")
    except ValueError:
        pass
    print("take_prep check passed: strength 0 untouched, no hit lost, hits on the grid, swing on the off-beats, triplets even, bars on the beat")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        raise SystemExit("usage: take_prep.py --check (the workbench imports this module)")
