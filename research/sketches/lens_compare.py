"""The Rust lens against the sketches' lens on a real take, and a Formula render of the Rust-found loop.

    cargo run --release -p takedown-lens --example loop -- TAKE.wav --json RUST.json
    uv run python sketches/lens_compare.py TAKE.wav RUST.json [--sketch-loop LOOP.json] [--pickle OUT.pkl]

Runs the sketches' lens (`render.py`, `loop.py`, step by step as in `lens_fixture.py`) on the same
take through `takedown analyze`, so both read the same evidence, and prints where they agree: tempo,
swing, events, roles before and after the backbeat split, the pattern and fill, the loop's hits.
`--sketch-loop` adds the `loop.json` of an earlier `loop.py` run (which may have read an older
analyser) as a third column.

It also compares the hum: the notes, the key, and the bass plucks, the Rust bass against the
sketch's own (over the sketch's loop) and against the sketch's bassline function run over the
Rust loop's hits, which isolates the bass from any difference in the loop.

`--pickle` writes the Rust-found loop as a `loop.Loop` that `formula_export.py` reads, with the
Rust bassline, so the Rust-found loop can be rendered by the Formula voice, or by any palette
through `loop.py --from-loop`:

    uv run python sketches/formula_export.py OUT.pkl --roll 2 --out DIR
    cargo run --release -p takedown-drums --example render_export -- DIR/formula-2.json --out DIR/rust-loop-2.wav --last-cycle

`takedown render TAKE.wav` (with `--variant double-time` for roll 2) renders the same loop with no export: on
both founder takes the two routes give identical samples.
"""

from __future__ import annotations

import argparse
import json
import pickle
import tempfile
from collections import Counter
from pathlib import Path

import form
import lens_fixture
import loop as lp
import precheck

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


def compare_hum(rust: dict, rl: dict, py: dict) -> None:
    """Hum notes, key and bass, Rust against the sketch."""
    sr, bars = rust["sr"], rl["bars"]
    rh = rust["hum"]
    pl = py["loops"][str(bars)]
    pn = pl["hum_notes"]
    rn = rh["notes"]
    same = [i for i, (r, p) in enumerate(zip(rn, pn)) if (r[0], r[1]) == (p["start_s"], p["end_s"])]
    dm = max((abs(r[2] - p["midi"]) for r, p in zip(rn, pn)), default=0.0)
    db = max((abs(r[3] - p["brt"]) for r, p in zip(rn, pn)), default=0.0)
    print(f"  hum notes  Rust {len(rn)}, sketch {len(pn)}; {len(same)} with the same start and end; "
          f"largest difference {dm:.2e} semitones, {db:.2e} brightness")
    for i, (r, p) in enumerate(zip(rn, pn)):
        if i not in same:
            print(f"    differs: Rust {r[0]:.3f} to {r[1]:.3f}, sketch {p['start_s']:.3f} to {p['end_s']:.3f}")
    print(f"  key        Rust {rh['key']}, sketch {pl['key']}")
    rb = rh["bass"]
    pb = pl["bass"]
    key_t = lambda b: (b["start"], b["end"], b["midi"])
    sk = Counter(key_t(b) for b in pb)
    print(f"  bass       Rust {len(rb)}, sketch (over its own loop) {len(pb)}; "
          f"{sum((Counter(key_t(b) for b in rb) & sk).values())} identical in start, end and pitch")
    # The sketch's bassline over the Rust loop's hits and hum notes as the sketch read them
    hits = [lp.LoopHit(sample=h["sample"], src=h["src"], role=h["role"], vel=h["vel"], bright=h["bright"],
                       dur=h["dur"], slot=h["slot"]) for h in rl["hits"]]
    notes = [(p["start_s"], p["end_s"], p["midi"], p["brt"]) for p in pn]
    if len(notes) >= 2:
        root, scale = lp.best_key(notes)
        over = form.bassline(notes, root, scale, hits, bars, 60.0 / rl["bpm"] / 4, sr)
    else:
        over = []
    oo = [(b.start, b.end, b.midi) for b in over]
    ro = [key_t(b) for b in rb]
    print(f"  bass       sketch's bassline over the Rust loop: {len(over)} notes; Rust {len(rb)}; "
          f"{'all identical' if oo == ro else f'{sum(a == b for a, b in zip(oo, ro))} of {max(len(oo), len(ro))} identical in order'}")
    if oo != ro:
        for a, b in zip(oo, ro):
            if a != b:
                print(f"    differs: sketch {a}, Rust {b}")
                break
    if over and len(over) == len(rb):
        dv = max(abs(a.vel - b["vel"]) for a, b in zip(over, rb))
        dr = max(abs(a.brt - b["brt"]) for a, b in zip(over, rb))
        print(f"             largest difference {dv:.2e} velocity, {dr:.2e} brightness")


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
    compare_hum(rust, rl, py)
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
        key = rust["hum"]["key"]
        bass = [lp.BassNote(start=b["start"], end=b["end"], midi=b["midi"], vel=b["vel"], brt=b["brt"])
                for b in rust["hum"]["bass"]]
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
