"""The workbench: record or load a take, read it, and shape it through a sound world.

    uv run python sketches/workbench.py [--port 8790]

then open http://127.0.0.1:8790 (it serves only this machine). The page (workbench.html) picks a
take (the takes in data/golden/, or one recorded or loaded on the page, saved to data/takes/),
crops it, reads it (speed, transpose, quantise: take_prep.py), and renders it through one of the
sound worlds with that world's knobs (world_api.py), at -16 LUFS. Renders and prepared takes are
cached by content, settings and the code that made them under out/workbench/. Presets the founder saves go to
out/workbench/presets/<world>/<name>.json and the renders he keeps are copied to out/workbench/kept/
with readable names; every render, keep, preset and note is appended to out/workbench/session.jsonl,
which is how Claude reads what he did. `--out` puts all of it somewhere else (for testing beside a
running session).

Renders run one at a time: a world uses up to four threads, and the page only asks for the next
render once the last has come back.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import asdict, fields
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audition  # noqa: E402
import reading  # noqa: E402
import render  # noqa: E402
import take_prep  # noqa: E402
import world_api  # noqa: E402
from worlds_page import level  # noqa: E402

ROOT = world_api.ROOT
GOLDEN = ROOT / "data" / "golden"
TAKES = ROOT / "data" / "takes"
OUT = RENDERS = PREVIEWS = PRESETS = KEPT = HEARS = LOG = Path()  # set by set_out()


def set_out(out: Path) -> None:
    """Where everything the workbench writes goes (takes recorded on the page still go to data/takes)."""
    global OUT, RENDERS, PREVIEWS, PRESETS, KEPT, HEARS, LOG
    OUT = out
    RENDERS, PREVIEWS, PRESETS, KEPT, HEARS = out / "renders", out / "takes", out / "presets", out / "kept", out / "hears"
    LOG = out / "session.jsonl"
    take_prep.OUT = out / "prepared"


set_out(ROOT / "out" / "workbench")
WORLDS = ["strings", "loom", "router"]  # the order the page offers them: the founder's verdicts, best first (struck objects was dropped)
PRESET_FORMAT = {"format": "takedown-preset", "version": 1}
MAX_UPLOAD = 200 * 1024 * 1024
MAX_JSON = 256 * 1024
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")

LOCK = threading.Lock()  # one render at a time
LOG_LOCK = threading.Lock()
WORLD = {}  # id -> module
CODE = {}  # id -> content hash of the world's code as imported
SHARED = hashlib.blake2b("".join(world_api.file_key(p) for p in sorted(HERE.glob("*.py"))).encode(), digest_size=10).hexdigest()  # every sketch a world may import
STATUS = {}  # id -> "loading" | "warming" | "ready" | error text


def log(kind: str, **data) -> None:
    rec = {"t": datetime.now().isoformat(timespec="seconds"), "kind": kind, **data}
    with LOG_LOCK:
        OUT.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps(rec) + "\n")


def takes() -> list[dict]:
    out = []
    for folder, kind in ((GOLDEN, "golden"), (TAKES, "takes")):
        for p in sorted(folder.glob("*.wav")):
            out.append({"id": f"{kind}/{p.stem}", "name": p.stem, "kind": kind, "path": p})
    return out


def take_path(tid: str) -> Path:
    for t in takes():
        if t["id"] == tid:
            return t["path"]
    raise ValueError(f"no take {tid!r}")


def preview(tid: str) -> tuple[Path, dict]:
    """The whole take, mono 48 kHz at -16 LUFS for the page to play, and its waveform."""
    src = take_path(tid)
    k = world_api.file_key(src)
    wav, meta = PREVIEWS / f"{k}.wav", PREVIEWS / f"{k}.json"
    def fresh() -> bool:  # an older preview has no gain, which the page needs to play a crop at the render's loudness
        return wav.exists() and meta.exists() and "gain_db" in json.loads(meta.read_text())

    if not fresh():
        with LOCK:
            if not fresh():
                x = take_prep.load(src)
                y, gain = render.for_listening(x, take_prep.SR)
                take_prep.write(wav, y)
                take_prep.write_text(meta, json.dumps({"seconds": len(x) / take_prep.SR, "peaks": take_prep.peaks(x), "gain_db": round(gain, 2)}))
    return wav, json.loads(meta.read_text())


def prep_of(d: dict) -> take_prep.Prep:
    if not isinstance(d, dict):
        raise ValueError("prep is an object of reading settings")
    known = {f.name for f in fields(take_prep.Prep)}
    extra = set(d) - known
    if extra:
        raise ValueError(f"unknown reading settings {sorted(extra)}")
    for k, v in d.items():
        if k != "grid" and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ValueError(f"{k} is not a number")
    vals = {k: (str(v) if k == "grid" else float(v)) for k, v in d.items()}
    return take_prep.Prep(**vals)


def world_file(wid: str) -> Path:
    return HERE / f"world_{wid}.py"


def load_worlds() -> None:
    for wid in WORLDS:
        STATUS[wid] = "loading"
        try:
            code = world_api.file_key(world_file(wid)) + SHARED
            m = importlib.import_module(f"world_{wid}")
            if not hasattr(m, "SPEC") or not hasattr(m, "render"):
                raise RuntimeError("has no SPEC and render() yet")
            WORLD[wid] = m
            CODE[wid] = code
            STATUS[wid] = "warming"
        except Exception as e:  # a world that fails to load is shown as such; the others still work
            STATUS[wid] = f"unavailable: {e}"
            traceback.print_exc()


def warm() -> None:
    """Render each world once on a short stretch, so its compiled code is ready before the founder asks."""
    try:
        src = next((t["path"] for t in takes() if t["kind"] == "golden"), None)
        if src is None:
            raise RuntimeError("no take in data/golden to warm up on")
        length = len(take_prep.load(src)) / take_prep.SR
        a = min(28.0, max(0.0, length - 4.0))
        with LOCK:
            wav, _ = take_prep.prepare(src, take_prep.Prep(start=a, end=a + 3.0))
    except Exception as e:
        print(f"warm-up skipped: {e}")
        for wid in WORLD:
            STATUS[wid] = "ready"
        return
    for wid, m in WORLD.items():
        try:
            t = time.time()
            with LOCK:
                m.render(wav, m.SPEC.start(next(iter(m.SPEC.starts))), 0)
            STATUS[wid] = "ready"
            print(f"{wid} warm in {time.time() - t:.1f} s")
        except Exception as e:
            STATUS[wid] = f"failed to warm: {e}"
            traceback.print_exc()


def presets() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for wid in WORLDS:
        for p in sorted((PRESETS / wid).glob("*.json")):
            try:
                d = json.loads(p.read_text())
                if d.get("format") == PRESET_FORMAT["format"]:
                    out.setdefault(wid, []).append(d)
            except (OSError, ValueError):
                continue
    return out


def do_render(req: dict) -> dict:
    wid = req.get("world")
    if wid not in WORLD:
        raise ValueError(f"world {wid!r} is {STATUS.get(wid, 'unknown')}")
    m = WORLD[wid]
    if not isinstance(req.get("knobs"), dict):
        raise ValueError("knobs is an object of knob values")
    knobs = m.SPEC.check(req["knobs"])
    seed = req.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**31:
        raise ValueError("seed out of range")
    src = take_path(str(req.get("take")))
    prep = prep_of(req.get("prep", {}))
    h = hashlib.blake2b(digest_size=10)
    h.update(take_prep.key(src, prep).encode())
    h.update(json.dumps({"w": wid, "k": knobs, "s": seed}, sort_keys=True).encode())
    h.update(CODE[wid].encode())  # changed code renders again, once the server restarts
    rid = h.hexdigest()
    out, meta = RENDERS / f"{rid}.wav", RENDERS / f"{rid}.json"
    cached = out.exists() and meta.exists()
    if not cached:
        with LOCK:
            cached = out.exists() and meta.exists()  # the same request may have rendered while this one waited
            if not cached:
                t = time.time()
                wav, info = take_prep.prepare(src, prep)
                t_prep = time.time() - t
                y, sr = m.render(wav, knobs, seed)
                t_render = time.time() - t - t_prep
                y = np.asarray(y, dtype=np.float64)
                if not np.all(np.isfinite(y)):
                    raise RuntimeError("the world returned NaN or infinity")
                y = bar_tail(y, sr, info)
                if np.abs(y).max() < 1e-6:
                    raise ValueError("these settings made no sound from this stretch: some settings need your hits or your hum to play them "
                                     "(raise a knob that answers them), or choose another stretch")
                y, held = level_render(y, sr)
                write_wav(out, y, sr)
                audition.save(RENDERS / f"{rid}.feat.npz", audition.features(y, sr))  # for Nearby and near-duplicates
                body = int(round(info["bars_s"] * sr)) if info.get("bars_s") else len(y)  # the bars, not the tail fading to silence
                broken = audition.failures(y[:body], sr, render.read_mono(wav)[1][:body])  # what the overnight batch filters; Surprise and Nearby skip it
                take_prep.write_text(meta, json.dumps({"id": rid, "world": wid, "knobs": knobs, "seed": seed, "take": req.get("take"),
                                                       "prep": asdict(prep), "prepared": wav.stem, "reading": info, "held_back_db": held,
                                                       "failures": broken,
                                                       "seconds": round(len(y) / sr, 2), "prep_s": round(t_prep, 2), "render_s": round(t_render, 2)}))
    d = json.loads(meta.read_text())
    extra = compare(rid, req.get("compare"), req)
    if req.get("reference"):  # a render made only to measure against: not heard, not logged
        return {**d, "url": f"/audio/render/{rid}.wav", "cached": cached}
    log("render", cached=cached, start=str(req.get("start", ""))[:80], **{k: d[k] for k in ("id", "world", "knobs", "seed", "take", "prep", "render_s")},
        **{k: extra[k] for k in ("anchor_distance", "nearest_heard") if k in extra}, failures=d.get("failures", []))
    return {**d, "url": f"/audio/render/{rid}.wav", "prepared_url": f"/audio/prepared/{d['prepared']}.wav", "cached": cached, **extra}


EXPORT: Path | None = None  # --export: kept sound files are also copied here
FEATS: dict[str, audition.Feature] = {}  # render id -> features, as measured once (a render id names fixed audio)


def features_of(rid: str, make: bool = True) -> audition.Feature | None:
    """A render's search features (audition.features), cached beside it; None when its file is gone, or not yet
    measured and `make` is false (renders made before features were kept are measured only when asked for by name)."""
    if not re.fullmatch(r"[0-9a-f]{20}", rid):
        return None
    if rid in FEATS:
        return FEATS[rid]
    cache = RENDERS / f"{rid}.feat.npz"
    if cache.exists():
        FEATS[rid] = audition.load(cache)
        return FEATS[rid]
    if not make:
        return None
    wav = RENDERS / f"{rid}.wav"
    if not wav.exists():
        wav = next((KEPT / (d["file"] + ".wav") for d in kept() if d.get("id") == rid), wav)
    if not wav.exists():
        return None
    sr, y = render.read_mono(wav)
    f = audition.features(y, sr)
    audition.save(cache, f)
    return f


def compare(rid: str, ask, req: dict) -> dict:
    """How far a new render is from its anchor and from the nearest render already heard (audition.distance).

    The anchor is a keep's settings ({world, start, knobs, seed}) rendered on this render's take and reading, so the
    distance is what the knobs moved and not a change of take or reading (that render is made once and cached)."""
    if not isinstance(ask, dict):
        return {}
    f = features_of(rid)
    if f is None:
        return {}
    out = {}
    a = ask.get("anchor")
    if isinstance(a, dict) and a.get("world") == req.get("world"):
        try:  # the keep may not render on this stretch (or no longer fit its world's knobs): then there is no distance, and the render stands
            ref = do_render({**req, "start": a.get("start", ""), "knobs": a.get("knobs"), "seed": a.get("seed", 0), "compare": None, "reference": True})
        except (ValueError, RuntimeError) as e:
            out["anchor_note"] = str(e)[:200]
        else:
            fa = features_of(ref["id"]) if ref["id"] != rid else f
            if fa is not None:
                out["anchor_distance"] = round(audition.distance(f, fa), 3)
                out["anchor_render"] = ref["id"]
    heard = [str(h) for h in (ask.get("heard") or [])[:200]]  # a render heard before is the same sound: distance 0
    best, at = float("inf"), None
    for h in heard:
        fh = features_of(h, make=False)
        if fh is not None:
            dd = audition.distance(f, fh)
            if dd < best:
                best, at = dd, h
    if at is not None:
        out["nearest_heard"] = {"id": at, "distance": round(best, 3), "duplicate": best < audition.NEAR_DUPLICATE}
    return out


def dc_block(y: np.ndarray, sr: int, hz: float = 5.0) -> np.ndarray:
    """A one-pole high-pass at `hz`: the feedback web's renders sat 0.02 to 0.03 below zero throughout, which
    costs headroom and makes edits click in a DAW. At 30 Hz it takes off under 0.15 dB."""
    from scipy.signal import lfilter

    r = np.exp(-2 * np.pi * hz / sr)
    return lfilter([1.0, -1.0], [1.0, -r], y, axis=0)


def bar_tail(y: np.ndarray, sr: int, info: dict) -> np.ndarray:
    """A render of whole bars ends with its tail: as long as the bars plus the room tone after them, the first
    half of the tail left to ring and the second faded to silence."""
    if not info.get("bars_s"):
        return y
    end = int(round((info["bars_s"] + info.get("tail_s", 0.0)) * sr))
    if len(y) < end:
        y = np.concatenate([y, np.zeros((end - len(y),) + y.shape[1:])])
    y = y[:end].copy()
    a = int(round((info["bars_s"] + info.get("tail_s", 0.0) / 2) * sr))
    w = np.cos(np.linspace(0, np.pi / 2, end - a)) ** 2
    y[a:end] *= w[:, None] if y.ndim == 2 else w
    return y


def level_render(y: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """The worlds page's levelling (-16 LUFS by the mid channel, soft clip above 0.7), with the gain held back
    so the loudest peak goes at most 3 dB into the clip: a render that is mostly sub-bass would otherwise be
    pushed hard into it. DC is taken out first. Returns the audio and how many dB it was held back."""
    y = dc_block(y, sr)
    mid = y.mean(axis=1) if y.ndim == 2 else y
    want = 10 ** ((render.TARGET_LUFS - render.lufs(mid, sr)) / 20)
    gain = min(want, 0.7 * 10 ** (3 / 20) / float(np.abs(y).max()))
    return level(y * gain / want, sr), round(float(20 * np.log10(want / gain)), 1)


def write_wav(path: Path, y: np.ndarray, sr: int) -> None:
    """Mono or stereo, 16-bit, written whole or not at all."""
    from scipy.io import wavfile

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.stem}.{threading.get_ident()}.tmp.wav")
    wavfile.write(tmp, sr, (np.clip(y, -1, 1) * 32767).astype(np.int16))
    tmp.replace(path)


def hears(pid: str) -> dict:
    """What a world hears in a prepared take: the onsets and pitch it reads (takedown analyze), and two stems
    to play under it, a click on each onset and a sine on the voiced pitch (as eval/listen.py writes for a take)."""
    if not re.fullmatch(r"[0-9a-f]{20}", pid):
        raise ValueError("bad prepared take id")
    wav = take_prep.OUT / f"{pid}.wav"
    if not wav.is_file():
        raise ValueError("that prepared take is gone: render again")
    meta, clicks, sine = HEARS / f"{pid}.json", HEARS / f"{pid}.clicks.wav", HEARS / f"{pid}.sine.wav"
    if not (meta.exists() and clicks.exists() and sine.exists()):
        with LOCK:
            if not (meta.exists() and clicks.exists() and sine.exists()):
                fr, picked = world_api.analysis(wav)
                sr, x = render.read_mono(wav)
                n = len(x)
                on = np.asarray(picked["time_s"], float) if len(picked) else np.zeros(0)
                c = np.zeros(n)
                tb = np.arange(int(0.012 * sr)) / sr
                blip = 0.6 * np.sin(2 * np.pi * 2000 * tb) * np.exp(-tb / 0.003)
                for t in on:
                    a = int(t * sr)
                    c[a : a + len(blip)] += blip[: max(0, n - a)]
                ft = np.asarray(fr["time_s"], float)
                f0 = np.where(np.asarray(fr["voiced"]) > 0, np.asarray(fr["f0_hz"], float), 0.0)
                ts = np.arange(n) / sr
                fs = np.interp(ts, ft, f0) if len(ft) else np.zeros(n)
                on_v = np.interp(ts, ft, (f0 > 0).astype(float)) if len(ft) else np.zeros(n)
                k = max(1, int(0.01 * sr))
                env = np.convolve(on_v, np.ones(k) / k, mode="same")  # 10 ms ramps where voicing starts and stops
                ph = 2 * np.pi * np.cumsum(np.where(fs > 0, fs, 0.0)) / sr
                take_prep.write(clicks, c)
                take_prep.write(sine, 0.3 * env * np.sin(ph))
                step = 2  # 100 frames a second is plenty to draw
                take_prep.write_text(meta, json.dumps({
                    "seconds": n / sr, "onsets": [round(float(t), 3) for t in on],
                    "f0": [[round(float(t), 3), round(float(f), 1)] for t, f in zip(ft[::step], f0[::step])],
                }))
    return {**json.loads(meta.read_text()), "clicks_url": f"/audio/hears/{pid}.clicks.wav", "sine_url": f"/audio/hears/{pid}.sine.wav"}


def read_prepared(pid: str) -> dict:
    """The reading of a prepared take (reading.read: hits with roles, notes, key), cached beside its stems."""
    if not re.fullmatch(r"[0-9a-f]{20}", pid):
        raise ValueError("bad prepared take id")
    wav, meta = take_prep.OUT / f"{pid}.wav", HEARS / f"{pid}.reading.json"
    if not wav.is_file():
        raise ValueError("that prepared take is gone: render again")
    if not meta.exists():
        with LOCK:
            if not meta.exists():
                take_prep.write_text(meta, json.dumps(reading.read(wav)))
    return json.loads(meta.read_text())


def root_of(r: dict, root) -> int | None:
    """The kick layer's root: the one asked for (the project's key), else the reading's key, else none (reading's default)."""
    if root not in (None, ""):
        k = int(root)
        if not 0 <= k < 12:
            raise ValueError("root is 0 to 11 (C to B)")
        return k
    return r["key"]["root"] if r.get("key") else None


def layer(pid: str, root) -> dict:
    """The kick layer under a prepared take: a click and a tuned sub on every kick the lens finds."""
    r = read_prepared(pid)
    k = root_of(r, root)
    wav = HEARS / f"{pid}.kick{'' if k is None else k}.wav"
    if not wav.exists():
        with LOCK:
            if not wav.exists():
                take_prep.write(wav, reading.kick_layer(r, take_prep.SR, k))
    n = sum(h["role"] == "kick" for h in r["hits"])
    name = reading.NAMES[reading.DEFAULT_ROOT if k is None else k]
    return {"url": f"/audio/hears/{wav.stem}.wav", "kicks": n, "root": name, "key": r["key"]["name"] if r.get("key") else None,
            "roles": {role: sum(h["role"] == role for h in r["hits"]) for role in reading.GM}}


def reading_summary(pid: str) -> dict:
    """What the page needs of a reading: its key and how many hits of each role."""
    r = read_prepared(pid)
    return {"key": r.get("key"), "roles": {role: sum(h["role"] == role for h in r["hits"]) for role in reading.GM}, "notes": len(r["notes"])}


def kept() -> list[dict]:
    out = []
    for p in sorted(KEPT.glob("*.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("file"), str) and isinstance(d.get("prep"), dict):
            out.append(d)
    return out


def keep(req: dict) -> list[dict]:
    """Copy a render to kept/ under a name that says what it is, or take it out again."""
    rid = str(req.get("render", ""))
    if not re.fullmatch(r"[0-9a-f]{20}", rid):
        raise ValueError("no such render")
    old = [d for d in kept() if d.get("id") == rid]
    if req.get("keep") and old:  # already kept
        return kept()
    if not req.get("keep"):
        for d in old:
            for suffix in (".wav", ".json", ".mid", ".kick.wav", ".loop.wav"):
                (KEPT / (d["file"] + suffix)).unlink(missing_ok=True)
                if EXPORT:
                    (EXPORT / (d["file"] + suffix)).unlink(missing_ok=True)
    else:
        if not ((RENDERS / f"{rid}.json").exists() and (RENDERS / f"{rid}.wav").exists()):
            raise ValueError("that render's file is gone: render it again to keep it")
        d = json.loads((RENDERS / f"{rid}.json").read_text())
        name = WORLD[d["world"]].SPEC.name if d["world"] in WORLD else d["world"]
        start = re.sub(r"[^A-Za-z0-9]+", "-", str(req.get("start", "")))[:40].strip("-")
        rd, pp = d.get("reading") or {}, d.get("prep") or {}
        try:
            r, why = read_prepared(d["prepared"]), None
        except (OSError, ValueError) as e:  # the prepared take may have been cleared
            r, why = None, e
        key = ((r or {}).get("key") or {}).get("name", "")
        track = pp.get("fit_bpm") or pp.get("bars")
        tag = "-".join(x for x in (f"{float(rd['read_bpm']):g}bpm" if track and rd.get("read_bpm") else "", key.replace("#", "s"),
                                   f"{int(pp['bars'])}bars" if pp.get("bars") else "") if x)  # the render's tempo, key and bars, for Media Explorer
        stamp = datetime.now()
        file = re.sub(r"-+", "-", f"{name}-{start}-{tag}-{stamp:%Y-%m-%d-%H%M%S}-{rid[:6]}".replace(" ", "-")).lower()
        KEPT.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RENDERS / f"{rid}.wav", KEPT / f"{file}.wav")
        extra = {}
        try:  # the reading as MIDI, and the kick layer, beside the render
            if r is None:
                raise ValueError(why)
            bpm = float(rd.get("read_bpm") or 0) or 120.0  # the tempo of the take as read
            reading.write_mid(KEPT / f"{file}.mid", r, bpm)
            extra["mid"] = f"{file}.mid"
            if any(h["role"] == "kick" for h in r["hits"]):
                shutil.copyfile(HEARS / (layer(d["prepared"], req.get("root"))["url"].split("/")[-1]), KEPT / f"{file}.kick.wav")
                extra["kick"] = f"{file}.kick.wav"
            if rd.get("bars_s"):  # the bars as a loop: the tail folded onto the start
                from scipy.io import wavfile

                sr, y = wavfile.read(KEPT / f"{file}.wav")
                y = y.astype(np.float64) / 32768.0
                n = int(round(rd["bars_s"] * sr))
                lp, tail = y[:n].copy(), y[n:]
                for i in range(0, len(tail), n):  # a tail longer than the bars wraps round again
                    lp[: len(tail[i : i + n])] += tail[i : i + n]
                peak = float(np.abs(lp).max())
                if peak > 0.999:
                    lp *= 0.999 / peak
                write_wav(KEPT / f"{file}.loop.wav", lp, sr)
                extra["loop"] = f"{file}.loop.wav"
        except (OSError, ValueError) as e:
            extra["export_note"] = f"no MIDI or kick layer: {e}"
        take_prep.write_text(KEPT / f"{file}.json", json.dumps({**d, "file": file, "start": str(req.get("start", ""))[:80],
                                                                 "kept": stamp.isoformat(timespec="seconds"), **extra}, indent=1) + "\n")
        if EXPORT:  # a copy of the sound files where Reaper's Media Explorer looks; kept/ stays the record
            EXPORT.mkdir(parents=True, exist_ok=True)
            for f in [f"{file}.wav", *(extra[k] for k in ("mid", "kick", "loop") if k in extra)]:
                shutil.copyfile(KEPT / f, EXPORT / f)
    log("keep", render=rid, keep=bool(req.get("keep")))
    return kept()


def sheets() -> list[dict]:
    """The sheets batch.py made (out/workbench/sheets/), newest first, each with its renders as the page lists
    them. Which half of a sheet a render came from stays in the file: the page never sees it."""
    out = []
    for p in sorted((OUT / "sheets").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if d.get("format") != "takedown-sheet":
            continue
        items = []
        for n, it in enumerate(d.get("items", []), 1):
            meta = RENDERS / f"{it.get('id')}.json"
            if not (re.fullmatch(r"[0-9a-f]{20}", str(it.get("id", ""))) and meta.exists()):
                continue
            r = json.loads(meta.read_text())
            items.append({**r, "n": n, "start": str(it.get("start", "")), "origin": "sheet", "sheet": d.get("name", p.stem),
                          "url": f"/audio/render/{r['id']}.wav", "prepared_url": f"/audio/prepared/{r['prepared']}.wav"})
        out.append({"name": d.get("name", p.stem), "made": d.get("made", ""), "question": d.get("question", ""), "items": items})
    return out


def open_kept() -> None:
    """Show the kept folder in Finder, Explorer or the desktop's file manager."""
    KEPT.mkdir(parents=True, exist_ok=True)
    cmd = {"darwin": ["open"], "win32": ["explorer"]}.get(sys.platform, ["xdg-open"])
    subprocess.Popen([*cmd, str(KEPT)])


def save_preset(req: dict) -> dict:
    wid = req.get("world")
    if wid not in WORLD:
        raise ValueError(f"world {wid!r} is not available")
    name = str(req.get("name", "")).strip()
    if not NAME.match(name):
        raise ValueError("a preset name is 1 to 64 letters, digits, spaces, dots, dashes or underscores")
    rec = {**PRESET_FORMAT, "name": name, "notes": str(req.get("notes", ""))[:4000], "world": wid,
           "knobs": WORLD[wid].SPEC.check(req.get("knobs", {})), "seed": int(req.get("seed", 0)),
           "take": str(req.get("take", "")), "prep": asdict(prep_of(req.get("prep", {}))), "render": str(req.get("render", "")),
           "saved": datetime.now().isoformat(timespec="seconds")}
    path = PRESETS / wid / (re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-").lower() + ".json")
    if path.exists():  # the same name saves over it; a different name that files the same way is refused
        try:
            other = json.loads(path.read_text()).get("name")
        except (OSError, ValueError):
            other = None
        if other is not None and other != name:
            raise ValueError(f"“{other}” is already saved under almost the same name: choose another")
    take_prep.write_text(path, json.dumps(rec, indent=1) + "\n")
    log("preset", **rec)
    return presets()


def save_upload(body: bytes, name: str) -> dict:
    from scipy.io import wavfile
    import io

    try:
        sr, x = wavfile.read(io.BytesIO(body))
    except Exception as e:
        raise ValueError(f"not a WAV file this reader understands ({e}); export 16- or 24-bit PCM WAV") from e
    secs = len(x) / sr
    if not take_prep.MIN_S <= secs <= 600:
        raise ValueError(f"a take is {take_prep.MIN_S:.0f} s to 10 min long (this is {secs:.1f} s)")
    xf = x.astype(np.float64)
    if x.dtype == np.uint8:  # 8-bit WAV is offset by 128
        xf = (xf - 128) / 128
    elif np.issubdtype(x.dtype, np.integer):
        xf /= -float(np.iinfo(x.dtype).min)
    peak = float(np.abs(xf).max())
    if peak < 1e-4:
        raise ValueError("this recording is silent (its loudest sample is under -80 dBFS): check the input device")
    stem = datetime.now().strftime("%Y-%m-%d-%H%M%S") + "-" + (re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()[:40] or "take")
    TAKES.mkdir(parents=True, exist_ok=True)
    (TAKES / f"{stem}.wav").write_bytes(body)
    log("take", id=f"takes/{stem}", seconds=round(secs, 2), sr=sr)
    return {"id": f"takes/{stem}", "seconds": secs}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass

    def send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code: int = 200) -> None:
        self.send(code, json.dumps(obj).encode(), "application/json")

    def file(self, path: Path) -> None:
        if not path.is_file():
            return self.json({"error": "not found"}, 404)
        self.send(200, path.read_bytes(), "audio/wav")

    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.send(200, (HERE / "workbench.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/state":
                return self.json({"takes": [{k: v for k, v in t.items() if k != "path"} for t in takes()],
                                  "worlds": [{**WORLD[w].SPEC.to_json(), "status": STATUS[w]} if w in WORLD else
                                             {"id": w, "status": STATUS.get(w, "unknown")} for w in WORLDS],
                                  "presets": presets(), "grids": list(take_prep.GRIDS), "kept": kept(), "sheets": sheets(),
                                  "search": {"near_duplicate": audition.NEAR_DUPLICATE, "far": audition.FAR},
                                  "limits": {"min_s": take_prep.MIN_S, "max_s": take_prep.MAX_S, "speeds": take_prep.SPEEDS,
                                             "max_read_s": take_prep.MAX_READ_S}})
            if u.path == "/api/take":
                _, meta = preview(q.get("id", ""))
                return self.json({**meta, "url": "/audio/take?id=" + q.get("id", "")})
            if u.path == "/audio/take":
                return self.file(preview(q.get("id", ""))[0])
            if u.path == "/api/hears":
                return self.json(hears(q.get("prepared", "")))
            if u.path == "/api/layer":
                return self.json(layer(q.get("prepared", ""), q.get("root")))
            if u.path == "/api/reading":
                return self.json(reading_summary(q.get("prepared", "")))
            m = re.fullmatch(r"/audio/(render|prepared)/([0-9a-f]{20})\.wav", u.path)
            if m:
                path = (RENDERS if m[1] == "render" else take_prep.OUT) / f"{m[2]}.wav"
                if m[1] == "render" and not path.exists():  # a kept render outlives the render cache
                    path = next((KEPT / (d["file"] + ".wav") for d in kept() if d.get("id") == m[2]), path)
                return self.file(path)
            m = re.fullmatch(r"/audio/hears/([0-9a-f]{20})\.(clicks|sine|kick\d{0,2})\.wav", u.path)
            if m:
                return self.file(HEARS / f"{m[1]}.{m[2]}.wav")
            return self.json({"error": "not found"}, 404)
        except ValueError as e:
            return self.json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return self.json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self) -> None:
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = -1
        if n < 0:
            return self.json({"error": "bad Content-Length"}, 400)
        limit = MAX_UPLOAD if u.path == "/api/upload" else MAX_JSON
        if n > limit:
            return self.json({"error": "too large"}, 413)
        body = self.rfile.read(n)
        try:
            if u.path == "/api/upload":
                return self.json(save_upload(body, self.headers.get("X-Name", "take")))
            req = json.loads(body or b"{}")
            if not isinstance(req, dict):
                raise ValueError("expected a JSON object")
            if u.path == "/api/render":
                return self.json(do_render(req))
            if u.path == "/api/prepare":
                with LOCK:
                    wav, info = take_prep.prepare(take_path(str(req.get("take"))), prep_of(req.get("prep", {})))
                return self.json({"info": info, "url": f"/audio/prepared/{wav.stem}.wav"})
            if u.path == "/api/preset":
                return self.json(save_preset(req))
            if u.path == "/api/keep":
                return self.json(keep(req))
            if u.path == "/api/open-kept":
                open_kept()
                return self.json({"ok": True})
            if u.path == "/api/mark":
                if req.get("verdict") not in ("yes", "close", "no", None):
                    raise ValueError("verdict is yes, close, no or none")
                log("mark", render=str(req.get("render", ""))[:40], verdict=req.get("verdict"), unique=bool(req.get("unique")))
                return self.json({"ok": True})
            if u.path == "/api/note":
                log("note", text=str(req.get("text", ""))[:8000])
                return self.json({"ok": True})
            return self.json({"error": "not found"}, 404)
        except ValueError as e:
            return self.json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return self.json({"error": f"{type(e).__name__}: {e}"}, 500)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


def check_page() -> None:
    """The page's script must parse: a page that does not plays nothing and looks fine."""
    node = shutil.which("node")
    if node is None:
        print("node not found: the page's script was not syntax-checked")
        return
    page = (HERE / "workbench.html").read_text()
    script = re.search(r"<script>(.*?)</script>", page, re.S)
    tmp = OUT / "_check.js"
    OUT.mkdir(parents=True, exist_ok=True)
    tmp.write_text(script.group(1) if script else "")
    r = subprocess.run([node, "--check", str(tmp)], capture_output=True, text=True, check=False)
    tmp.unlink()
    if r.returncode != 0:
        raise SystemExit("workbench.html's script does not parse:\n" + r.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--no-warm", action="store_true", help="skip rendering each world once at start")
    ap.add_argument("--out", type=Path, default=OUT, help="where renders, presets, kept renders and the log go (default %(default)s)")
    ap.add_argument("--export", type=Path, help="also copy kept renders (with their MIDI, kick layer and loop) here: a folder Reaper's Media Explorer shows")
    a = ap.parse_args()
    set_out(a.out.resolve())
    if a.export:
        global EXPORT
        EXPORT = a.export.expanduser().resolve()
        print(f"kept renders are also copied to {EXPORT}")
    sys.stdout.reconfigure(line_buffering=True)  # its lines show as they happen, also when logged to a file
    check_page()
    if not world_api.BIN.exists():
        print("building the analyser (cargo build --release -p takedown-cli)")
        subprocess.run(["cargo", "build", "--release", "-p", "takedown-cli"], cwd=ROOT.parent, check=True)
    load_worlds()
    if a.no_warm:
        for wid in WORLD:
            STATUS[wid] = "ready"
    else:
        threading.Thread(target=warm, daemon=True).start()
    log("start", port=a.port, worlds={w: STATUS[w] for w in WORLDS})
    print(f"workbench at http://127.0.0.1:{a.port}")
    Server(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
