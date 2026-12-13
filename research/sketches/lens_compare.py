"""The Rust lens against the sketches' lens on a real take, and a Formula render of the Rust-found loop.

    cargo run --release -p takedown-lens --example loop -- TAKE.wav --json RUST.json
    uv run python sketches/lens_compare.py TAKE.wav RUST.json [--sketch-loop LOOP.json] [--pickle OUT.pkl]

Runs the sketches' lens (`render.py`, `loop.py`, step by step as in `lens_fixture.py`) on the same
take through `takedown analyze`, so both read the same evidence, and prints where they agree: tempo,
swing, events, roles before and after the backbeat split, the pattern and fill, the loop's hits.
`--sketch-loop` adds the `loop.json` of an earlier `loop.py` run (which may have read an older
analyser) as a third column.

`--pickle` writes the Rust-found loop as a `loop.Loop` that `formula_export.py` reads, with the
bassline the sketches make from the take's hum over the Rust loop's kicks (`form.bassline`; hum
notes and the bassline are not ported yet), so the Rust-found loop can be rendered by the Formula
voice, or by any palette through `loop.py --from-loop`:

    uv run python sketches/formula_export.py OUT.pkl --roll 2 --out DIR
    takedown render DIR/formula-2.json --voice formula --out DIR/rust-loop-2.wav --last-cycle
"""

from __future__ import annotations

import argparse
import json
import pickle
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

import form
import lens_fixture
import loop as lp
import precheck
import render

ROLES = ("kick", "snare", "hat")


def grid_text(entries: list, role: str) -> str:
    row = ["."] * 32
    for slot, _, r in entries:
        if r == role:
            row[slot] = {"kick": "K", "snare": "S", "hat": "h"}[role]
    return " ".join("".join(row[i : i + 4]) for i in range(0, 32, 4))


def agreement(a: dict, b: dict) -> str:
    shared = a.keys() & b.keys()
    same = sum(a[k] == b[k] for k in shared)
    return f"{same} of {len(shared)} shared ({len(a) - len(shared)} only in Rust, {len(b) - len(shared)} only in the sketch)"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("wav", type=Path)
    ap.add_argument("rust", type=Path, help="written by the lens crate's `loop` example with --json")
    ap.add_argument("--sketch-loop", type=Path, help="loop.json of an earlier loop.py run")
    ap.add_argument("--pickle", type=Path, help="write the Rust-found loop for formula_export.py")
    ap.add_argument("--bin", type=Path, default=precheck.DEFAULT_BIN)
    args = ap.parse_args()
    rust = json.loads(args.rust.read_text())
    rl = rust["loop"]
    with tempfile.TemporaryDirectory() as tmp:
        py = lens_fixture.lens(args.bin, args.wav, Path(tmp), (rl["bars"],))
        fr, _ = precheck.analyze(args.bin, args.wav, Path(tmp))
    pw = py["window"]

    print(f"{args.wav.name}")
    print(f"  tempo      Rust {rl['bpm']:.2f} BPM, sketch {pw['bpm']:.2f}")
    print(f"  swing      Rust {rl['swing']:.3f} 16ths, sketch {pw['swing']:.3f}")
    print(f"  pattern    Rust from {rl['pattern_from_s']:.2f} s, sketch {pw['pattern_from_s']:.2f} s; "
          f"fill Rust {rl['fill_from_s']:.2f} s, sketch {pw['fill_from_s']:.2f} s")
    print(f"  region     Rust {rl['region_s']}, sketch {[v / 200 for v in pw['region']]}")
    print(f"  split      Rust: {rl['split']}\n             sketch: {py['split']['note']}")
    kinds_r = {e["sample"]: e["kind"] for e in rust["events"]}
    kinds_p = {e["sample"]: e["kind"] for e in py["events"]}
    print(f"  events     Rust {len(kinds_r)} ({dict(Counter(kinds_r.values()))}), sketch {len(kinds_p)} "
          f"({dict(Counter(kinds_p.values()))}); kind agrees on {agreement(kinds_r, kinds_p)}")
    roles_r = {e["sample"]: e["role"] for e in rust["events"] if e["kind"] == "hit"}
    roles_p = {h["sample"]: h["role"] for h in py["hits"]}
    print(f"  roles      take-wide, before the split: {agreement(roles_r, roles_p)}; "
          f"Rust {dict(Counter(roles_r.values()))}, sketch {dict(Counter(roles_p.values()))}")
    reg_r = dict((s, r) for s, r in rl["region_roles"])
    reg_p = {h["sample"]: h["role"] for h in py["region_roles"]}
    print(f"  roles      loop region, after the split: {agreement(reg_r, reg_p)}")
    loop_r = Counter((h["slot"], h["role"]) for h in rl["hits"])
    py_hits = py["loops"][str(rl["bars"])]["hits"]
    loop_p = Counter((h["slot"], h["role"]) for h in py_hits)
    print(f"  loop hits  Rust {len(rl['hits'])}, sketch {len(py_hits)} ({rl['bars']} bars); "
          f"{sum((loop_r & loop_p).values())} on the same 16th with the same role")
    pat_p = [(p["slot"], p["sample"], p["role"]) for p in py["pattern"]]
    fill_p = [(p["slot"], p["sample"], p["role"]) for p in py["fill"]]
    print("  grids      Rust | sketch")
    for role in ROLES:
        for name, r, p in (("pattern", rl["pattern"], pat_p), ("fill", rl["fill"], fill_p)):
            print(f"    {name + ' ' + role:14s} {grid_text(r, role)} | {grid_text(p, role)}")
    if args.sketch_loop:
        old = json.loads(args.sketch_loop.read_text())
        print(f"  earlier loop.py run ({args.sketch_loop}): {old['bpm']} BPM, swing {old['swing_16ths']}, "
              f"{old['hits']} hits, pattern from {old['pattern_from_s']} s, fill from {old['fill_from_s']} s")
        for k, v in old["grid"].items():
            print(f"    {k:14s} {v}")

    if args.pickle:
        sr = rust["sr"]
        hits = [lp.LoopHit(sample=h["sample"], src=h["src"], role=h["role"], vel=h["vel"], bright=h["bright"],
                           dur=h["dur"], slot=h["slot"]) for h in rl["hits"]]
        floor = float(np.percentile(fr["loudness_db"], render.FLOOR_PCT))
        tonal = render.tonal_mask(fr, floor)
        notes = lp.hum_notes(fr, tonal)
        six = 60.0 / rl["bpm"] / 4
        key = "none"
        bass = []
        if len(notes) >= 2:
            root, scale = lp.best_key(notes)
            key = f"{lp.NAMES[root]} {'major' if scale == lp.MAJOR else 'minor'}"
            bass = form.bassline(notes, root, scale, hits, rl["bars"], six, sr)
        loop = lp.Loop(sr=sr, n=rl["n"], bpm=rl["bpm"], swing=rl["swing"], key=key, hits=hits, bass=bass)
        args.pickle.parent.mkdir(parents=True, exist_ok=True)
        # The info `loop.py --from-loop` prints and pages, as `loop.extract` writes it.
        grid = {f"{name} {role}": grid_text(rl[name], role) for role in ROLES for name in ("pattern", "fill")}
        info = dict(bpm=round(rl["bpm"], 2), swing_16ths=round(rl["swing"], 3), key=key, bars=rl["bars"],
                    roles=rl["split"], region_s=rl["region_s"], pattern_from_s=round(rl["pattern_from_s"], 2),
                    fill_from_s=round(rl["fill_from_s"], 2), grid=grid, hits=len(hits),
                    bass_notes=[[b.start / sr, b.end / sr, b.midi] for b in bass], source=str(args.rust))
        with args.pickle.open("wb") as f:
            pickle.dump((loop, info), f)
        print(f"wrote {args.pickle}: {len(hits)} hits, {len(bass)} bass notes in {key}")


if __name__ == "__main__":
    main()
