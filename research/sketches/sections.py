"""Look at a form.py piece section by section, since Claude cannot listen to it.

    uv run python sketches/sections.py FORM.pkl PIECE.wav [PIECE.wav ...] [--png OUT.png] [--kinds hum whistle noise]

Reads the form `form.py` wrote and one or more piece renders, and prints a
row per section and render. None of these numbers say whether a section
sounds good; they catch sections that are silent, smeared, deaf to the
founder's melody or busier than asked for. Compare against `mouth.wav`, the
founder's own material in the same form.

  rms        section RMS, dBFS of the WAV as written (renders are matched
             to -16 LUFS over the whole piece)
  <100 ...   share of power below 100 Hz, 100 Hz-1 kHz, 1-8 kHz, above 8 kHz
  ev/s       spectral-flux peaks per second: how many distinct events the
             ear will hear. The founder found 8 or more per second in a
             beat "a little too scattered"; abstract sections may want fewer.
  space      10th to 95th percentile of the 10 ms RMS level, dB. Under about
             12 is a wall; over about 35 is mostly silence.
  melody     for sections with notes: the share of chroma energy (60 Hz to
             2 kHz) on each note's pitch class while it sounds, averaged
             over notes, against 1/12 = 0.08 for chroma that ignores the
             notes. 0.25 or more follows the hum audibly.
  fifth      the same for the note's fifth: harmony built on the melody
             raises it.
  tail       level of the last 0.5 s of the section relative to the
             section, dB: how it hands over to the next.

With --png, draws each section of each render as a spectrogram (log
frequency, 40 Hz to 12 kHz), with the section's notes as white lines at
their sung pitch and hits as ticks at the top.
"""

from __future__ import annotations

import argparse
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).parent))
import form  # noqa: E402  (pickled Sections load as form.Section)
import render  # noqa: E402


def read(path: Path) -> tuple[int, np.ndarray]:
    sr, y = wavfile.read(path)
    y = y.astype(float) / (32768.0 if y.dtype == np.int16 else 1.0)
    return sr, (y.mean(axis=1) if y.ndim == 2 else y)


def chroma(y: np.ndarray, sr: int, hop: int) -> tuple[np.ndarray, np.ndarray]:
    """12 x frames chroma (60 Hz to 2 kHz) and frame times."""
    f, t, z = signal.stft(y, sr, nperseg=8192, noverlap=8192 - hop, boundary=None, padded=False)
    p = np.abs(z) ** 2
    keep = (f >= 60) & (f <= 2000)
    pc = np.round(69 + 12 * np.log2(f[keep] / 440)).astype(int) % 12
    c = np.zeros((12, p.shape[1]))
    for k in range(12):
        c[k] = p[keep][pc == k].sum(axis=0)
    return c / (c.sum(axis=0, keepdims=True) + 1e-20), t


def events_per_s(y: np.ndarray, sr: int) -> float:
    f, t, z = signal.stft(y, sr, nperseg=1024, noverlap=1024 - 240)
    m = np.log1p(np.abs(z) * 100)
    flux = np.maximum(0, np.diff(m, axis=1)).sum(axis=0)
    flux = flux - signal.medfilt(flux, 41)
    pk, _ = signal.find_peaks(flux, height=max(1e-9, 0.15 * flux.max()), distance=int(0.05 * sr / 240))
    return len(pk) / (len(y) / sr)


def row(sec: form.Section, fm: form.Form, y: np.ndarray, sr: int) -> str:
    seg = y[sec.start : sec.start + sec.n]
    if len(seg) < sr // 2:
        return "too short"
    rms = 20 * np.log10(np.sqrt(np.mean(seg**2)) + 1e-12)
    bal = render.balance(seg, sr).split("  centroid")[0]
    w = int(0.01 * sr)
    lv = 20 * np.log10(np.sqrt(np.mean(seg[: len(seg) // w * w].reshape(-1, w) ** 2, axis=1)) + 1e-4)  # floor -80 dBFS
    space = float(np.percentile(lv, 95) - np.percentile(lv, 10))
    tail = 20 * np.log10(np.sqrt(np.mean(seg[-sr // 2 :] ** 2)) + 1e-12) - rms
    mel = fifth = "  -  "
    if sec.notes:
        hop = 480
        c, t = chroma(seg, sr, hop)
        on, fi = [], []
        for nt in sec.notes:
            a, b = np.searchsorted(t, [nt.start / sr, nt.end / sr])
            if b > a:
                on.append(c[nt.midi % 12, a:b].mean())
                fi.append(c[(nt.midi + 7) % 12, a:b].mean())
        if on:
            mel, fifth = f"{np.mean(on):5.2f}", f"{np.mean(fi):5.2f}"
    return (f"{rms:6.1f}  {bal}  {events_per_s(seg, sr):5.1f}  {space:5.1f}  {mel}  {fifth}  {tail:+5.1f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("form", type=Path)
    ap.add_argument("wavs", type=Path, nargs="+")
    ap.add_argument("--png", type=Path)
    ap.add_argument("--kinds", nargs="*", choices=form.KINDS, help="only these section kinds")
    args = ap.parse_args()
    with args.form.open("rb") as f:
        fm, _ = pickle.load(f)
    secs = [s for s in fm.sections if not args.kinds or s.kind in args.kinds]
    renders = [(p.stem, *read(p)) for p in args.wavs]
    print(f"{'section':22s} {'render':14s}  rms     <100   100-1k  1k-8k   >8k   ev/s  space  melody fifth  tail")
    for sec in secs:
        label = f"{sec.start / fm.sr:5.1f}s {sec.kind} {sec.bars}b"
        for name, sr, y in renders:
            print(f"{label:22s} {name:14s} {row(sec, fm, y, sr)}")
    if not args.png:
        return
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(len(secs), len(renders), figsize=(5.5 * len(renders), 2.3 * len(secs)), squeeze=False)
    for i, sec in enumerate(secs):
        for j, (name, sr, y) in enumerate(renders):
            ax = axes[i][j]
            seg = y[sec.start : sec.start + sec.n + sr]
            f, t, z = signal.stft(seg, sr, nperseg=2048, noverlap=2048 - 512)
            db = 20 * np.log10(np.abs(z) + 1e-9)
            keep = (f >= 40) & (f <= 12000)
            ax.pcolormesh(t, f[keep], db[keep], vmin=db.max() - 70, vmax=db.max(), shading="auto", cmap="magma")
            ax.set_yscale("log")
            ax.set_ylim(40, 12000)
            ax.axvline(sec.n / sr, color="cyan", lw=0.8)
            for nt in sec.notes:
                hz = 440 * 2 ** ((nt.pitch - 69) / 12)
                ax.plot([nt.start / sr, nt.end / sr], [hz, hz], color="white", lw=1.2, alpha=0.8)
            hits = sec.loop.hits if sec.loop else sec.hits
            for h in hits:
                ax.plot([h.sample / sr] * 2, [9000, 12000], color="lime", lw=0.6)
            ax.set_title(f"{name}: {sec.kind} at {sec.start / fm.sr:.1f} s", fontsize=8)
            ax.tick_params(labelsize=6)
    fig.tight_layout()
    fig.savefig(args.png, dpi=90)
    print(f"wrote {args.png}")


if __name__ == "__main__":
    main()
