"""What every sound world offers the workbench: its knobs, its starting points, and one render call.

A world module (world_strings.py, world_loom.py, world_router.py, world_plate.py) defines

    SPEC: WorldSpec                      # its knobs and named starting points, in plain words
    def render(wav: Path, knobs: Mapping[str, float | str], seed: int = 0) -> tuple[np.ndarray, int]

`render` reads a prepared take (mono, 48 kHz, levelled to -16 LUFS by take_prep.py or
worlds_material.py), follows it, and returns the world's audio (float, mono `(n,)` or stereo
`(n, 2)`, about the take's length) and the sample rate, before any levelling: the caller levels.
`knobs` holds a value for every knob in SPEC; `SPEC.start(name)` gives a starting point's values.
A starting point renders exactly what the world's own command line renders for that setting.

The spec is plain data (`SPEC.to_json()`), so a later Rust app or plugin can read the same knobs
and the same saved presets. Knobs are about the sound a world makes and how closely it follows
the take; reading the take (crop, speed, transpose, quantise) is shared and lives in take_prep.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import threading
import warnings
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import precheck  # noqa: E402

ROOT = HERE.parent
BIN = ROOT.parent / "target" / "release" / "takedown"
CACHE = ROOT / "out" / "sketches" / "worlds" / "_analysis"


@dataclass(frozen=True)
class Knob:
    """One control. `kind` is "float", "int" or "choice"; a choice knob lists its `choices`."""

    id: str
    label: str
    help: str
    lo: float = 0.0
    hi: float = 1.0
    default: float | str = 0.5
    step: float = 0.0  # 0 means continuous
    unit: str = ""
    kind: str = "float"
    choices: tuple[str, ...] = ()
    # how a slider's travel maps to the range: "lin"; "log" (lo > 0: equal travel for equal ratios, so a
    # multiplier's 1.0 sits near the middle); "cube" (most of the travel on the small values)
    taper: str = "lin"
    # how far Nearby moves this knob, against its world's others: under 1 where a small move changes the sound a lot (scan.py)
    nearby: float = 1.0

    def to_pos(self, v: float) -> float:
        """Where value `v` sits on the slider's travel, 0 to 1 (the page's toPos)."""
        if self.taper == "log":
            return float(np.log(v / self.lo) / np.log(self.hi / self.lo))
        if self.taper == "cube":
            return float(np.cbrt((v - self.lo) / (self.hi - self.lo)))
        return float((v - self.lo) / (self.hi - self.lo))

    def from_pos(self, p: float) -> float:
        """The value at slider position `p`, rounded as the page rounds it (the page's fromPos)."""
        p = min(1.0, max(0.0, float(p)))
        if self.taper == "log":
            v = self.lo * (self.hi / self.lo) ** p
        elif self.taper == "cube":
            v = self.lo + (self.hi - self.lo) * p**3
        else:
            v = self.lo + (self.hi - self.lo) * p
        if self.kind == "int":
            v = round(v)
        elif self.step:
            v = round((v - self.lo) / self.step) * self.step + self.lo
        else:
            v = float(f"{v:.4g}")
        return min(self.hi, max(self.lo, v))

    def check(self, v: float | str) -> float | str:
        if self.kind == "choice":
            if v not in self.choices:
                raise ValueError(f"{self.id}: {v!r} is not one of {self.choices}")
            return v
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"{self.id}: {v!r} is not a number")
        x = float(v)
        if not np.isfinite(x) or x < self.lo or x > self.hi:
            raise ValueError(f"{self.id}: {x} is outside {self.lo} to {self.hi}")
        return int(round(x)) if self.kind == "int" else x


@dataclass(frozen=True)
class WorldSpec:
    id: str
    name: str
    about: str
    knobs: tuple[Knob, ...]
    # named starting points: each gives a value for every knob
    starts: dict[str, dict[str, float | str]] = field(default_factory=dict)

    def start(self, name: str) -> dict[str, float | str]:
        return dict(self.starts[name])

    def defaults(self) -> dict[str, float | str]:
        return {k.id: k.default for k in self.knobs}

    def check(self, knobs: Mapping[str, float | str]) -> dict[str, float | str]:
        """Every knob present, in range, nothing extra."""
        ids = {k.id for k in self.knobs}
        extra = set(knobs) - ids
        if extra:
            raise ValueError(f"{self.id}: unknown knobs {sorted(extra)}")
        missing = ids - set(knobs)
        if missing:
            raise ValueError(f"{self.id}: missing knobs {sorted(missing)}")
        return {k.id: k.check(knobs[k.id]) for k in self.knobs}

    def tapered(self, **tapers: str) -> WorldSpec:
        """The same spec with these knobs' tapers set."""
        unknown = set(tapers) - {k.id for k in self.knobs}
        bad = {t for t in tapers.values()} - {"lin", "log", "cube"}
        if unknown or bad:
            raise ValueError(f"tapered: unknown knobs {sorted(unknown)} or tapers {sorted(bad)}")
        for k in self.knobs:
            if tapers.get(k.id) == "log" and k.lo <= 0:
                raise ValueError(f"{k.id}: a log taper needs lo > 0")
        return replace(self, knobs=tuple(replace(k, taper=tapers.get(k.id, k.taper)) for k in self.knobs))

    def nearby(self, **scales: float) -> WorldSpec:
        """The same spec with these knobs' Nearby scales set (from scan.py: under 1 for a knob a small move changes a lot)."""
        unknown = set(scales) - {k.id for k in self.knobs if k.kind != "choice"}
        bad = {v for v in scales.values() if not 0.1 <= v <= 10}
        if unknown or bad:
            raise ValueError(f"nearby: unknown or choice knobs {sorted(unknown)} or scales out of 0.1..10 {sorted(bad)}")
        return replace(self, knobs=tuple(replace(k, nearby=scales.get(k.id, k.nearby)) for k in self.knobs))

    def to_json(self) -> dict:
        d = asdict(self)
        d["knobs"] = [asdict(k) for k in self.knobs]
        return d


def file_key(path: Path) -> str:
    """A content hash, so a cache follows the audio and not the file name."""
    return hashlib.blake2b(path.read_bytes(), digest_size=10).hexdigest()


def analysis_dir(wav: Path) -> Path:
    """Where `analysis` keeps `wav`'s CSVs: by its content and the analyser build (a rebuilt analyser analyses again)."""
    st = BIN.stat()
    return CACHE / (file_key(wav) + hashlib.blake2b(f"{st.st_size}:{st.st_mtime_ns}".encode(), digest_size=4).hexdigest())


def analysis(wav: Path) -> tuple[np.ndarray, np.ndarray]:
    """`takedown analyze` on `wav` (frames and picked onsets, as precheck.analyze returns them), cached by content."""
    d = analysis_dir(wav)
    frames, onsets = d / "take.frames.csv", d / "take.onsets.csv"
    if not (frames.exists() and onsets.exists()):
        # analysed in a folder of its own, then moved into place, so processes analysing the same take at once do not collide
        work = d.parent / f".{d.name}.{os.getpid()}.{threading.get_ident()}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            stable = work / "take.wav"
            stable.write_bytes(wav.read_bytes())
            precheck.analyze(BIN, stable, work)
            d.mkdir(parents=True, exist_ok=True)
            (work / "take.onsets.csv").replace(onsets)
            (work / "take.frames.csv").replace(frames)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # a header-only onsets file
        fr = np.atleast_1d(np.genfromtxt(frames, delimiter=",", names=True))
        on = np.atleast_1d(np.genfromtxt(onsets, delimiter=",", names=True))
    picked = on[on["picked"] == 1] if on.size and on.dtype.names else np.zeros(0, dtype=[("time_s", float), ("frame", float)])
    return fr, picked


def dump(spec: WorldSpec) -> str:
    return json.dumps(spec.to_json(), indent=1)
