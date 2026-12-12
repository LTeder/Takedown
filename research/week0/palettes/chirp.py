"""Chirp: every hit is a click smeared in time by dispersion.

A chain of allpass filters passes every frequency at full level but delays
each by a different amount, so a click comes out as a sweep. Nothing in this
palette is an oscillator or a noise-filter drum; each role is a different use
of the same device:

kick   the mouth transient and a click go through ~50 first-order allpasses
       tuned so lows arrive late (a down-chirp from about 1 kHz to the floor),
       then a resonator on the bass note an octave down rings off the sweep
       as it passes, and the whole is saturated.
snare  a crack (a short chirped click) plus a spring: a dispersive allpass
       chain inside a feedback loop with a delay (after Valimaki, Parker and
       Abel's spring reverberator, used here as one voice's resonator). The
       delay is tuned so the loop rings on the bass note, but the chain makes
       the upper partials inharmonic and each echo a little chirp: a "boing".
hat    a very short chirp of a click run at half rate: an up-chirp, a
       down-chirp on every second 32nd of a ratchet.
bass   a Karplus-Strong string with an allpass chain in its loop, one string
       per hum note, tuned to the note and cut at the next one.

The loop is played as performed, plus ratchets: hats that are strong or
dense become 32nd-note chirp trains with alternating direction; once or twice
in a 4-bar half, the last kick before a downbeat becomes a "rewind" (its
chirp reversed in time, an up-chirp that swallows into the downbeat). Bars 5-8
raise the dispersion bar by bar (longer chains, coefficients closer to 1, more
scatter between sections, a wilder spring, longer trains) and change the
register: brightness leans up, the snare spring is tuned an octave higher with
a harder crack, an up-chirp kick rides every kick, the bass string is driven
harder, scooped more and doubled an octave up, and each bar's events are given one
gain (the same for every voice in the bar, set from the first render) so the
second half is never quieter than the first.

Three settings of the same device (params(rng) picks one, then jitters; roll 1
is the first). "asis" plays the performance as played. "half" plays it in
half-time (snare on beat 3, kicks on one and the pickup, hats on every other
8th, ratchets only in the fill bars) with slower, longer sweeps and a darker
spring. "poly" keeps the performance and lays a second metre over it (a chirp
train every five 16ths, snare echoes a fifth up three 16ths later, kick ghosts)
with a short, tonal kick, a high bare spring and a plucky bass.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketch  # noqa: E402
from sketch import TAU, filt, norm, pad_to  # noqa: E402

SR = 48000
LEVEL = {"kick": 1.0, "snare": 0.7, "hat": 0.55, "bass": 0.85}
TAIL = 2 * SR


def vel_gain(v: float) -> float:
    return 10 ** ((v - 1) * 20 / 20)


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


# ------------------------------------------------------------------ the device


@njit
def ap_chain(x, a):
    """Cascade of first-order allpasses, y[n] = -a x[n] + x[n-1] + a y[n-1] (pole at +a), one coefficient per section.
    a > 0 delays lows more (a down-chirp from a click), a < 0 delays highs more (an up-chirp)."""
    y = x.copy()
    for k in range(len(a)):
        ak = a[k]
        xp = 0.0
        yp = 0.0
        for n in range(len(y)):
            xi = y[n]
            yo = -ak * xi + xp + ak * yp
            if abs(yo) < 1e-25:
                yo = 0.0  # no denormals in the tail
            xp = xi
            yp = yo
            y[n] = yo
    return y


@njit
def spring_loop(x, Dv, a, g, lpc):
    """A delay (Dv[i] samples at sample i, fractional, so it can bend) feeding an allpass chain `a` and a one-pole
    low-pass (coefficient lpc), scaled by g, back to the input: a spring (or, with a short delay and few sections,
    a dispersive string). A delay that moves bends the pitch of everything ringing in the loop."""
    n = len(x)
    M = len(a)
    L = int(np.max(Dv)) + 4
    buf = np.zeros(L)
    xs = np.zeros(M)
    ys = np.zeros(M)
    y = np.zeros(n)
    lpz = 0.0
    w = 0
    for i in range(n):
        r = w - Dv[i]
        if r < 0:
            r += L
        i0 = int(r)
        fr = r - i0
        i1 = i0 + 1
        if i1 >= L:
            i1 -= L
        v = buf[i0] * (1.0 - fr) + buf[i1] * fr
        for k in range(M):
            yo = -a[k] * v + xs[k] + a[k] * ys[k]
            if abs(yo) < 1e-25:
                yo = 0.0
            xs[k] = v
            ys[k] = yo
            v = yo
        lpz = (1.0 - lpc) * v + lpc * lpz
        if abs(lpz) < 1e-25:
            lpz = 0.0
        o = x[i] + g * lpz
        y[i] = o
        buf[w] = o
        w += 1
        if w == L:
            w = 0
    return y


def bend(n: int, D: float, amount: float, tau: float) -> np.ndarray:
    """Delay curve that starts `amount` (relative) longer (flat pitch, rising into the note) or shorter (sharp, falling)."""
    return D * (1.0 + amount * np.exp(-np.arange(n) / (tau * SR)))


def chain_delay(a: np.ndarray, f: float) -> float:
    """Group delay of the chain at f Hz, samples."""
    w = TAU * f / SR
    return float(np.sum((1 - a * a) / (1 + a * a - 2 * a * np.cos(w))))


def lp_delay(c: float, f: float) -> float:
    w = TAU * f / SR
    return float((c * np.cos(w) - c * c) / (1 + c * c - 2 * c * np.cos(w)))


def coeffs(n: int, a: float, wild: float, rng, lo=-0.995, hi=0.995) -> np.ndarray:
    """n allpass coefficients around a, scattered by `wild` (relative) so the delay curve gets bumpy."""
    k = a * (1.0 + wild * rng.standard_normal(n))
    return np.clip(k, lo, hi)


def fade_out(y: np.ndarray, n: int) -> np.ndarray:
    n = min(n, len(y))
    if n > 0:
        y[-n:] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
    return y


def fade_in(y: np.ndarray, n: int) -> np.ndarray:
    n = min(n, len(y))
    if n > 0:
        y[:n] *= np.sin(np.linspace(0, np.pi / 2, n)) ** 2
    return y


def mouth_of(h, n: int, hp_hz: float, lp_hz: float) -> np.ndarray:
    m = np.zeros(n)
    k = min(n, 1800, len(h.mouth))
    m[:k] = h.mouth[:k]
    if k > 8:
        m[:k] *= np.hanning(2 * k)[k:]  # fade the borrowed stretch out
    if hp_hz > 0:
        m = filt(m, "hp", hp_hz, 0.7, SR)
    if lp_hz > 0:
        m = filt(m, "lp", lp_hz, 0.7, SR)
    return m


# ------------------------------------------------------------------ voices


def kick_chirp(h, p: dict, rng, disp: float, wild: float, n: int) -> np.ndarray:
    v, b = h.vel, h.bright
    x = np.zeros(n)
    x[0] = 1.0
    x = filt(x, "lp", 300 + 2700 * b, 0.7, SR)
    x = x / (np.abs(x).max() + 1e-9) + 0.8 * mouth_of(h, n, 0, 800 + 3000 * b)
    x = filt(x, "hp", 26.0, 0.7, SR)
    N = int(round(p["kick_n"] * disp * (0.85 + 0.3 * v)))
    a = coeffs(N, min(0.9975, p["kick_a"] + 0.004 * (disp - 1) * 3), wild, rng, lo=0.9, hi=0.9975)
    return ap_chain(x, a * p["kick_sign"])


def flatten(y: np.ndarray, power: float, win: float = 0.012) -> np.ndarray:
    """Divide by the local level to a power: lifts the long quiet tail of a chirp so the sweep is heard, not only the click."""
    k = int(win * SR)
    env = np.sqrt(np.convolve(y * y, np.ones(k) / k, "same"))
    y = y / (env + 0.03 * env.max() + 1e-12) ** power
    return y / (np.abs(y).max() + 1e-9)


def kick(h, p: dict, rng, disp: float, wild: float, midi: int, n: int = int(0.5 * SR)) -> np.ndarray:
    v, b = h.vel, h.bright
    y = flatten(kick_chirp(h, p, rng, disp, wild, n), p["kick_flat"])
    f0 = hz(midi - 12)
    while f0 < p["kick_floor"]:
        f0 *= 2
    u = float(np.clip((b - 0.5) * 2.0, 0.0, 1.0))  # the performed brightness opens the upper partials of the ring
    ring = (1.0 + 1.2 * (1 - u)) * filt(y, "bp", f0, p["kick_q"], SR) + (0.25 + 1.5 * u) * filt(y, "bp", 2 * f0, p["kick_q"], SR) + (0.1 + 1.6 * u) * filt(y, "bp", 3 * f0, p["kick_q"], SR) + 1.2 * u * filt(y, "bp", 5 * f0, p["kick_q"], SR)
    ring = ring / (np.abs(ring).max() + 1e-9)
    z = y + p["kick_ring"] * (1.5 - b) * ring
    z = np.tanh((p["kick_drive"] + 3.0 * v) * z / (np.abs(z).max() + 1e-9))
    z = filt(z, "hp", p["kick_hp"], 0.7, SR)
    t = np.arange(n) / SR
    z *= np.exp(-t / p["kick_decay"])
    return norm(fade_out(z, int(0.01 * SR)))


def rewind(h, p: dict, rng, disp: float, wild: float, length: int) -> np.ndarray:
    """The kick's chirp backwards: an up-chirp that swells into the next downbeat."""
    n = max(length, int(0.2 * SR))
    y = kick_chirp(h, p, rng, disp * 1.15, wild, n + int(0.1 * SR))[:n]
    y = np.tanh(3.0 * flatten(y, 0.85))
    y = y[::-1].copy()
    y = y[-length:]
    y *= np.linspace(0.15, 1.0, len(y)) ** 1.5
    y = filt(y, "hp", 35.0, 0.7, SR)
    return norm(fade_in(fade_out(y, int(0.0015 * SR)), 64))


def snare(h, p: dict, rng, disp: float, wild: float, midi: int) -> np.ndarray:
    v, b = h.vel, h.bright
    n = int(0.55 * SR)
    # excitation: the mouth, a click, and a few ms of band-limited grit
    click = np.zeros(n)
    click[0] = 1.0
    click = filt(click, "hp", 400, 0.7, SR)
    click = filt(click, "lp", 4000 + 5000 * b, 0.7, SR)
    ng = int(0.012 * SR)
    grit = pad_to(filt(rng.standard_normal(ng), "bp", 1500 + 2500 * b, 0.8, SR) * np.exp(-np.arange(ng) / (0.003 * SR)), n)
    mo = mouth_of(h, n, 300, 7000)
    exc = 0.8 * click + 0.5 * grit + 0.9 * mo
    # crack: the excitation chirped, short
    crack = ap_chain(exc, coeffs(int(round(p["snare_crack_n"] * disp)), p["snare_crack_a"], wild, rng, lo=0.2, hi=0.97))
    crack = np.tanh(2.0 * crack / (np.abs(crack).max() + 1e-9))
    # spring on the bass note
    f_sn = hz(midi + p["snare_interval"])
    while f_sn > p.get("snare_fold", 330):
        f_sn /= 2
    M = int(round(p["spring_m"] * (0.8 + 0.4 * disp)))
    lpc = float(np.clip(0.3 - 0.22 * b, 0.06, 0.3))
    while True:
        a = coeffs(M, min(0.9, p["spring_a"] * (0.85 + 0.15 * disp)), wild * 0.5, np.random.default_rng(int(rng.integers(1 << 30))), lo=0.1, hi=0.92)
        D = SR / f_sn - chain_delay(a, f_sn) - lp_delay(lpc, f_sn)
        if D >= 0.4 * SR / f_sn or M <= 4:
            break
        M -= 2
    D = max(D, 8.0)
    g = 10 ** (-3.0 * (SR / f_sn) / (min(1.6, p["spring_t60"] * (0.9 + 0.3 * disp)) * SR))
    sp = spring_loop(exc, bend(n, D, -p["snare_dive"] * disp, 0.06), a, float(g), lpc) - exc  # what the loop adds: the echoes, each a little chirp
    sp = filt(sp, "hp", 120.0, 0.7, SR)
    k0 = int(0.004 * SR)
    sp[:k0] *= np.linspace(0.0, 1.0, k0)
    sp = sp / (np.abs(sp[k0 : int(0.05 * SR)]).max() + 1e-9)
    y = p["snare_crack"] * crack / (np.abs(crack).max() + 1e-9) + 1.2 * np.clip(sp, -2.5, 2.5) / 2.5
    y = np.tanh((1.2 + 2.0 * v) * y / (np.abs(y).max() + 1e-9))
    y = y * np.exp(-np.arange(n) / (0.3 * SR))
    return norm(fade_out(y, int(0.012 * SR)))


def dispersive_delay(x: np.ndarray, tau, nfft: int) -> np.ndarray:
    """An allpass with any group delay curve: each frequency f is delayed by tau(f) seconds. The same device as a
    chain of allpass sections, designed directly (phase = minus 2 pi times the integral of the delay)."""
    f = np.fft.rfftfreq(nfft, 1 / SR)
    t = tau(f)
    phi = -TAU * np.concatenate([[0.0], np.cumsum(0.5 * (t[1:] + t[:-1]) * np.diff(f))])
    return np.fft.irfft(np.fft.rfft(x, nfft) * np.exp(1j * phi), nfft)


def hat(h, p: dict, rng, disp: float, wild: float, up: bool) -> np.ndarray:
    """A click swept across 2-12 kHz in a few ms by a dispersive delay: lows first (up) or highs first (down)."""
    b = h.bright
    nfft = 4096
    x = np.zeros(nfft)
    x[8] = 1.0
    x = filt(x, "hp", 1200.0, 0.7, SR)
    x = x / (np.abs(x).max() + 1e-9) + 0.7 * mouth_of(h, nfft, 2500, 0)
    T = p["hat_T"] * disp * (1.3 - 0.6 * b)
    f_lo, f_hi = p["hat_lo"] * (0.6 + 0.9 * b), p["hat_hi"] * (0.7 + 0.5 * b)
    ph = rng.uniform(0, TAU, 3)
    amps = wild * T * 0.35

    def tau(f):
        u = np.clip((np.log(np.maximum(f, 1.0)) - np.log(f_lo)) / (np.log(f_hi) - np.log(f_lo)), 0.0, 1.0)
        u = u if up else 1.0 - u
        r = sum(np.sin(TAU * (k + 1.5) * u + ph[k]) / (k + 1) for k in range(3))
        return np.maximum(T * u + amps * r * np.sin(np.pi * u), 0.0)

    y = dispersive_delay(x, tau, nfft)
    L = int(np.clip(T + 0.004, 0.006, 0.04) * SR)
    y = y[: L + 64]
    y = np.tanh(2.0 * y / (np.abs(y).max() + 1e-9))
    y = filt(y, "hp", 1500.0, 0.7, SR)[:L]
    return norm(fade_out(fade_in(y, 24), int(0.0025 * SR)))


def bass_note(midi: int, dur: float, vel: float, brt: float, p: dict, rng, disp: float, wild: float, up: bool = False) -> np.ndarray:
    """Karplus-Strong with an allpass chain in the loop, tuned to the note."""
    f0 = hz(midi - 12 if (midi >= 42 and not up) else midi)  # an octave under the hummed note, so the string's body sits under 100 Hz
    t60 = float(np.clip(dur * 0.9 + 0.05, 0.12, 1.0))
    n = int((dur + 0.12) * SR)
    x = np.zeros(n)
    x[0] = 1.0
    x = filt(x, "lp", 200 + 700 * brt, 0.7, SR)
    x = x / (np.abs(x).max() + 1e-9)
    x = ap_chain(x, coeffs(int(round(p["bass_click_n"] * disp)), 0.93, wild, rng, lo=0.5, hi=0.97))  # a chirped pluck
    x = x / (np.abs(x).max() + 1e-9)
    M = int(round(p["bass_m"] * (0.8 + 0.4 * disp)))
    a = coeffs(M, min(0.8, p["bass_a"] * (0.8 + 0.2 * disp)), wild * 0.5, rng, lo=0.05, hi=0.85)
    lpc = float(np.clip(0.62 - 0.35 * brt, 0.25, 0.62))
    D = max(8.0, SR / f0 - chain_delay(a, f0) - lp_delay(lpc, f0))
    g = float(10 ** (-3.0 * (SR / f0) / (t60 * SR)))
    y = spring_loop(x, bend(n, D, p["bass_scoop"] * (1 + 0.5 * vel) * disp, 0.045), a, min(g, 0.9985), lpc)
    y = np.tanh(p["bass_drive"] * y / (np.abs(y).max() + 1e-9))
    y = filt(y, "hp", 38.0, 0.7, SR)
    return norm(fade_out(y, int(0.006 * SR)))


# ------------------------------------------------------------------ the loop

BASE = dict(variant="asis", kick_n=70, kick_a=0.978, kick_q=7.0, kick_ring=0.9, kick_flat=0.55, kick_drive=2.0, kick_decay=0.17,
            snare_crack_n=22, snare_crack_a=0.8, snare_crack=0.9, snare_interval=12, spring_m=26, spring_a=0.62,
            spring_t60=1.1, snare_dive=0.12, bass_scoop=0.05, hat_T=0.007, hat_lo=2600.0, hat_hi=10500.0, bass_click_n=20, bass_m=8, bass_a=0.45, bass_drive=1.2,
            hat_vel=0.6, zip_every=1, rewind_bars=(3, 5, 7), disp_ramp=0.35, wild_ramp=0.02, ratchet_up=0.0, bass_gain=1.0,
            ratchet_bars=None, kick_sign=1.0, kick_hp=30.0, snare_fold=330, bass_oct=False, kick_floor=42.0, bright_add=0.0, hat_gain=1.0, half_time=False, poly=False, bright_lift=0.8, zip_kick=3.0, snare_fold2=660, bass_up=0.4, drive_ramp=0.35, hat_lift=0.3, scoop_ramp=2.0, level_floor=1.0)

# two other settings of the same device; each changes what the loop is built on as well as the sound
HALF = dict(variant="half", half_time=True, bright_add=0.0, ratchet_bars=(3, 7), kick_n=46, kick_a=0.9895, kick_q=5.0, kick_ring=1.1, kick_flat=0.4, kick_drive=2.6,
            kick_decay=0.2, snare_crack_n=12, snare_crack_a=0.9, snare_crack=1.2, bass_gain=0.3, snare_interval=19, spring_m=34, spring_a=0.7, spring_t60=0.8,
            snare_dive=0.2, bass_m=13, bass_a=0.68, bass_scoop=0.02, bass_drive=1.6, hat_T=0.02, hat_lo=1800.0, hat_hi=7000.0, rewind_bars=(3, 7),
            zip_every=2)
POLY = dict(variant="poly", poly=True, bass_oct=False, hat_lift=0.1, bass_gain=0.9, kick_hp=32.0, bright_add=0.3, hat_gain=9.5, snare_fold=660, kick_n=22, kick_a=0.93, kick_q=8.0, kick_ring=2.6, kick_flat=0.3, kick_drive=3.0, kick_decay=0.18,
            snare_crack_n=34, snare_crack_a=0.7, snare_crack=2.2, snare_interval=24, spring_m=8, spring_a=0.3, spring_t60=1.3,
            snare_dive=0.06, bass_m=4, bass_a=0.3, bass_scoop=0.09, bass_drive=2.4, hat_T=0.0035, hat_lo=3400.0, hat_hi=12000.0, hat_vel=0.45,
            rewind_bars=(2, 5, 6), ratchet_up=1.0)


def params(rng) -> dict:
    d = dict(BASE)
    if rng is None:
        return d
    pick = rng.choice(["asis", "half", "poly"], p=[0.2, 0.4, 0.4])
    d.update({"asis": {}, "half": HALF, "poly": POLY}[str(pick)])
    for k in ("kick_a", "kick_q", "kick_ring", "kick_drive", "kick_decay", "snare_crack_a", "spring_a", "spring_t60", "snare_dive", "bass_scoop",
              "bass_a", "bass_drive", "hat_T", "hat_lo", "hat_hi", "disp_ramp", "wild_ramp", "kick_flat"):
        d[k] = d[k] * rng.uniform(0.88, 1.12)
    d["kick_a"] = min(d["kick_a"], 0.9965)
    d["spring_a"] = min(d["spring_a"], 0.85)
    d["kick_n"] = int(d["kick_n"] * rng.uniform(0.85, 1.15))
    d["snare_crack_n"] = int(d["snare_crack_n"] * rng.uniform(0.85, 1.15))
    d["spring_m"] = int(d["spring_m"] * rng.uniform(0.85, 1.15))
    d["bass_m"] = max(3, int(d["bass_m"] * rng.uniform(0.85, 1.15)))
    d["zip_every"] = int(rng.choice([1, 2])) if d["variant"] != "half" else 2
    if d["variant"] == "asis":
        d["ratchet_up"] = 1.0
        d["rewind_bars"] = [(1, 3, 5, 7), (3, 6, 7), (2, 3, 7), (3, 5, 6, 7)][int(rng.integers(0, 4))]
    return d


class _H:
    """A hit as the voices see it, possibly moved in time or brightened."""

    def __init__(self, h, slot, bright=None, vel=None):
        self.slot = slot
        self.sample = h.sample
        self.role = h.role
        self.src = h.src
        self.mouth = h.mouth
        self.vel = h.vel if vel is None else vel
        self.bright = h.bright if bright is None else bright


def render_loop(loop, p: dict, roll: int) -> np.ndarray:
    assert loop.sr == SR
    n = loop.n
    six, sw = loop.sixteenth, loop.swing

    def slot_s(i: float) -> int:
        i0 = int(np.floor(i + 1e-9))
        a = (i0 + sw * (i0 % 2)) * six * SR
        b = (i0 + 1 + sw * ((i0 + 1) % 2)) * six * SR
        return int(round(a + (b - a) * (i - i0)))

    def bar_of(slot: float) -> int:
        return int(slot // 16) % 8

    def disp_of(bar: int) -> float:
        return 1.0 if bar < 4 else 1.0 + p["disp_ramp"] * (bar - 3)

    def wild_of(bar: int) -> float:
        return 0.0 if bar < 4 else p["wild_ramp"] * (bar - 3)

    bass = sorted(loop.bass, key=lambda b: b.start)

    def note_at(s: int) -> int:
        cur = bass[0].midi if bass else 45
        for b in bass:
            if b.start <= s:
                cur = b.midi
        return cur

    pS = dict(p, snare_fold=max(p["snare_fold2"], p["snare_fold"]), snare_crack=p["snare_crack"] * 1.8)  # the second half tunes the spring an octave higher
    ev: list = []  # (start sample, audio, gain, bar): mixed twice, the second time with the level of bars 5-8 matched to bars 1-4

    def put(y: np.ndarray, s: int, g: float, bar: int) -> None:
        ev.append((s, y, g, bar))

    # ---- what the loop is built on: the performance as played, in half-time, or with a second metre on top
    src = sorted(loop.hits, key=lambda h: h.sample)
    hits: list = []
    for h in src:
        m = h.slot % 16
        bar = bar_of(h.slot)
        if p["half_time"]:
            if h.role == "kick":
                if m not in (0, 7) and bar not in (3, 7):
                    continue
                hits.append(h)
            elif h.role == "snare":
                if bar in (3, 7):
                    hits.append(h)
                elif m == 12:
                    q = _H(h, h.slot - 4)
                    q.sample = h.sample + slot_s(h.slot - 4) - slot_s(h.slot)
                    hits.append(q)
            else:
                if m in (2, 10) or bar in (3, 7):
                    hits.append(h)
        else:
            hits.append(h)
    kicks = [h for h in hits if h.role == "kick"]
    hats = [h for h in hits if h.role == "hat"]
    src_hats = [h for h in src if h.role == "hat"]

    # which kicks become rewinds: the last kick of the listed bars at or after beat 3
    rew = {}
    for bar in p["rewind_bars"]:
        cand = [h for h in kicks if bar_of(h.slot) == bar and h.slot % 16 >= 8]
        if cand:
            rew[id(cand[-1])] = (bar + 1) * 16
        else:  # no late kick in that bar: add one on the 16th before beat 4
            rew[("synth", bar)] = (bar + 1) * 16

    for h in hits:
        bar = bar_of(h.slot)
        disp, wild = disp_of(bar), wild_of(bar)
        s0 = h.sample
        midi = note_at(s0)
        rng = np.random.default_rng([roll, {"kick": 0, "snare": 1, "hat": 2}[h.role], h.src & 0xFFFFF])
        hh = _H(h, h.slot, bright=float(np.clip(h.bright + p["bright_add"] + p["bright_lift"] * (0.4 * (bar - 3) if bar >= 4 else 0.0), 0.0, 1.0)))
        if h.role == "kick":
            if id(h) in rew:
                end = slot_s(rew[id(h)])
                if end > s0 + int(0.05 * SR):
                    put(rewind(hh, p, rng, disp, wild, end - s0), s0, LEVEL["kick"] * 0.9, bar)
                    continue
            yk = kick(hh, p, rng, disp, wild, midi)
            put(yk, s0, LEVEL["kick"] * vel_gain(h.vel), bar)
            if p["poly"]:  # a ghost of the same kick a 16th and a half later (three against two)
                put(yk, s0 + slot_s(h.slot + 1.5) - slot_s(h.slot), LEVEL["kick"] * 0.6 * vel_gain(h.vel), bar)
            if bar >= 4 and p["zip_kick"] > 0:  # second half: an up-chirp rides every kick, the sweeps cross
                zr = np.random.default_rng([roll, 66, h.src & 0xFFFFF])
                pu = dict(p, kick_sign=-p["kick_sign"], kick_ring=0.1, kick_decay=0.1, kick_hp=120.0)
                put(kick(hh, pu, zr, disp, wild, midi, n=int(0.3 * SR)), s0, LEVEL["kick"] * p["zip_kick"] * 0.25 * (bar - 3) * vel_gain(h.vel), bar)
        elif h.role == "snare":
            put(snare(hh, pS if bar >= 4 else p, rng, disp, wild, midi), s0, LEVEL["snare"] * vel_gain(h.vel), bar)
            if p["poly"]:  # an echo three 16ths later, a fifth up: the second metre
                se = _H(h, h.slot + 3, bright=hh.bright, vel=h.vel * 0.8)
                put(snare(se, p, np.random.default_rng([roll, 11, h.src & 0xFFFFF]), disp, wild, midi + 7), s0 + slot_s(h.slot + 3) - slot_s(h.slot), LEVEL["snare"] * 0.8 * vel_gain(h.vel), bar)
        else:
            near = any(o is not h and abs(o.slot - h.slot) <= 2 for o in hats)
            strong = h.vel >= p["hat_vel"] or h.bright > 0.97
            lvl = LEVEL["hat"] * p["hat_gain"] * vel_gain(h.vel) * (1.0 + p["hat_lift"] * max(0, bar - 3))
            rb = p["ratchet_bars"]
            if (rb is None or bar in rb) and (strong or (near and bar >= 4)):
                nrep = 2 if bar < 4 else (3 if bar < 6 else 4)
                if p["poly"]:
                    nrep += 1
                step = 0.5
                nxt = [o.slot for o in hats if o.slot > h.slot]
                if nxt:
                    nrep = int(min(nrep, max(1, (nxt[0] - h.slot) / step)))
                for j in range(nrep):
                    s = h.sample + (slot_s(h.slot + j * step) - slot_s(h.slot))
                    up = (j % 2 == 0) if (p["ratchet_up"] == 0 or (h.slot // 4) % 2 == 0) else (j % 2 == 1)
                    g = lvl * (1.0 if j == 0 else 0.55 + 0.1 * j)
                    r2 = np.random.default_rng([roll, 7, h.src & 0xFFFFF, j])
                    put(hat(hh, p, r2, disp, wild, up), s, g, bar)
            else:
                put(hat(hh, p, rng, disp, wild, True), s0, lvl, bar)

    # polymetric: a chirp train in groups of five 16ths against the bar of sixteen
    if p["poly"] and src_hats:
        rr = np.random.default_rng([roll, 5])
        for k in range(0, 128, 5):
            bar = bar_of(k)
            f = _H(src_hats[0], k, bright=float(rr.uniform(0.2, 0.9)), vel=0.45)
            f.mouth = np.zeros(0)
            f.src = 5000 + k
            for j in range(3 + (bar >= 4)):
                put(hat(f, p, np.random.default_rng([roll, 6, k, j]), disp_of(bar) * 1.4, wild_of(bar), j % 2 == 0), slot_s(k + 0.5 * j), LEVEL["hat"] * 0.5 * (1 - 0.15 * j), bar)

    # bars 5-8: a slow zip, a long down-chirp, leans into each backbeat from the 16th before it
    for h in hits:
        if h.role == "snare" and bar_of(h.slot) >= 4 and (h.slot % 16) in (4, 8, 12) and (h.slot // 16) % p["zip_every"] == 0:
            zh = type("H", (), {})()
            zh.vel, zh.bright, zh.mouth = 0.6, 0.35, np.zeros(0)
            bar = bar_of(h.slot)
            zr = np.random.default_rng([roll, 55, h.slot])
            s_z = h.sample + slot_s(h.slot - 1) - slot_s(h.slot)
            put(hat(zh, p, zr, disp_of(bar) * 2.6, wild_of(bar), False), s_z, LEVEL["hat"] * 0.8 * vel_gain(h.vel), bar)

    # synthetic rewinds where the founder has no late kick in that bar
    for key, end_slot in rew.items():
        if isinstance(key, tuple):
            bar = key[1]
            s0 = slot_s(bar * 16 + 14)
            end = slot_s(end_slot)
            fake = type("H", (), {})()
            fake.vel, fake.bright, fake.mouth = 0.75, 0.6, (kicks[0].mouth if kicks else np.zeros(0))
            rng = np.random.default_rng([roll, 99, bar])
            put(rewind(fake, p, rng, disp_of(bar), wild_of(bar), end - s0), s0, LEVEL["kick"] * 0.8, bar)

    # the bass: one string per hum note, cut at the next; later bars drive the string harder
    for i, b in enumerate(bass):
        bar = bar_of(b.start / (six * SR))
        disp, wild = disp_of(bar), wild_of(bar)
        dur = (b.end - b.start) / SR
        pb = dict(p, bass_drive=p["bass_drive"] * (1.0 + p["drive_ramp"] * max(0, bar - 3)), bass_scoop=p["bass_scoop"] * (1.0 + p["scoop_ramp"] * max(0, bar - 3)))
        y = bass_note(b.midi, dur, b.vel, min(1.0, b.brt + p["bright_lift"] * 0.3 * max(0, bar - 3)), pb, np.random.default_rng([roll, 3, i]), disp, wild, up=p["bass_oct"])
        gap = (bass[i + 1].start - b.start) if i + 1 < len(bass) else len(y)
        if gap < len(y):
            y = fade_out(y[: gap + 128].copy(), 128)
        put(y, b.start, LEVEL["bass"] * p["bass_gain"] * (0.6 + 0.4 * b.vel), bar)
        if bar >= 4 and p["bass_up"] > 0:  # second half: the same string an octave up rides on top, the sub stays
            yu = bass_note(b.midi, dur, b.vel, min(1.0, b.brt + 0.3), pb, np.random.default_rng([roll, 4, i]), disp, wild, up=True)
            if gap < len(yu):
                yu = fade_out(yu[: gap + 128].copy(), 128)
            put(yu, b.start, LEVEL["bass"] * p["bass_up"] * min(0.6, 0.2 * (bar - 3)) * (0.6 + 0.4 * b.vel), bar)

    def mix(bar_gain) -> np.ndarray:
        out = np.zeros(n + TAIL)
        for s, y, g, bar in ev:
            if s >= len(out):
                continue
            y = y[: len(out) - s]
            out[s : s + len(y)] += y * g * bar_gain[bar]
        return out

    gains = np.ones(8)
    out = mix(gains)
    bl = int(round(slot_s(16)))
    rms = np.array([np.sqrt(np.mean(out[slot_s(16 * b) : slot_s(16 * b) + bl] ** 2)) + 1e-9 for b in range(8)])
    ref = float(np.mean(rms[:4])) * p["level_floor"]
    for b in range(4, 8):  # the second half keeps at least the level of the first
        gains[b] = float(np.clip(ref / rms[b], 1.0, 2.2))
    out = mix(gains)
    out = out - out.mean()
    return out / (np.abs(out).max() + 1e-9) * 0.9


def phrase(c, p, rng, sr):
    return np.zeros(len(c.f))


def _stub(h, p, rng, sr):
    return np.zeros(int(0.05 * sr))


PALETTE = sketch.Palette(
    name="chirp",
    blurb="Every hit is a click smeared into a sweep: falling kicks, springy snares, zipping hats. Roll 2 lays a five-beat chirp train across the groove.",
    hits={"kick": _stub, "snare": _stub, "hat": _stub},
    phrase=phrase,
    params=params,
    levels={"kick": 1.0, "snare": 1.0, "hat": 1.0, "phrase": 1.0},
)
PALETTE.render_loop = render_loop
