//! The synthetic take of `research/sketches/lens_fixture.py`, rebuilt sample
//! for sample so no audio is committed. Every expression follows the sketch's
//! order of operations; noise is a counter hash (SplitMix64), so only `sin`
//! and `exp` can differ between the two, by an ulp at most.

use std::f64::consts::PI;

pub const SR: u32 = 48_000;
const SRF: f64 = 48_000.0;
const SECONDS: f64 = 36.0;
const BPM: f64 = 104.0;
/// The swing the first section is played with, in 16ths.
pub const SWING: f64 = 0.2;
const BEAT_START_S: f64 = 1.0;
const ROOM: f64 = 0.001;
const FAN_HZ: f64 = 100.0;
const FAN: f64 = 0.03;
const HUM_START_S: f64 = 15.6;
const HUM: [(f64, f64); 5] = [
    (110.0, 0.8),
    (130.81, 0.8),
    (164.81, 0.8),
    (146.83, 0.8),
    (110.0, 1.2),
];
const HUM_GAP_S: f64 = 0.06;
const CONSONANT_S: f64 = 18.0;
const CLICKS: [(f64, f64); 4] = [(20.0, 0.4), (20.4, 0.3), (20.8, 0.2), (21.2, 0.1)];
const BED_START_S: f64 = 21.6;
const BED_S: f64 = 2.3;
const BED: f64 = 0.02;
const BURSTS_DB: [f64; 7] = [6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0];
const SECOND_START_S: f64 = 24.5;
const SECOND_BPM: f64 = 92.0;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Voice {
    Kick,
    Snare,
    Hat,
}

use Voice::{Hat, Kick, Snare};

type Bar = &'static [(u32, Voice, f64)];
const A1: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (4, Snare, 0.9),
    (6, Hat, 0.55),
    (8, Kick, 0.85),
    (10, Hat, 0.6),
    (11, Kick, 0.7),
    (12, Snare, 0.9),
    (14, Hat, 0.55),
];
const A2: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (4, Snare, 0.9),
    (6, Hat, 0.55),
    (7, Kick, 0.75),
    (10, Hat, 0.6),
    (12, Snare, 0.9),
    (14, Hat, 0.55),
    (15, Snare, 0.35),
];
const A3: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (4, Snare, 0.9),
    (6, Hat, 0.55),
    (8, Kick, 0.85),
    (9, Snare, 0.3),
    (10, Hat, 0.6),
    (11, Kick, 0.7),
    (12, Snare, 0.9),
    (14, Hat, 0.55),
];
const B1: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (3, Kick, 0.8),
    (4, Snare, 0.9),
    (6, Hat, 0.55),
    (8, Kick, 0.85),
    (10, Hat, 0.6),
    (12, Snare, 0.9),
    (13, Snare, 0.5),
    (14, Hat, 0.55),
];
const B2: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (4, Snare, 0.9),
    (7, Snare, 0.45),
    (10, Kick, 0.8),
    (12, Snare, 0.9),
    (14, Snare, 0.6),
    (15, Snare, 0.7),
];
const BARS: [Bar; 6] = [A1, A2, A3, A2, B1, B2];
const SECOND: Bar = &[
    (0, Kick, 1.0),
    (2, Hat, 0.6),
    (4, Snare, 0.9),
    (8, Kick, 0.85),
    (10, Hat, 0.6),
    (12, Snare, 0.9),
];

fn splitmix64(x: u64) -> u64 {
    let mut z = x.wrapping_add(0x9E37_79B9_7F4A_7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

/// Value `i` of noise stream `stream`, uniform in [-1, 1).
fn noise_at(stream: u64, i: u64) -> f64 {
    let z = splitmix64((stream << 32).wrapping_add(i));
    2.0 * ((z >> 11) as f64 * 2f64.powi(-53)) - 1.0
}

fn noise(stream: u64, n: usize) -> Vec<f64> {
    (0..n as u64).map(|i| noise_at(stream, i)).collect()
}

fn kick(vel: f64, stream: u64) -> Vec<f64> {
    let size = (0.15 * SRF) as usize;
    let w = noise(stream, 96);
    (0..size)
        .map(|n| {
            let t = n as f64 / SRF;
            let phase = 2.0 * PI * (50.0 * t + 110.0 * 0.03 * (1.0 - (-t / 0.03).exp()));
            let mut y = 0.8 * vel * phase.sin() * (-t / 0.035).exp();
            if n < 96 {
                y += 0.25 * vel * w[n] * (-(n as f64) / 12.0).exp();
            }
            y
        })
        .collect()
}

/// Sums `v[i - k]` for k in 0..6, in that order, as the sketch's shifted adds.
fn box6(v: &[f64]) -> Vec<f64> {
    (0..v.len())
        .map(|i| {
            let mut a = 0.0;
            for k in 0..6 {
                if i >= k {
                    a += v[i - k];
                }
            }
            a
        })
        .collect()
}

fn snare(vel: f64, stream: u64) -> Vec<f64> {
    let size = (0.2 * SRF) as usize;
    let b = box6(&box6(&noise(stream, size)));
    (0..size)
        .map(|n| {
            let t = n as f64 / SRF;
            let c = b[n] - if n > 0 { b[n - 1] } else { 0.0 };
            vel * (0.25 * (2.0 * PI * 330.0 * t).sin() * (-t / 0.05).exp()
                + 0.08 * c * (-t / 0.07).exp())
        })
        .collect()
}

fn hat(vel: f64, stream: u64) -> Vec<f64> {
    let size = (0.08 * SRF) as usize;
    let w = noise(stream, size);
    (0..size)
        .map(|n| {
            let t = n as f64 / SRF;
            let p1 = if n >= 1 { w[n - 1] } else { 0.0 };
            let p2 = if n >= 2 { w[n - 2] } else { 0.0 };
            let h = w[n] - 2.0 * p1 + p2;
            0.12 * vel * h * (-t / 0.018).exp()
        })
        .collect()
}

fn hum_note(hz: f64, seconds: f64) -> Vec<f64> {
    let size = (seconds * SRF) as usize;
    let edge = (0.04 * SRF) as usize;
    let rise: Vec<f64> = (0..edge)
        .map(|n| 0.5 - 0.5 * (PI * n as f64 / edge as f64).cos())
        .collect();
    (0..size)
        .map(|n| {
            let t = n as f64 / SRF;
            let env = if n < edge {
                rise[n]
            } else if n >= size - edge {
                rise[size - 1 - n]
            } else {
                1.0
            };
            let mut y = 0.0;
            for h in 1..=6 {
                let h = f64::from(h);
                y += (2.0 * PI * h * hz * t).sin() / h;
            }
            0.2 * env * y
        })
        .collect()
}

/// Every drum event: (time in seconds, voice, velocity), in stream order.
fn events() -> Vec<(f64, Voice, f64)> {
    let six = 60.0 / BPM / 4.0;
    let mut out = Vec::new();
    let mut i = 0u64;
    for (bar, spec) in BARS.iter().enumerate() {
        for &(slot, voice, base) in *spec {
            let jitter = 0.004 * noise_at(2, i);
            let vel = base * (0.92 + 0.08 * noise_at(3, i));
            let sw = if slot % 2 == 1 { SWING } else { 0.0 };
            let t = BEAT_START_S + (f64::from(bar as u32 * 16 + slot) + sw) * six + jitter;
            out.push((t, voice, vel));
            i += 1;
        }
    }
    out.push((CONSONANT_S, Hat, 0.5));
    out.extend(CLICKS.iter().map(|&(t, v)| (t, Hat, v)));
    let six = 60.0 / SECOND_BPM / 4.0;
    for bar in 0..4u32 {
        for &(slot, voice, base) in SECOND {
            let jitter = 0.004 * noise_at(2, i);
            let vel = base * (0.92 + 0.08 * noise_at(3, i));
            out.push((
                SECOND_START_S + f64::from(bar * 16 + slot) * six + jitter,
                voice,
                vel,
            ));
            i += 1;
        }
    }
    out
}

fn burst(db: f64, stream: u64) -> Vec<f64> {
    let size = (0.03 * SRF) as usize;
    let w = noise(stream, size);
    (0..size)
        .map(|n| {
            let t = n as f64 / SRF;
            BED * 10f64.powf(db / 20.0) * w[n] * (-t / 0.01).exp()
        })
        .collect()
}

fn add(x: &mut [f64], at: usize, y: &[f64]) {
    for (d, s) in x[at..].iter_mut().zip(y) {
        *d += s;
    }
}

fn name(v: Voice) -> &'static str {
    match v {
        Kick => "kick",
        Snare => "snare",
        Hat => "hat",
    }
}

/// The take as the sketch stores it (32-bit float), and where each drum
/// event, the noise bed and each burst on it start, with the role each
/// should get ("noise" for the bed and bursts, which have none).
pub fn take() -> (Vec<f32>, Vec<(u64, &'static str)>) {
    let size = (SECONDS * SRF) as usize;
    let mut x: Vec<f64> = (0..size)
        .map(|i| ROOM * noise_at(1, i as u64) + FAN * (2.0 * PI * FAN_HZ * i as f64 / SRF).sin())
        .collect();
    let mut truth = Vec::new();
    for (i, (t, voice, vel)) in events().into_iter().enumerate() {
        let stream = 1000 + i as u64;
        let y = match voice {
            Kick => kick(vel, stream),
            Snare => snare(vel, stream),
            Hat => hat(vel, stream),
        };
        let s = (t * SRF).round_ties_even() as usize;
        add(&mut x, s, &y);
        truth.push((s as u64, name(voice)));
    }
    let mut s = (HUM_START_S * SRF).round_ties_even() as usize;
    for (hz, seconds) in HUM {
        let y = hum_note(hz, seconds);
        add(&mut x, s, &y);
        s += y.len() + (HUM_GAP_S * SRF).round_ties_even() as usize;
    }
    let s = (BED_START_S * SRF).round_ties_even() as usize;
    let bed: Vec<f64> = noise(4, (BED_S * SRF) as usize)
        .iter()
        .map(|w| BED * w)
        .collect();
    add(&mut x, s, &bed);
    truth.push((s as u64, "noise"));
    for (j, db) in BURSTS_DB.into_iter().enumerate() {
        let y = burst(db, 2000 + j as u64);
        let b = ((BED_START_S + 0.2 + 0.3 * j as f64) * SRF).round_ties_even() as usize;
        add(&mut x, b, &y);
        truth.push((b as u64, "noise"));
    }
    (x.iter().map(|&v| v as f32).collect(), truth)
}
