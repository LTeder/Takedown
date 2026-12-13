"""Bridge from the formula sketch to the Rust formula voice (`crates/drums/src/formula`).

    uv run python sketches/formula_export.py LOOP.pkl --roll 2 --out DIR           # export + Python reference
    uv run python sketches/formula_export.py --compare DIR/formula-2.json RUST.wav [--raw]   # parity of a Rust render
        # RUST.wav: cargo run --release -p takedown-drums --example render_export -- DIR/formula-2.json --out RUST.wav --last-cycle
    uv run python sketches/formula_export.py --fixture ../crates/drums/tests/fixtures/formula.json
    uv run python sketches/formula_export.py LOOP.pkl --page DIR --ref REF.wav          # the blind gate page

The export is the lens's half of the port, done here for now: the roll's relationship to the
performance (as is, half-time, double-time, built on the fill) is applied by `formula.tables`, and
what comes out is the hit list and the bass plucks per 16th slot, with velocity and brightness in
7 bits as the ControlTrack carries them, plus the roll's machine settings. The Rust lens turns it
into a ControlTrack and the voice renders it.

The reference is `formula.render_loop` on the same loop with velocity and brightness rounded to
the same 7 bits, captured twice: the 8-bit byte stream before the 12 Hz DC blocker (the Rust voice
must match it exactly) and the blocked output without the final peak normalisation, which a voice
cannot do because it never sees the whole render.

`--page` builds the Formula port check page at rolls 1 and 2: the Rust voice's
render, the sketch's, and a control render (the performance's hits shuffled in role, velocity, brightness and length,
times kept, played by the Rust voice), with REF.wav as the unblinded reference row.

`--fixture` writes the committed parity fixture from a synthetic loop (no founder data): one case
per kind of roll, each with an FNV-1a hash of the whole byte stream, sampled bytes for finding a
mismatch, and sampled DC-blocked values. The fixture also records the (quantised) input loop and each
case's `rel` and `off`, so the Rust remap (`crates/drums/src/formula/arrange.rs`) can be checked
against the export's hits and plucks.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import json
import pickle
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loop as lp  # noqa: E402
import render  # noqa: E402

FORMAT = "takedown-formula-export"
VERSION = 1
SETTLE_S = 0.2  # the DC blocker starts from rest in Python and from the previous cycle in Rust
GAIN = 0.5  # the voice's fixed level after the DC blocker (formula::OUTPUT_GAIN in crates/drums)
MACHINE = ("kick", "kratio", "sratio", "mods", "kd", "hatbits", "bassx", "mut", "bv", "bl", "stut", "steps", "seg",
           "reset", "hold", "outbits", "tight")


def load_formula():
    path = HERE / "palettes" / "formula.py"
    spec = importlib.util.spec_from_file_location("palettes.formula", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def q7(x: float, lo: int = 0) -> int:
    return max(lo, min(127, int(round(float(x) * 127))))


def quantised(loop):
    """The loop with each hit's velocity and brightness on the 7-bit grid the ControlTrack carries."""
    hits = [dataclasses.replace(h, vel=q7(h.vel, 1) / 127, bright=q7(h.bright) / 127) for h in loop.hits]
    return dataclasses.replace(loop, hits=hits)


def roll_params(F, roll: int, seed: int | None = None):
    if roll == 1:
        return F.params(None)
    return F.params(np.random.default_rng([zlib.crc32(b"formula"), roll if seed is None else seed]))


def events(F, loop, p):
    """Hits and bass plucks per slot, after the roll's remapping, read back from the voice's own tables."""
    tab, mb, bl, bv = F.tables(loop, p["rel"], p["off"])
    S = F.loop_slots(loop)
    hits = []
    for role in ("kick", "snare", "hat"):
        last, vel, brt = tab[role]
        hits += [dict(slot=s, role=role, vel=q7(vel[s], 1), bright=q7(brt[s])) for s in range(S) if last[s] == s]
    hits.sort(key=lambda h: (h["slot"], h["role"]))
    # A pluck where the voice's tables start a note. Where a remapped roll changes the note without one (its age
    # carries over from a pluck that was never current), or moves a note's start, the voice can only re-pluck:
    # marked approximate.
    plucks = [dict(slot=s, midi=int(mb[s]), vel=q7(bv[s], 1), exact=bool(bl[s] == s))
              for s in range(S) if bl[s] == s or mb[s] != mb[s - 1] or bl[s] != bl[s - 1]]
    return hits, plucks


def export(F, loop, p) -> dict:
    hits, plucks = events(F, loop, p)
    return dict(format=FORMAT, schema_version=VERSION, sr=int(loop.sr), bpm=float(loop.bpm), sixteenth=float(loop.sixteenth),
                r=float(F.STEP / loop.sixteenth), swing=float(np.clip(loop.swing, 0.0, 0.5)),
                slots=int(F.loop_slots(loop)), loop_samples=int(loop.n),
                params={k: (list(p[k]) if isinstance(p[k], tuple) else p[k]) for k in MACHINE},
                hits=hits, plucks=plucks)


def reference(F, loop, p):
    """(bytes before the DC blocker, DC-blocked output without normalisation) from the sketch itself."""
    seen = {}

    class Shim:
        butter = staticmethod(signal.butter)

        @staticmethod
        def lfilter(b, a, y):
            seen["pre"] = np.array(y)
            return y

    real = F.signal
    F.signal = Shim
    try:
        F.render_loop(loop, p, p["roll"])
    finally:
        F.signal = real
    pre = seen["pre"]
    byte = np.round(pre * 128 + 128).astype(np.int64)
    assert np.array_equal((byte - 128) / 128.0, pre), "pre-filter output is not an 8-bit byte stream"
    b, a = signal.butter(1, 12 / (loop.sr / 2), "high")
    return byte.astype(np.uint8), signal.lfilter(b, a, pre)


def skip_windows(F, loop, ex) -> list[list[int]]:
    """Samples where an approximate pluck can differ: from its slot until the bass envelope has died, plus a slot."""
    sx, sw = loop.sixteenth * loop.sr, ex["swing"]
    def at(slot):
        e, odd = divmod(slot, 2)
        return int(np.floor((2 * e + odd * (1 + sw)) * sx))
    span = -(-ex["params"]["bl"] // F.STEP) + 1
    return [[at(pl["slot"]), min(loop.n, at(pl["slot"] + span))] for pl in ex["plucks"] if not pl["exact"]]


def masked(byte: np.ndarray, skip) -> np.ndarray:
    out = byte.copy()
    for a, b in skip:
        out[a:b] = 128
    return out


def fnv1a64(data: bytes) -> str:
    h = 0xCBF29CE484222325
    for x in data:
        h = ((h ^ x) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def synthetic_loop():
    """8 bars at 150 BPM with swing: kicks, snares, hats and a bass line, from a fixed seed."""
    rng = np.random.default_rng(7)
    sr, bpm, swing = 48000, 150.0, 0.17
    sx = 60.0 / bpm / 4 * sr
    n = int(round(128 * sx))
    hits = []
    for s in range(128):
        k = s % 16
        roles = []
        if k in (0, 6, 10) or (k == 14 and s // 16 % 2):
            roles.append("kick")
        if k in (4, 12) or (k == 15 and s // 16 == 7) or rng.random() < 0.06:
            roles.append("snare")
        if k % 2 == 0 or rng.random() < 0.3:
            roles.append("hat")
        for role in roles:
            hits.append(lp.LoopHit(sample=int(s * sx), src=0, role=role, vel=float(rng.uniform(0.25, 1.0)),
                                   bright=float(rng.uniform(0, 1)), dur=0.1, slot=s))
    bass = []
    s = 0
    while s < 128:
        start = int((s + rng.uniform(-0.3, 0.3)) * sx) if s else 0
        midi = int(rng.choice([33, 36, 38, 40, 43, 45, 48, 50, 52]))
        ln = int(rng.choice([2, 3, 4, 6, 8]))
        bass.append(lp.BassNote(start=max(0, start), end=int((s + ln) * sx), midi=midi, vel=float(rng.uniform(0.4, 1)), brt=0.0))
        s += ln + int(rng.choice([0, 0, 1, 2]))
    return lp.Loop(sr=sr, n=n, bpm=bpm, swing=swing, key="A minor", hits=hits, bass=bass)


def loop_record(loop) -> dict:
    """The loop the fixture's cases were exported from, for the Rust remap's parity test."""
    return dict(sr=int(loop.sr), bpm=float(loop.bpm), n=int(loop.n), sixteenth=float(loop.sixteenth),
                swing=float(loop.swing),
                hits=[dict(sample=int(h.sample), slot=int(h.slot), role=h.role, vel=float(h.vel),
                           bright=float(h.bright), dur=float(h.dur)) for h in loop.hits],
                bass=[dict(start=int(b.start), end=int(b.end), midi=int(b.midi), vel=float(b.vel)) for b in loop.bass])


def fixture(path: Path) -> None:
    F = load_formula()
    loop = quantised(synthetic_loop())
    cases = [("roll1", F.params(None))]
    want = {0: "half", 1: "double", 2: "fill"}
    for seed in range(2, 200):
        p = roll_params(F, 2, seed)
        if want.get(p["var"]) and all(c[0] != want[p["var"]] for c in cases):
            cases.append((want[p["var"]], p))
        if len(cases) == 4:
            break
    out = []
    for name, p in cases:
        byte, hpf = reference(F, loop, p)
        settle = int(SETTLE_S * loop.sr)
        ex = export(F, loop, p)
        skip = skip_windows(F, loop, ex)
        keep = np.ones(len(hpf), bool)
        for a, b in skip:
            keep[a:b] = False
        idx = [i for i in range(settle, len(hpf), 2003) if keep[i]]
        out.append(dict(name=name, rel=p["rel"], off=int(p["off"]), export=ex,
                        bytes=dict(fnv1a64=fnv1a64(masked(byte, skip).tobytes()), len=int(len(byte)), every=499,
                                   sampled=[int(x) for x in masked(byte, skip)[::499]], skip=skip),
                        blocked=dict(at=idx, values=[float(hpf[i]) for i in idx])))
        print(f"{name:7s} kick {p['kick']} bass {p['bv']} hold {p['hold']} bits {p['outbits']}: "
              f"{len(ex['hits'])} hits, {len(ex['plucks'])} plucks, {len(skip)} approximate")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(format=FORMAT + "-fixture", version=VERSION, loop=loop_record(loop), cases=out), indent=0) + "\n")
    print(f"wrote {path}")


def write_listening(path: Path, y: np.ndarray, sr: int) -> None:
    listen, _ = render.for_listening(np.asarray(y, float), sr)
    wavfile.write(path, sr, (listen * 32767).astype(np.int16))


def main_export(args) -> None:
    F = load_formula()
    with args.loop.open("rb") as f:
        obj = pickle.load(f)
    loop = quantised(obj[0] if isinstance(obj, tuple) else obj)
    p = roll_params(F, args.roll)
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.out / f"formula-{args.roll}"
    ex = export(F, loop, p)
    stem.with_suffix(".json").write_text(json.dumps(ex, indent=1) + "\n")
    byte, hpf = reference(F, loop, p)
    np.save(stem.parent / f"{stem.name}.ref-bytes.npy", byte)
    np.save(stem.parent / f"{stem.name}.ref-blocked.npy", hpf)
    write_listening(args.out / f"python-{args.roll}.wav", hpf, loop.sr)
    approx = sum(not pl["exact"] for pl in ex["plucks"])
    print(f"roll {args.roll} ({p.get('var', 'as is')}): {len(ex['hits'])} hits, {len(ex['plucks'])} plucks ({approx} approximate) -> {stem}.json")


def spectra(y: np.ndarray, sr: int):
    f, t, z = signal.stft(y, sr, nperseg=2048, noverlap=1536)
    return f, t, 20 * np.log10(np.abs(z) + 1e-9)


def plot(path: Path, py: np.ndarray, rust: np.ndarray, sr: int, title: str) -> float:
    """Spectrograms of the sketch and the voice, and their difference. Returns the largest |difference| in dB
    over cells within 60 dB of the loudest."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    f, t, a = spectra(py, sr)
    _, _, b = spectra(rust, sr)
    top = max(a.max(), b.max())
    live = (a > top - 60) | (b > top - 60)
    diff = np.where(live, b - a, 0.0)
    fig, ax = plt.subplots(3, 1, figsize=(12, 9), sharex=True, constrained_layout=True)
    for k, (z, name) in enumerate(((a, "Python sketch"), (b, "Rust voice"))):
        im = ax[k].pcolormesh(t, f / 1000, z, vmin=top - 90, vmax=top, shading="auto", cmap="magma")
        ax[k].set_ylabel("kHz")
        ax[k].set_title(name)
        fig.colorbar(im, ax=ax[k], label="dB")
    im = ax[2].pcolormesh(t, f / 1000, diff, vmin=-1, vmax=1, shading="auto", cmap="coolwarm")
    ax[2].set_title("Rust minus Python, dB (cells within 60 dB of the loudest)")
    ax[2].set_ylabel("kHz")
    ax[2].set_xlabel("s")
    fig.colorbar(im, ax=ax[2], label="dB")
    fig.suptitle(title)
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return float(np.abs(diff).max())


def main_compare(args) -> None:
    """`RUST.wav` is `render_export ... --last-cycle`: exactly one loop."""
    ex = json.loads(args.compare[0].read_text())
    stem = args.compare[0].with_suffix("")
    byte_ref = np.load(stem.parent / f"{stem.name}.ref-bytes.npy").astype(np.int64)
    blocked_ref = np.load(stem.parent / f"{stem.name}.ref-blocked.npy")
    sr, y = wavfile.read(args.compare[1])
    y = np.asarray(y, np.float64)
    n = ex["loop_samples"]
    if len(y) != n or sr != ex["sr"]:
        raise SystemExit(f"{args.compare[1]}: {len(y)} samples at {sr} Hz; want one loop, {n} at {ex['sr']}")
    settle = int(SETTLE_S * sr)
    if args.raw:
        byte = np.round(y * 128 + 128).astype(np.int64)
        diff = np.flatnonzero(byte != byte_ref)
        print(f"bytes: {len(byte) - len(diff)} of {len(byte)} equal" + (f"; first difference at sample {diff[0]}" if len(diff) else " (bit-exact)"))
        return
    level = y / GAIN
    d = np.abs(level[settle:] - blocked_ref[settle:])
    print(f"DC-blocked output after {SETTLE_S} s, at the sketch's level: max |difference| {d.max():.3g}, "
          f"rms {np.sqrt(np.mean(d ** 2)):.3g}; peak {np.abs(y).max():.3f}")
    write_listening(args.compare[1].with_name(args.compare[1].stem + "-listen.wav"), y, sr)
    png = args.compare[1].with_suffix(".png")
    worst = plot(png, blocked_ref[settle:], level[settle:], sr, f"{args.compare[0].stem}: sketch vs voice, one loop")
    print(f"spectrogram: largest |difference| {worst:.3g} dB over cells within 60 dB of the loudest -> {png}")


def control(loop, seed: int):
    """The performance's hits with role, velocity, brightness and length each shuffled across the hits; times kept."""
    rng = np.random.default_rng([zlib.crc32(b"formula-control"), seed])
    cols = [[getattr(h, k) for h in loop.hits] for k in ("role", "vel", "bright", "dur")]
    for c in cols:
        rng.shuffle(c)
    hits = [dataclasses.replace(h, role=r, vel=v, bright=b, dur=d) for h, r, v, b, d in zip(loop.hits, *cols)]
    return dataclasses.replace(loop, hits=hits)


def rust(bin_: Path, export_json: Path, out: Path) -> np.ndarray:
    run = subprocess.run([str(bin_), str(export_json), "--out", str(out), "--last-cycle"],
                         capture_output=True, text=True, check=False)
    if run.returncode != 0:
        raise SystemExit(f"render_export failed: {run.stderr.strip()}")
    return wavfile.read(out)[1].astype(np.float64)


def main_page(args) -> None:
    F = load_formula()
    with args.loop.open("rb") as f:
        obj = pickle.load(f)
    loop = quantised(obj[0] if isinstance(obj, tuple) else obj)
    if not args.bin.exists():
        raise SystemExit(f"{args.bin} not found: run `cargo build --release -p takedown-drums --example render_export` first")
    out = args.page
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    sr, ref = wavfile.read(args.ref)
    ref = np.asarray(ref, np.float64) / (32768.0 if ref.dtype == np.int16 else 1.0)
    if ref.ndim > 1:
        ref = ref.mean(1)
    if sr != loop.sr or len(ref) != loop.n:
        raise SystemExit(f"{args.ref}: {len(ref)} samples at {sr} Hz; the loop is {loop.n} at {loop.sr}")
    shutil.copyfile(args.ref, out / "reference.wav")
    sources = [dict(id="reference", label="Your sounds, re-sequenced", palette="", roll=0, file="reference.wav",
                    blurb="The loop as your own sounds, for orientation; not judged.")]
    names = {1: "as performed", 2: "double-time"}
    for roll in (1, 2):
        p = roll_params(F, roll)
        ex = export(F, loop, p)
        (work / f"formula-{roll}.json").write_text(json.dumps(ex) + "\n")
        _, hpf = reference(F, loop, p)
        y_rust = rust(args.bin, work / f"formula-{roll}.json", work / f"rust-{roll}.wav")
        cl = control(loop, roll)
        (work / f"control-{roll}.json").write_text(json.dumps(export(F, cl, p)) + "\n")
        y_ctl = rust(args.bin, work / f"control-{roll}.json", work / f"control-{roll}.wav")
        renders = (("rust", y_rust, "the Rust voice"), ("python", hpf, "the Python sketch"),
                   ("control", y_ctl, "the Rust voice playing your hits shuffled in role, velocity and brightness, times kept"))
        for kind, y, what in renders:
            rid = f"formula-{roll}-{kind}"
            write_listening(out / f"{rid}.wav", y, loop.sr)
            sources.append(dict(id=rid, label=f"Formula {roll} ({names[roll]}), {kind}", palette="formula", roll=roll,
                                file=f"{rid}.wav", blurb=f"Formula roll {roll}, {names[roll]}: {what}."))
        print(f"roll {roll}: rust, python and control written")
    k = max(1, len(ref) // 1600)
    blk = ref[: len(ref) // k * k].reshape(-1, k)
    scale = float(np.abs(ref).max()) or 1.0
    data = dict(take=f"{args.loop.parent.name}: Formula in Rust, the gate pool",
                duration=len(ref) / loop.sr, sources=sources,
                peaks=[[round(float(a) / scale, 3), round(float(b) / scale, 3)] for a, b in zip(blk.min(1), blk.max(1))],
                tonal=[[round(b.start / loop.sr, 3), round(b.end / loop.sr, 3)] for b in loop.bass],
                hits=[[round(h.sample / loop.sr, 3), h.role] for h in loop.hits])
    print(f"open {render.write_page(out, data, legend='bass note (from your hum)')}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("loop", type=Path, nargs="?", help="loop.pkl written by loop.py")
    ap.add_argument("--roll", type=int, default=2, choices=(1, 2))
    ap.add_argument("--out", type=Path, default=lp.precheck.OUT / "rust-formula" if hasattr(lp, "precheck") else Path("out/sketches/rust-formula"))
    ap.add_argument("--fixture", type=Path)
    ap.add_argument("--page", type=Path, metavar="DIR", help="the gate's blind pool and listening page")
    ap.add_argument("--ref", type=Path, help="--page: the reference row, one loop long")
    ap.add_argument("--bin", type=Path, default=HERE.parent.parent / "target" / "release" / "examples" / "render_export")
    ap.add_argument("--compare", type=Path, nargs=2, metavar=("EXPORT.json", "RUST.wav"))
    ap.add_argument("--raw", action="store_true", help="--compare: the Rust render was made without the DC blocker; compare bytes")
    args = ap.parse_args()
    if args.fixture:
        fixture(args.fixture)
    elif args.compare:
        main_compare(args)
    elif args.page:
        if not (args.loop and args.ref):
            ap.error("--page needs LOOP.pkl and --ref")
        main_page(args)
    elif args.loop:
        main_export(args)
    else:
        ap.error("give LOOP.pkl, --compare or --fixture")


if __name__ == "__main__":
    main()
