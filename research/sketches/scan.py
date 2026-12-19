"""His keeper's neighbourhood, and what his first session cost.

    uv run python sketches/scan.py [--keeper PRESET] [--jobs 3]   # every knob moved alone, at his keeper and at every starting point
    uv run python sketches/scan.py --replay                       # his logged renders, measured for failures and near-duplicates

The scan renders each continuous knob at 13 points along its slider's travel, everything else held, in
three kinds of place: at his keeper (a preset, by default the first he saved), and at every starting point
of every world on two stretches (his keeper's beatbox stretch as he read it, and a plain hum stretch).
Each render's distance from the render it was moved away from (audition.distance, 1.0 a typical pair of
his renders) gives, per knob:

- its band at the keeper: how much of the slider's travel around his setting stays within 0.16 of his
  keeper, the median size of the single-knob moves he made by hand. Under a tenth of the travel is narrow.
- its sensitivity: the distance a twelfth of the travel moves the sound, at each place. Its Nearby scale
  is its world's median sensitivity over its own (median over places), clipped to 0.25..4; a world's spec
  carries it (`.nearby(...)`) where it differs from 1 by more than a quarter, so each Nearby step changes
  the sound by about as much whichever knob moves.
- flat: at no place does its whole travel move the sound by 0.12 (twice a near-duplicate). A knob flat
  at his keeper and everywhere else is removed.

Results go to out/workbench/scan/ (report.json and features); the renders are made in scratch folders
and not kept. `--replay` reads out/workbench/session.jsonl and measures the renders he heard.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audition  # noqa: E402
import batch  # noqa: E402
import render  # noqa: E402
import workbench  # noqa: E402

POSITIONS = np.linspace(0.0, 1.0, 13)
HIS_MOVE = 0.16  # the median distance of the single-knob moves he made by hand (audition.py)
NARROW = 0.1  # a band under this share of the slider's travel
FLAT = 2 * audition.NEAR_DUPLICATE
HUM = {"take": "golden/takedown1", "prep": {"start": 28.0, "end": 53.0, "grid": "off", "strength": 1.0, "swing": 0.0, "bpm": 0.0,
                                            "speed": 1.0, "transpose": 0.0}}


def places(keeper: dict) -> list[dict]:
    """Where knobs are moved from: his keeper, then every starting point on his keeper's stretch and on a hum stretch."""
    out = [{"label": f"keeper: {keeper['name']}", "world": keeper["world"], "knobs": dict(keeper["knobs"]), "seed": keeper["seed"],
            "take": keeper["take"], "prep": dict(keeper["prep"]), "keeper": True}]
    for wid, m in workbench.WORLD.items():
        for name in m.SPEC.starts:
            for stretch, src in (("his beatbox stretch", keeper), ("a hum stretch", HUM)):
                out.append({"label": f"{wid} {name}, {stretch}", "world": wid, "knobs": m.SPEC.start(name), "seed": 0,
                            "take": src["take"], "prep": dict(src["prep"]), "keeper": False})
    return out


def jobs(pl: list[dict]) -> list[tuple[int, dict, dict]]:
    """(index, request, what it is): each place's own render, then each knob at each point of its travel."""
    out = []
    for j, p in enumerate(pl):
        spec = workbench.WORLD[p["world"]].SPEC
        req = {k: p[k] for k in ("take", "prep", "world", "knobs", "seed")}
        out.append((len(out), req, {"place": j, "knob": None}))
        for k in spec.knobs:
            if k.kind == "choice":
                continue
            here = k.to_pos(p["knobs"][k.id])
            for pos in POSITIONS:
                if abs(pos - here) < 1e-6:
                    continue
                v = k.from_pos(pos)
                if v == p["knobs"][k.id]:
                    continue
                out.append((len(out), {**req, "knobs": {**req["knobs"], k.id: v}}, {"place": j, "knob": k.id, "pos": float(pos), "value": v}))
    return out


def run_all(todo: list[tuple[int, dict, dict]], here: Path, n_jobs: int) -> dict[int, dict]:
    feats = here / "features"
    feats.mkdir(parents=True, exist_ok=True)
    done: dict[int, dict] = {}
    log = here / "renders.jsonl"
    if log.exists():  # resume
        for line in log.open():
            r = json.loads(line)
            done[r["i"]] = r
    left = [(i, req) for i, req, _ in todo if i not in done]
    print(f"{len(todo)} renders, {len(todo) - len(left)} done before; {len(left)} to go", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(n_jobs, mp_context=get_context("spawn"), initializer=batch.init,
                             initargs=(str(here / "scratch"), str(feats))) as ex, log.open("a") as f:
        flying, it = set(), iter(left)
        while True:
            for job in it:
                flying.add(ex.submit(batch.work, job))
                if len(flying) >= 2 * n_jobs:
                    break
            if not flying:
                break
            fin, flying = wait(flying, return_when=FIRST_COMPLETED)
            for x in fin:
                r = x.result()
                done[r["i"]] = r
                f.write(json.dumps({"i": r["i"], "failures": r["failures"]}) + "\n")
                f.flush()
                if len(done) % 100 == 0:
                    print(f"{len(done)} of {len(todo)} ({(time.time() - t0) / 60:.1f} min)", flush=True)
    shutil.rmtree(here / "scratch", ignore_errors=True)
    return done


def scan(a: argparse.Namespace) -> None:
    keeper = json.loads(a.keeper.read_text())
    workbench.load_worlds()
    here = workbench.OUT / "scan"
    pl = places(keeper)
    todo = jobs(pl)
    done = run_all(todo, here, a.jobs)
    feat = lambda i: audition.load(here / "features" / f"{i}.npz") if (here / "features" / f"{i}.npz").exists() else None  # noqa: E731
    base = {what["place"]: i for i, _, what in todo if what["knob"] is None}
    curves: dict[tuple[int, str], list[tuple[float, float]]] = defaultdict(list)
    for i, _, what in todo:
        if what["knob"] is None:
            continue
        a_f, b_f = feat(i), feat(base[what["place"]])
        if a_f is None or b_f is None:
            continue
        curves[(what["place"], what["knob"])].append((what["pos"], audition.distance(a_f, b_f)))
    report = {"keeper": keeper["name"], "his_move": HIS_MOVE, "places": [p["label"] for p in pl], "knobs": {}}
    for wid, m in workbench.WORLD.items():
        for k in m.SPEC.knobs:
            if k.kind == "choice":
                continue
            rows = []
            for j, p in enumerate(pl):
                if p["world"] != wid or (j, k.id) not in curves:
                    continue
                c = sorted(curves[(j, k.id)])
                here_pos = k.to_pos(p["knobs"][k.id])
                pos = np.array([q for q, _ in c] + [here_pos])
                d = np.array([v for _, v in c] + [0.0])
                o = np.argsort(pos)
                pos, d = pos[o], d[o]
                near = [v for q, v in c if abs(q - here_pos) <= 1 / 12 + 1e-9]
                sens = float(np.mean(near) * 12) if near else float("nan")
                inside = pos[d < HIS_MOVE]  # the band: the contiguous run around his setting that stays within his median move
                k0 = int(np.searchsorted(pos, here_pos))
                lo_i, hi_i = k0, k0
                while lo_i > 0 and d[lo_i - 1] < HIS_MOVE:
                    lo_i -= 1
                while hi_i < len(pos) - 1 and d[hi_i + 1] < HIS_MOVE:
                    hi_i += 1
                rows.append({"place": p["label"], "keeper": p["keeper"], "at": round(here_pos, 3), "max": round(float(d.max()), 3),
                             "sensitivity": round(sens, 3), "band": round(float(pos[hi_i] - pos[lo_i]), 3), "within": len(inside),
                             "curve": [[round(float(q), 3), round(float(v), 3)] for q, v in zip(pos, d)]})
            if rows:
                report["knobs"][f"{wid}.{k.id}"] = rows
    # per world: the median sensitivity, and each knob's Nearby step against it
    for wid, m in workbench.WORLD.items():
        sens = {k: np.nanmedian([r["sensitivity"] for r in rows]) for k, rows in report["knobs"].items() if k.startswith(wid + ".")}
        mid = float(np.nanmedian(list(sens.values()))) if sens else 1.0
        for k, s in sens.items():
            for r in report["knobs"][k]:
                r["world_median_sensitivity"] = round(mid, 3)
            report["knobs"][k].append({"summary": True, "sensitivity": round(float(s), 3), "nearby": round(float(np.clip(mid / s, 0.25, 4.0)), 2),
                                       "flat_everywhere": all(r["max"] < FLAT for r in report["knobs"][k] if "max" in r)})
    failed = Counter(r["failures"][0].split(":")[0] for r in done.values() if r["failures"])
    report["failures"] = dict(failed)
    (here / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print_report(report)


def print_report(report: dict) -> None:
    print(f"\nat his keeper ({report['keeper']}): band = slider travel around his setting within {HIS_MOVE} of it; narrow under {NARROW}")
    print(f"{'knob':16s} {'at':>5s} {'band':>5s} {'±1/12':>6s} {'max':>5s}   curve (position: distance)")
    for name, rows in report["knobs"].items():
        for r in rows:
            if r.get("keeper"):
                curve = " ".join(f"{q:.2f}:{v:.2f}" for q, v in r["curve"])
                flag = " narrow" if r["band"] < NARROW else ""
                print(f"{name:16s} {r['at']:5.2f} {r['band']:5.2f} {r['sensitivity'] / 12:6.3f} {r['max']:5.2f}{flag}   {curve}")
    print("\nevery knob, over his keeper and every starting point on two stretches:")
    print(f"{'knob':18s} {'places':>6s} {'max (min..median)':>18s} {'sensitivity':>11s} {'nearby step':>11s}  flat")
    for name, rows in report["knobs"].items():
        pts = [r for r in rows if "max" in r]
        s = next(r for r in rows if r.get("summary"))
        mx = [r["max"] for r in pts]
        print(f"{name:18s} {len(pts):6d} {min(mx):8.2f}..{np.median(mx):<8.2f} {s['sensitivity']:11.3f} {s['nearby']:11.2f}  {'FLAT' if s['flat_everywhere'] else ''}")
    if report.get("failures"):
        print("\nfailures among the scan's renders:", report["failures"])


def replay(a: argparse.Namespace) -> None:
    rows = [json.loads(line) for line in workbench.LOG.open()]
    renders = [r for r in rows if r.get("kind") == "render"]
    seen, order = set(), []
    for r in renders:
        if r["id"] not in seen:
            seen.add(r["id"])
            order.append(r)
    print(f"{len(renders)} renders logged ({len(order)} distinct), sessions: "
          + ", ".join(f"{d} {n}" for d, n in sorted(Counter(r['t'][:10] for r in renders).items())))
    feats, fails, dup, missing = [], Counter(), 0, 0
    by_world = defaultdict(Counter)
    for r in order:
        wav = workbench.RENDERS / f"{r['id']}.wav"
        meta = workbench.RENDERS / f"{r['id']}.json"
        if not (wav.exists() and meta.exists()):
            missing += 1
            continue
        sr, y = batch.read_render(wav)
        prepared = workbench.take_prep.OUT / f"{json.loads(meta.read_text())['prepared']}.wav"
        take = render.read_mono(prepared)[1] if prepared.exists() else None
        f = audition.failures(y, sr, take)
        ft = audition.features(y, sr)
        _, d = audition.nearest(ft, feats)
        near_dup = d < audition.NEAR_DUPLICATE
        dup += near_dup
        feats.append(ft)
        fails.update(f[:1] or ["ok"])
        by_world[r["world"]].update(f[:1] or ["ok"])
        if near_dup:
            by_world[r["world"]]["near-duplicate of one heard before"] += 1
        if f or near_dup:
            print(f"  {r['t']} {r['world']:7s} {r['start'][:28]:28s} {', '.join(f) or ''}{' near-duplicate (%.3f)' % d if near_dup else ''}")
    n = len(feats)
    print(f"\n{n} measured ({missing} files gone): " + ", ".join(f"{k} {v}" for k, v in fails.most_common())
          + f"; {dup} near-duplicates of a render heard before")
    for w, c in by_world.items():
        print(f"  {w}: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--keeper", type=Path, default=workbench.OUT / "presets" / "loom" / "industrial-1.json")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--report", action="store_true", help="print the last scan's report again")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    workbench.log = batch.quiet
    if a.replay:
        return replay(a)
    if a.report:
        return print_report(json.loads((workbench.OUT / "scan" / "report.json").read_text()))
    scan(a)


if __name__ == "__main__":
    main()
