"""What the take as read holds: its hits, notes and key, the kick layer under a render, and the reading as MIDI.

The workbench exports these beside a kept render. `read` runs the sketches' lens on a prepared take, the
same code the Rust lens was checked against (render.py, loop.py): onsets sorted into hits, accents and
dropped ones; hits given roles (kick by how far it lifts 60 to 200 Hz, snare and hat by brightness), a
velocity and a brightness; the hummed notes over the whole stretch; their key (Krumhansl).

`kick_layer` is a click and a sub on every kick: a sine that falls 19 semitones in about 20 ms onto the
key's root between 40 and 80 Hz, decays over about 220 ms (cut short, with a fade, where the next kick
lands, so subs never stack), lightly saturated so it shows on small speakers, with a 4 ms click of
differentiated noise on top. Loudness follows the hit's velocity. It is the founder's "more trap ... more
tuning and polish" in its simplest form, and a stem: the DAW mixes it.

`write_mid` writes the reading as a type 1 Standard MIDI File at 960 PPQ: hits on General MIDI drum keys
(kick 36, snare 38, hat 42) on channel 10 with velocity, and hummed notes, rounded to the semitone, on
channel 1. It is an export of the reading, not of the render: a world hears more than MIDI carries, and the
file does not play the world back (`docs/DECISIONS.md`, "A world reads the immutable take").
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loop  # noqa: E402
import precheck  # noqa: E402
import render  # noqa: E402
import world_api  # noqa: E402

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
GM = {"kick": 36, "snare": 38, "hat": 42}
PPQ = 960
DEFAULT_ROOT = 4  # E, when nothing hummed sets a key: E1 is 41.2 Hz


def read(wav: Path) -> dict:
    fr, picked = world_api.analysis(wav)
    sr, x = render.read_mono(wav)
    floor = float(np.percentile(fr["loudness_db"], render.FLOOR_PCT))
    tonal = render.tonal_mask(fr, floor)
    events = render.onset_events(fr, picked, tonal, floor) if len(picked) else []
    hits = [e for e in events if e["kind"] == "hit"]
    render.assign_roles(hits, x, sr)
    notes = loop.hum_notes(fr, tonal, window_s=None)
    key = loop.best_key(notes) if notes else None
    return {"seconds": len(x) / sr,
            "hits": [{"t": round(float(h["t"]), 4), "role": h["role"], "vel": round(float(h["vel"]), 3)} for h in hits],
            "notes": [{"start": round(s, 3), "end": round(e, 3), "midi": round(m, 2)} for s, e, m, _ in notes],
            "key": {"root": int(key[0]), "minor": key[1] == loop.MINOR, "name": NAMES[key[0]] + ("m" if key[1] == loop.MINOR else "")} if key else None}


def sub_hz(root: int) -> float:
    """The key's root between 40 and 80 Hz."""
    midi = 24 + root % 12
    while 440 * 2 ** ((midi - 69) / 12) < 40:
        midi += 12
    return 440 * 2 ** ((midi - 69) / 12)


def kick_layer(r: dict, sr: int, root: int | None) -> np.ndarray:
    """A click and a tuned sub on every kick of a reading, a second longer than it for the last tail."""
    n = int(round((r["seconds"] + 1.0) * sr))
    y = np.zeros(n)
    kicks = [h for h in r["hits"] if h["role"] == "kick"]
    f0 = sub_hz(DEFAULT_ROOT if root is None else root)
    fade = int(0.008 * sr)
    for i, h in enumerate(kicks):
        a = int(round(h["t"] * sr))
        nxt = int(round(kicks[i + 1]["t"] * sr)) if i + 1 < len(kicks) else n
        length = min(n - a, max(int(0.05 * sr), nxt - a), int(0.9 * sr))
        if length <= fade:
            continue
        t = np.arange(length) / sr
        ph = 2 * np.pi * np.cumsum(f0 * 2 ** (19 * np.exp(-t / 0.018) / 12)) / sr
        env = np.exp(-t / 0.22) * np.minimum(1.0, t / 0.001)
        env[-fade:] *= np.linspace(1, 0, fade)
        sub = np.tanh(1.6 * np.sin(ph)) / np.tanh(1.6) * env
        c = int(0.004 * sr)
        noise = np.random.default_rng([int(root or 0), i]).standard_normal(c + 1)
        click = np.diff(noise) * np.exp(-np.arange(c) / (0.001 * sr))
        amp = 0.25 + 0.75 * h["vel"]
        y[a : a + length] += amp * 0.55 * sub
        y[a : a + c] += amp * 0.25 * click / (np.abs(click).max() or 1.0)
    return y


def write_mid(path: Path, r: dict, bpm: float) -> None:
    bpm = bpm if 20 <= bpm <= 300 else 120.0
    per_s = PPQ * bpm / 60
    tick = lambda s: max(0, round(s * per_s))  # noqa: E731
    drums = []
    for h in r["hits"]:
        vel = int(np.clip(round(1 + 126 * h["vel"]), 1, 127))
        drums += [(tick(h["t"]), 2, bytes([0x90 | precheck.DRUM_CH, GM[h["role"]], vel])),
                  (tick(h["t"] + 0.06), 0, bytes([0x80 | precheck.DRUM_CH, GM[h["role"]], 0]))]
    hum = []
    for nt in r["notes"]:
        k = int(np.clip(round(nt["midi"]), 0, 127))
        hum += [(tick(nt["start"]), 2, bytes([0x90, k, 96])), (tick(nt["end"]), 0, bytes([0x80, k, 0]))]
    conductor = [(0, 1, precheck.meta(0x51, round(60_000_000 / bpm).to_bytes(3, "big"))), (0, 1, precheck.meta(0x58, bytes([4, 2, 24, 8])))]
    if r.get("key"):
        sf = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}[(r["key"]["root"] + (3 if r["key"]["minor"] else 0)) % 12]
        conductor.append((0, 1, precheck.meta(0x59, bytes([sf & 0xFF, 1 if r["key"]["minor"] else 0]))))
    chunks = [precheck.track_chunk(path.stem, conductor), precheck.track_chunk("hits", drums), precheck.track_chunk("hum", hum)]
    head = b"MThd" + (6).to_bytes(4, "big") + (1).to_bytes(2, "big") + len(chunks).to_bytes(2, "big") + PPQ.to_bytes(2, "big")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(head + b"".join(chunks))
    tmp.replace(path)
