"""The sound-worlds listening page: stretches of the take, each through several worlds.

    uv run python sketches/worlds_page.py

Reads the renders the world sketches wrote (world_strings.py, world_loom.py,
world_router.py, and world_plate.py before struck objects was dropped) under out/sketches/worlds/, levels every file
to -16 LUFS, and writes out/sketches/worlds/page/index.html with the WAVs
beside it. Open it from disk. Each section is one stretch of the take: the
take as played first, then the same stretch through several worlds, so
switching rows keeps the moment. The renders were picked for spread with
diversity.py and for following the take (level, onsets), and none is the
take's audio with an effect on it: mean magnitude-squared coherence with the
take's stretch over 100 Hz to 4 kHz (scipy.signal.coherence, 4096-sample
segments) is at most 0.09.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORLDS = ROOT / "out" / "sketches" / "worlds"
OUT = WORLDS / "page"

WORLD = {
    "plate": dict(name="Struck objects", about=(
        "Your hits strike a big resonant object (a steel sheet, a drum head, a glass rod, a cracked plate, a huge slab) and "
        "it rings with its own tones. How loud and bright you are moves where and how hard it is struck; your hum makes it "
        "ring at your pitch.")),
    "strings": dict(name="Strings", about=(
        "A string instrument with sixteen strings, four played and twelve ringing in sympathy. Your hum bows them or blows "
        "them like a reed, your hits strike them, and things wedged under the strings (a coin, a bolt, a sitar bridge) buzz "
        "and rattle.")),
    "loom": dict(name="Feedback web", about=(
        "A web of strings that feed back into each other, tuned to your hum and held at the edge of howling. Your sounds "
        "set it ringing, your loudness pushes it, and each hit bends its pitch.")),
    "router": dict(name="Section worlds", about=(
        "Your take cut where your performance changes, each section played by a different instrument: struck strings and "
        "plates, bowed metal, bell tones, re-tuned overtones, drifting chords, swarms of tiny sound grains.")),
}

# (id, take, from s, to s, title, note, rows); rows are (id, world, label, blurb, render path under WORLDS)
SECTIONS = [
    ("hum", 1, 28, 53, "Your hum", "Humming with a few mouth hits at the start.", [
        ("cello", "strings", "Cello at the edge", "A bowed string instrument plays your hum; it scrapes when you push harder, and sympathetic strings ring in the gaps.", "strings/hum__cello-at-the-edge.wav"),
        ("glass", "plate", "Glass rod", "A long glass rod rings at your pitch: clean, with silence between your phrases.", "plate/hum__glass_rod_ladder.wav"),
        ("slab", "plate", "Huge slab", "A huge low slab your voice rubs: mostly sub.", "plate/hum__huge_slab_sub.wav"),
        ("choir", "router", "Glass choir", "A dark choir of tones that changes instrument where your phrase changes.", "router/hum-t1-28-53__glass-choir.wav"),
        ("choke", "loom", "Pitched choke", "Stiff feedback strings tuned to your hum; each hit bends them down.", "loom/takedown1-28-53/pitched-choke.wav"),
    ]),
    ("beat", 0, 65, 90, "Your beatbox", "Steady beatbox, about three hits a second, almost no pitch.", [
        ("tom", "plate", "Drum head", "A round drum head: your pops become low thuds that fall in pitch.", "plate/beatbox__tom_membrane_drop.wav"),
        ("gong", "plate", "Steel sheet", "A huge thin steel sheet: every hit rings it, and the ring sags in pitch.", "plate/beatbox__steel_sheet_gong.wav"),
        ("cracked", "plate", "Cracked plate", "A cracked plate: rattling, buzzing strikes.", "plate/beatbox__cracked_rattle_rain.wav"),
        ("choke", "loom", "Pitched choke", "Feedback strings: each hit bends the whole web down in pitch.", "loom/takedown0-65-90/pitched-choke.wav"),
        ("iron", "router", "Iron lattice", "Struck metal bars, plates and strings where your hits fall; the material changes section by section.", "router/beatbox-t0-65-90__iron-lattice.wav"),
    ]),
    ("breath", 1, 152, 180, "Your breath", "Abstract mouth sounds: breath, small hits and a held low tone.", [
        ("cracked", "plate", "Cracked plate", "A cracked plate under a rain of strikes from your breath: rattles and buzzing pairs of tones.", "plate/breath__cracked_rattle_rain.wav"),
        ("gong", "plate", "Steel sheet", "A huge thin steel sheet: a long bright ring that sags after each hit.", "plate/breath__steel_sheet_gong.wav"),
        ("wire", "strings", "Giant bass wire", "An impossibly long bass string, an octave down, with a bolt rattling against it.", "strings/breath-abstract__giant-bass-wire.wav"),
        ("choir", "router", "Glass choir", "Section by section: noise, bright struck bells, pulsing chords, a final glide.", "router/breath-t1-152-180__glass-choir.wav"),
        ("throat", "loom", "Metal throat", "A feedback web of metal tones, driven by your raw breath and distorted hard.", "loom/takedown1-152-180/metal-throat.wav"),
    ]),
    ("long1", 0, 60, 150, "Optional, a minute and a half: beatbox into humming", "To hear a world change as you do.", [
        ("timeline", "plate", "One object, changing", "One object that changes as you play: steel sheet, then drum head, then chime bar, then cracked plate.", "plate/long__timeline_gong_tom_chime_cracked.wav"),
        ("mix", "router", "Every section its own world", "Each section of your take gets its own instrument: strings, sound grains, bells, chords, bowed plates.", "router/long-t0-60-150__wide-mix.wav"),
    ]),
    ("long2", 1, 20, 110, "Optional, a minute and a half: the second take's humming", "", [
        ("wall", "loom", "Bowed wall", "A wall of feedback strings tuned to your hum, held at the edge of howling.", "loom/long-takedown1-20-110-bowed-wall.wav"),
    ]),
    ("long3", 1, 28, 118, "Optional, a minute and a half: the same humming, from where the hum section starts", "", [
        ("cello", "strings", "Cello at the edge", "The bowed string instrument over a minute and a half of your humming.", "strings/long-hum-evolves__cello-at-the-edge.wav"),
    ]),
]

INTRO = """
<p>Your takes played through four sound worlds: synthesis models of struck objects, strings and feedback, built to follow
your own timing, pitch, loudness and breath. Nothing is looped, put on a grid or turned into notes. Each section plays a
stretch of your take, then the same stretch through several worlds, all at the same loudness.</p>
<div class="box"><b>Which world should Takedown build first?</b> Mark each render <b>Would use</b>, <b>Close</b> or
<b>No</b>. The world whose renders you would use most often becomes the first real instrument, rebuilt properly and played across your
whole take. Close keeps a world in the running (say why in the notes); No drops that direction. Tick "couldn't make this
another way" on anything nothing else could make: that is what gets protected. Blind is on, so names are hidden; turn it
off at the end to see which world was which.</div>
<p>The three short sections take about eight minutes; the optional long ones at the end, twelve more.</p>
"""

OUTRO = """
<p>If nothing here is something you would use, the next round builds the families not tried yet (your mouth's shape worn
by synthetic bodies, your take slowed down into a microscope, each hit refitted as its own object), and I lay out what is
missing.</p>
<p class="small">Measured, not heard: every render was checked for level, clipping, silence and how closely it follows your
take, and none is your audio with an effect on it.</p>
"""


def mss(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def level(x: np.ndarray, sr: int) -> np.ndarray:
    """-16 LUFS by the mid channel, then render.for_listening's soft clip on every channel."""
    mid = x.mean(axis=1) if x.ndim == 2 else x
    gain = 10 ** ((render.TARGET_LUFS - render.lufs(mid, sr)) / 20)
    y = x * gain
    t = 0.7
    over = np.abs(y) > t
    y[over] = np.sign(y[over]) * (t + (0.98 - t) * np.tanh((np.abs(y[over]) - t) / (0.98 - t)))
    return y


def read(path: Path) -> tuple[int, np.ndarray]:
    """Mono or stereo as float, keeping the channels (render.read_mono would fold a stereo world to mono)."""
    sr, x = wavfile.read(path)
    if np.issubdtype(x.dtype, np.integer):
        x = x.astype(np.float64) / -float(np.iinfo(x.dtype).min)
    return sr, x.astype(np.float64)


def write(path: Path, sr: int, y: np.ndarray) -> None:
    wavfile.write(path, sr, (np.clip(y, -1, 1) * 32767).astype(np.int16))


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    sections = []
    digest = hashlib.blake2b(digest_size=6)
    for sid, take, a, b, title, note, rows in SECTIONS:
        d = OUT / sid
        d.mkdir(parents=True)
        sr, x = render.read_mono(ROOT / "data" / "golden" / f"takedown{take}.wav")
        ref, _ = render.for_listening(x[a * sr : b * sr], sr)
        write(d / "ref.wav", sr, ref)
        k = max(1, len(ref) // 1600)
        blk = ref[: len(ref) // k * k].reshape(-1, k)
        scale = float(np.abs(ref).max()) or 1.0
        out_rows = [dict(id="ref", world=None, label="Your take, as played", blurb="", file=f"{sid}/ref.wav")]
        for rid, world, label, blurb, rel in rows:
            if not (WORLDS / rel).exists():
                raise SystemExit(f"{rel} is missing: run its world sketch first (README: sound worlds)")
            rsr, y = read(WORLDS / rel)
            if rsr != sr or abs(len(y) - len(ref)) > sr // 10:
                raise SystemExit(f"{rel}: {rsr} Hz, {len(y) / rsr:.2f} s; the take's stretch is {sr} Hz, {len(ref) / sr:.2f} s")
            y = level(y, sr)
            write(d / f"{rid}.wav", sr, y)
            digest.update((d / f"{rid}.wav").read_bytes())
            mid = y.mean(axis=1) if y.ndim == 2 else y
            print(f"{sid:6s} {rid:9s} {render.lufs(mid, sr):6.1f} LUFS  peak {np.abs(y).max():.2f}  {'stereo' if y.ndim == 2 else 'mono'}")
            out_rows.append(dict(id=rid, world=world, label=label, blurb=blurb, file=f"{sid}/{rid}.wav"))
        sections.append(dict(id=sid, title=title, when=f"{("first", "second")[take]} take, {mss(a)} to {mss(b)}", note=note,
                             duration=len(ref) / sr, rows=out_rows,
                             peaks=[[round(float(lo) / scale, 3), round(float(hi) / scale, 3)] for lo, hi in zip(blk.min(1), blk.max(1))]))
    data = dict(title="Which sound world should Takedown build first?", intro=INTRO, outro=OUTRO, worlds=WORLD, sections=sections,
                version=digest.hexdigest())
    print("open", render.write_page(OUT, data, template="worlds.html"))


if __name__ == "__main__":
    main()
