"""Cut the four excerpts every sound world renders, at -16 LUFS.

    uv run python sketches/worlds_material.py

Writes out/sketches/worlds/_material/takedown<T>-<from>-<to>.wav. The four
cover what the founder's takes do: steady beatbox, hum, abstract breath, and a
dense mix of both. They were picked from 25 s windows of the evidence
(activity, voiced share, onset rate and regularity, centroid, breathiness).
The world sketches (world_*.py) read these files, so every world renders the
same material and the listening page can set them side by side.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "sketches" / "worlds" / "_material"
# (take, from s, to s): steady beatbox, hum, abstract breath, dense mix
CUTS = [(0, 65, 90), (1, 28, 53), (1, 152, 180), (0, 149, 179)]


def cut(take: int, a: int, b: int, out: Path) -> Path:
    sr, x = render.read_mono(ROOT / "data" / "golden" / f"takedown{take}.wav")
    y, _ = render.for_listening(x[int(a * sr) : int(b * sr)], sr)
    path = out / f"takedown{take}-{a}-{b}.wav"
    wavfile.write(path, sr, (np.clip(y, -1, 1) * 32767).astype(np.int16))
    return path


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    out.mkdir(parents=True, exist_ok=True)
    for t, a, b in CUTS:
        print(cut(t, a, b, out))


if __name__ == "__main__":
    main()
