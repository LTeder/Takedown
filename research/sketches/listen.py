"""Slider listening page: serves sliders.html and renders the Formula voice on request.

    uv run python sketches/listen.py serve [--port 8770] [--out out/sketches/sliders]

Run from research/. On start it builds the two Rust examples, reads each take in
data/golden/ (takedown0.wav, takedown1.wav) with `arrange` unless it was read since the
take and the reader last changed, checks the page's script with node, and serves on
127.0.0.1. Each slider is an explicit list of positions (SLIDERS); the server snaps every
request to them. Renders are cached by position and played at -16 LUFS
(render.for_listening); every render and excerpt request is logged to OUT/session.jsonl.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from scipy.io import wavfile

import render

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
ROOT = RESEARCH.parent
EXAMPLES = ROOT / "target/release/examples"
TAKES = ["takedown0", "takedown1"]
GROOVES = ["as-played", "half-time", "double-time"]
SLIDERS = {
    "swing": [round(i * 0.02, 2) for i in range(21)],
    "decay": [0.4, 0.5, 0.55, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
    "grit": [1, 2, 3, 4],
    "crush": [0, 1, 2, 3, 4, 5, 6],
}
NOVEMBER_SWING = 0.21  # the loop the founder heard and liked, from the first take
MAX_EXCERPT_S, MIN_EXCERPT_S = 30.0, 1.0


class Bad(Exception):
    pass


class Server(ThreadingHTTPServer):
    request_queue_size = 64  # a burst of renders must not be refused
    daemon_threads = True


def number(q: dict[str, str], name: str) -> float:
    s = q.get(name, "")
    if "_" in s:  # float() accepts 1_0
        raise Bad(f"{name} must be a number")
    try:
        v = float(s)
    except ValueError:
        raise Bad(f"{name} must be a number") from None
    if not math.isfinite(v):
        raise Bad(f"{name} must be finite")
    return v


def short_hash(*parts: bytes) -> str:
    return hashlib.sha1(b"|".join(parts)).hexdigest()[:10]


def nearest(name: str, x: float) -> int:
    pos = SLIDERS[name]
    return min(range(len(pos)), key=lambda i: abs(pos[i] - x))


def write_wav16(path: Path, y: np.ndarray, sr: int) -> None:
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    wavfile.write(tmp, sr, np.round(np.clip(y, -1, 1) * 32767).astype(np.int16))
    tmp.replace(path)  # readers never see a half-written file


class App:
    def __init__(self, out: Path):
        self.out = out.resolve()
        self.cache = self.out / "cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()  # one render at a time keeps the cache simple
        self.log_lock = threading.Lock()
        self.takes: dict[str, dict] = {}
        self.audio: dict[str, tuple[int, np.ndarray]] = {}
        self.gain: dict[str, float] = {}
        for name in TAKES:
            f = self.out / name / "take.json"
            if f.exists():
                self.takes[name] = json.loads(f.read_text())

    def log(self, entry: dict) -> None:
        """Every render and excerpt he asked for, in order: the path he took is feedback too."""
        with self.log_lock, (self.out / "session.jsonl").open("a") as f:
            f.write(json.dumps({"t": time.time(), **entry}) + "\n")

    def data(self) -> dict:
        takes = {}
        for name, info in self.takes.items():
            defaults = {}
            for g in GROOVES:
                p = json.loads((self.out / name / f"{g}.json").read_text())["params"]
                defaults[g] = {"decay": p["tight"], "grit": p["hold"], "crush": p["outbits"]}
            read = max(0.0, info["swing_read"])
            markers = [{"label": "what your take showed", "value": read}]
            if name == "takedown0":
                markers.append({"label": "your November loop", "value": NOVEMBER_SWING})
            takes[name] = {"info": info, "defaults": defaults, "markers": markers,
                           "swing_default": SLIDERS["swing"][nearest("swing", read)]}
        return {"takes": takes, "grooves": GROOVES, "sliders": SLIDERS}

    def render(self, q: dict[str, str]) -> Path:
        take, groove = q.get("take", ""), q.get("groove", "")
        if take not in self.takes or groove not in GROOVES:
            raise Bad("unknown take or groove")
        idx = {name: nearest(name, number(q, name)) for name in SLIDERS}
        why = q.get("why", "")
        why = why if why in ("surprise", "use", "reset", "") else "other"
        self.log({"take": take, "groove": groove, **{k: SLIDERS[k][i] for k, i in idx.items()}, "why": why})
        src_json = (self.out / take / f"{groove}.json").read_bytes()
        stamp = short_hash(src_json, str((EXAMPLES / "render_export").stat().st_mtime_ns).encode())
        (self.cache / stamp).mkdir(exist_ok=True)  # a rebuilt voice or new export gets a new directory
        wav = self.cache / stamp / (f"{take}-{groove}-" + "-".join(str(idx[k]) for k in SLIDERS) + ".wav")
        if wav.exists():
            return wav
        with self.lock:
            if not wav.exists():
                export = json.loads(src_json)
                export["swing"] = SLIDERS["swing"][idx["swing"]]
                export["params"].update(tight=SLIDERS["decay"][idx["decay"]], hold=SLIDERS["grit"][idx["grit"]],
                                        outbits=SLIDERS["crush"][idx["crush"]])
                with tempfile.TemporaryDirectory() as d:
                    src, raw = Path(d) / "export.json", Path(d) / "raw.wav"
                    src.write_text(json.dumps(export))
                    r = subprocess.run([str(EXAMPLES / "render_export"), str(src), "--out", str(raw), "--last-cycle"],
                                       capture_output=True, text=True)
                    if r.returncode:
                        raise RuntimeError(r.stderr.strip() or "render failed")
                    sr, x = render.read_mono(raw)
                y, _ = render.for_listening(x, sr)
                write_wav16(wav, y, sr)
        return wav

    def take_audio(self, take: str) -> tuple[int, np.ndarray]:
        if take not in self.audio:
            self.audio[take] = render.read_mono(ROOT / "research/data/golden" / f"{take}.wav")
        return self.audio[take]

    def excerpt(self, q: dict[str, str]) -> Path:
        take = q.get("take", "")
        if take not in self.takes:
            raise Bad("unknown take")
        a, b = number(q, "from"), number(q, "to")
        info = self.takes[take]
        a = min(max(a, 0.0), max(0.0, info["seconds"] - MIN_EXCERPT_S))
        b = min(max(b, a + MIN_EXCERPT_S), a + MAX_EXCERPT_S, info["seconds"])
        a = max(0.0, min(a, b - MIN_EXCERPT_S))
        self.log({"take": take, "excerpt": [round(a, 2), round(b, 2)]})
        src = ROOT / "research/data/golden" / f"{take}.wav"
        st = src.stat()
        d = self.cache / short_hash(str(st.st_mtime_ns).encode(), str(st.st_size).encode())
        d.mkdir(exist_ok=True)  # a re-read take gets a new directory
        wav = d / f"{take}-excerpt-{round(a * 1000)}-{round(b * 1000)}.wav"
        if wav.exists():
            return wav
        with self.lock:
            if not wav.exists():
                sr, x = self.take_audio(take)
                if take not in self.gain:  # one gain per take: excerpts keep their relative levels
                    r0, r1 = info["region_s"]
                    loop = x[int(r0 * sr):int(r1 * sr)]
                    self.gain[take] = 10 ** (min(30.0, render.TARGET_LUFS - render.lufs(loop, sr)) / 20)
                y = x[int(a * sr):int(b * sr)] * self.gain[take]
                t = 0.7  # the soft clip of render.for_listening
                over = np.abs(y) > t
                y[over] = np.sign(y[over]) * (t + (0.98 - t) * np.tanh((np.abs(y[over]) - t) / (0.98 - t)))
                write_wav16(wav, y, sr)
        return wav


def make_handler(app: App, page: Path):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    self.send(200, page.read_bytes(), "text/html; charset=utf-8")
                elif u.path == "/data.json":
                    self.send(200, json.dumps(app.data()).encode(), "application/json")
                elif u.path in ("/render", "/excerpt"):
                    wav = app.render(q) if u.path == "/render" else app.excerpt(q)
                    self.send(200, wav.read_bytes(), "audio/wav")
                else:
                    self.send(404, b"not found", "text/plain")
            except Bad as e:
                self.send(400, str(e).encode(), "text/plain")
            except Exception as e:  # shown by the page under the transport
                self.send(500, str(e).encode(), "text/plain")

    return Handler


def check_script(page: Path) -> None:
    """A page whose script has a syntax error is blank, so refuse to serve it."""
    node = shutil.which("node")
    if not node:
        print("node not found: page script not checked")
        return
    js = "\n".join(re.findall(r"<script>(.*?)</script>", page.read_text(), re.S))
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "page.js"
        f.write_text(js)
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    if r.returncode:
        sys.exit("sliders.html script fails node --check:\n" + r.stderr)


def prepare(out: Path) -> None:
    """Builds the examples (a no-op when they are current) and reads a take again whenever the
    reader or the take is newer than what was read, so a changed lens never plays a stale loop."""
    subprocess.run(["cargo", "build", "--release", "-p", "takedown-drums", "--examples"], cwd=ROOT, check=True)
    for name in TAKES:
        wav, info = RESEARCH / "data/golden" / f"{name}.wav", out / name / "take.json"
        newest = max((EXAMPLES / "arrange").stat().st_mtime, wav.stat().st_mtime) if wav.exists() else 0
        if wav.exists() and (not info.exists() or info.stat().st_mtime < newest):
            print(f"reading {wav.name} ...")
            subprocess.run([str(EXAMPLES / "arrange"), str(wav), "--out", str(out / name)], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["serve"])
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--out", type=Path, default=RESEARCH / "out/sketches/sliders")
    args = ap.parse_args()
    page = HERE / "sliders.html"
    check_script(page)
    prepare(args.out)
    app = App(args.out)
    if not app.takes:
        sys.exit("no takes found in data/golden/")
    srv = Server(("127.0.0.1", args.port), make_handler(app, page))
    print(f"http://127.0.0.1:{args.port}/  (takes: {', '.join(app.takes)})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
