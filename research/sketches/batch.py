"""The overnight batch: thousands of renders of the founder's takes with random reading and world settings,
measurable failures filtered out, and a blind sheet for the workbench.

    uv run python sketches/batch.py [--hours 8] [--count N] [--jobs 3] [--name NAME] [--seed S]
    uv run python sketches/batch.py --tally NAME      # after he has been through the sheet

Every draw picks a take from data/golden/, a stretch of it, a reading (speed 0.5 to 2×, sometimes a
transposition, sometimes quantised with a strength and a swing), a world, a starting point, every knob
anywhere on its slider (as Surprise me does) and a variation. Each is rendered as the workbench renders
it, checked for measurable failures (audition.failures: mostly silent, clipped, DC, the take with an
effect on it) and measured (audition.features), and only its settings, failures and features are kept:
the audio is rendered in scratch folders that are emptied as it goes, so the workbench's caches do not
grow by thousands of files. A stopped batch resumes under the same name.

When the time or count is up, the sheet: from the renders that did not fail, 24 picked for spread
(audition.spread) and 24 drawn at random from the rest of the same pool, rendered again into the
workbench, shuffled together and written to out/workbench/sheets/NAME.json. The page lists the sheet
without saying which half a render came from. His keeps answer the sheet's question: does picking for
spread find more keepers than picking at random? `--tally` counts them.

Run it when the workbench is not in use, or expect its renders to be slower.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from datetime import datetime
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audition  # noqa: E402
import render  # noqa: E402
import take_prep  # noqa: E402
import workbench  # noqa: E402
import world_api  # noqa: E402

SHEET_FORMAT = {"format": "takedown-sheet", "version": 1}
QUESTION = "Does picking for spread find more keepers than picking at random?"


def quiet(*_a, **_k) -> None:
    """The batch's renders are not the founder's: nothing goes in his session log."""


# ------------------------------------------------------------------ drawing settings


def draw(i: int, seed: int, takes: list[tuple[str, float]], specs: dict) -> dict:
    """The i-th random setting of the batch: the same i and seed always give the same setting."""
    rng = np.random.default_rng([seed, i])
    tid, length = takes[int(rng.integers(len(takes)))]
    speed = float(np.round(np.exp(rng.uniform(np.log(0.5), np.log(2.0))), 2))
    crop = float(np.clip(rng.uniform(6.0, 15.0) * speed, take_prep.MIN_S + 0.5, min(take_prep.MAX_S, length - 0.5)))
    start = float(np.floor(rng.uniform(0.0, length - crop) * 10) / 10)
    end = float(np.floor((start + crop) * 10) / 10)
    transpose = float(rng.integers(-12, 13)) if rng.random() < 0.6 else 0.0
    if rng.random() < 0.4:
        grid, strength, swing = "off", 1.0, 0.0
    else:
        grid = str(rng.choice(["1/8", "1/16", "1/8T", "1/16T"]))
        strength = round(float(rng.uniform(0.5, 1.0)), 2)
        swing = round(float(rng.uniform(0.0, 0.3)), 2) if grid in ("1/8", "1/16") and rng.random() < 0.5 else 0.0
    wid = str(rng.choice(sorted(specs)))
    spec = specs[wid]
    name = str(rng.choice(list(spec.starts)))
    knobs = spec.start(name)
    for k in spec.knobs:
        if k.id == "base":
            continue
        knobs[k.id] = str(rng.choice(k.choices)) if k.kind == "choice" else k.from_pos(rng.random())
    return {"take": tid, "prep": {"start": start, "end": end, "grid": grid, "strength": strength, "swing": swing, "bpm": 0.0,
                                  "speed": speed, "transpose": transpose},
            "world": wid, "start": name, "knobs": knobs, "seed": int(rng.integers(1, 100000))}


# ------------------------------------------------------------------ workers

SCRATCH = Path()
FEATS = Path()


def init(scratch: str, feats: str) -> None:
    """A worker renders into its own scratch folder, analysis cache included, and logs nothing."""
    global SCRATCH, FEATS
    SCRATCH = Path(scratch) / f"w{os.getpid()}"
    FEATS = Path(feats)
    workbench.set_out(SCRATCH)
    world_api.CACHE = SCRATCH / "_analysis"
    workbench.log = quiet
    workbench.load_worlds()


def read_render(path: Path) -> tuple[int, np.ndarray]:
    sr, x = wavfile.read(path)
    return sr, x.astype(np.float64) / 32768.0


def work(job: tuple[int, dict]) -> dict:
    i, req = job
    rec = {"i": i, **req}
    t = time.time()
    try:
        d = workbench.do_render(req)
        sr, y = read_render(workbench.RENDERS / f"{d['id']}.wav")
        _, take = render.read_mono(take_prep.OUT / f"{d['prepared']}.wav")
        rec.update(id=d["id"], failures=audition.failures(y, sr, take), seconds=d["seconds"], held_back_db=d["held_back_db"])
        audition.save(FEATS / f"{i}.npz", audition.features(y, sr))
    except ValueError as e:
        rec["failures"] = ["silent" if "no sound" in str(e) else f"refused: {e}"]
    except Exception as e:  # noqa: BLE001 - one broken setting must not stop the night
        rec["failures"] = [f"error: {type(e).__name__}: {e}"[:300]]
    finally:
        shutil.rmtree(SCRATCH, ignore_errors=True)
    rec["s"] = round(time.time() - t, 2)
    return rec


# ------------------------------------------------------------------ the batch


def golden_takes() -> list[tuple[str, float]]:
    out = []
    for t in workbench.takes():
        if t["kind"] == "golden":
            seconds = len(take_prep.load(t["path"])) / take_prep.SR
            if seconds >= 10:
                out.append((t["id"], seconds))
    if not out:
        raise SystemExit("no take of 10 s or more in data/golden/")
    return out


def run(a: argparse.Namespace) -> None:
    here = workbench.OUT / "batches" / a.name
    pool_log, feats, scratch = here / "pool.jsonl", here / "features", here / "scratch"
    feats.mkdir(parents=True, exist_ok=True)
    done = [json.loads(line) for line in pool_log.open()] if pool_log.exists() else []
    if done:
        print(f"resuming {a.name}: {len(done)} rendered already")
    nxt = 1 + max((r["i"] for r in done), default=-1)
    workbench.load_worlds()
    specs = {w: m.SPEC for w, m in workbench.WORLD.items()}
    takes = golden_takes()
    deadline = time.time() + a.hours * 3600
    left = a.count - len(done) if a.count else None
    t0, n_new, fails = time.time(), 0, Counter()
    ctx = get_context("spawn")
    stop = False
    with ProcessPoolExecutor(a.jobs, mp_context=ctx, initializer=init, initargs=(str(scratch), str(feats))) as ex, pool_log.open("a") as log:
        flying = set()

        def more() -> bool:
            return not stop and time.time() < deadline and (left is None or n_new + len(flying) < left)

        try:
            while True:
                while more() and len(flying) < 2 * a.jobs:
                    flying.add(ex.submit(work, (nxt, draw(nxt, a.seed, takes, specs))))
                    nxt += 1
                if not flying:
                    break
                finished, flying = wait(flying, return_when=FIRST_COMPLETED)
                for f in finished:
                    rec = f.result()
                    log.write(json.dumps(rec) + "\n")
                    log.flush()
                    n_new += 1
                    fails.update([rec["failures"][0].split(":")[0]] if rec["failures"] else ["ok"])
                    if n_new % 50 == 0:
                        rate = n_new / (time.time() - t0) * 3600
                        print(f"{n_new} rendered ({rate:.0f} an hour); " + ", ".join(f"{k} {v}" for k, v in fails.most_common()), flush=True)
        except KeyboardInterrupt:
            stop = True
            print("stopping: keeping the renders in flight that finish, then the sheet")
            for f in wait(flying).done:
                try:
                    log.write(json.dumps(f.result()) + "\n")
                except Exception:  # noqa: BLE001 - a worker stopped by the same interrupt
                    pass
    shutil.rmtree(scratch, ignore_errors=True)
    make_sheet(a, here)


def make_sheet(a: argparse.Namespace, here: Path) -> None:
    recs = [json.loads(line) for line in (here / "pool.jsonl").open()]
    ok = [r for r in recs if not r["failures"] and (here / "features" / f"{r['i']}.npz").exists()]
    failed = Counter(r["failures"][0].split(":")[0] for r in recs if r["failures"])
    print(f"{len(recs)} rendered, {len(ok)} without a measurable failure; failures: {dict(failed) or 'none'}")
    half = a.per_half
    if len(ok) < 2 * half:
        raise SystemExit(f"too few renders for a sheet ({len(ok)}, need {2 * half}): run longer")
    feats = [audition.load(here / "features" / f"{r['i']}.npz") for r in ok]
    rng = np.random.default_rng([a.seed, 1_000_003])
    spread = audition.spread(feats, half, first=int(rng.integers(len(ok))))
    rest = [j for j in range(len(ok)) if j not in set(spread)]
    random = [int(j) for j in rng.choice(rest, size=half, replace=False)]
    picked = [(ok[j], "spread") for j in spread] + [(ok[j], "random") for j in random]
    print("rendering the sheet into the workbench…")
    workbench.set_out(a.out)
    workbench.log = quiet
    if not workbench.WORLD:
        workbench.load_worlds()
    items = []
    for r, group in picked:
        req = {k: r[k] for k in ("take", "prep", "world", "start", "knobs", "seed")}
        d = workbench.do_render(req)
        items.append({"id": d["id"], "group": group, "start": r["start"], "pool_i": r["i"]})
    order = rng.permutation(len(items))
    sheet = {**SHEET_FORMAT, "name": a.name, "made": datetime.now().isoformat(timespec="seconds"), "question": QUESTION,
             "items": [items[k] for k in order],
             "pool": {"rendered": len(recs), "ok": len(ok), "failed": dict(failed),
                      "worlds": dict(Counter(r["world"] for r in ok)), "seed": a.seed}}
    spread_sub = [feats[j] for j in spread]
    random_sub = [feats[j] for j in random]
    closest = lambda fs: min(audition.distance(x, y) for k, x in enumerate(fs) for y in fs[k + 1 :])  # noqa: E731
    sheet["pool"]["closest_pair"] = {"spread": round(closest(spread_sub), 3), "random": round(closest(random_sub), 3)}
    take_prep.write_text(workbench.OUT / "sheets" / f"{a.name}.json", json.dumps(sheet, indent=1) + "\n")
    print(f"sheet {a.name}: {len(items)} renders; closest pair, spread {sheet['pool']['closest_pair']['spread']}, "
          f"random {sheet['pool']['closest_pair']['random']} (1.0 is a typical pair of his renders)")


def tally(a: argparse.Namespace) -> None:
    workbench.set_out(a.out)
    sheet = json.loads((workbench.OUT / "sheets" / f"{a.tally}.json").read_text())
    kept = {d.get("id") for d in workbench.kept()}
    by = Counter(it["group"] for it in sheet["items"] if it["id"] in kept)
    n = Counter(it["group"] for it in sheet["items"])
    print(f"{sheet['question']}\nkept: spread {by['spread']} of {n['spread']}, random {by['random']} of {n['random']}")
    worlds = Counter(json.loads((workbench.RENDERS / f"{it['id']}.json").read_text())["world"]
                     for it in sheet["items"] if it["id"] in kept and (workbench.RENDERS / f"{it['id']}.json").exists())
    if worlds:
        print("kept by world: " + ", ".join(f"{w} {n}" for w, n in worlds.most_common()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hours", type=float, default=8.0, help="stop drawing after this long (default %(default)s)")
    ap.add_argument("--count", type=int, default=0, help="or after this many renders")
    ap.add_argument("--jobs", type=int, default=3, help="renders at once (each world uses up to four threads)")
    ap.add_argument("--name", default=f"overnight-{datetime.now():%Y-%m-%d}")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", type=Path, default=workbench.OUT, help="the workbench's folder (default %(default)s)")
    ap.add_argument("--per-half", type=int, default=24, help="renders picked for spread, and as many at random (default %(default)s)")
    ap.add_argument("--sheet-only", action="store_true", help="make the sheet from the pool already rendered")
    ap.add_argument("--tally", metavar="NAME", help="count his keeps on a sheet, by half")
    a = ap.parse_args()
    a.out = a.out.resolve()
    sys.stdout.reconfigure(line_buffering=True)
    if a.tally:
        return tally(a)
    workbench.set_out(a.out)
    if a.sheet_only:
        return make_sheet(a, workbench.OUT / "batches" / a.name)
    run(a)


if __name__ == "__main__":
    main()
