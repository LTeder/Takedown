//! The lens's decisions on the synthetic take hold when the evidence moves
//! a hundred times as far as it differs between platforms.
//!
//! The analyser's f32 spectra are not bit-identical across platforms: Windows
//! CI read one onset's brightness 1.0e-6 relative off macOS. Every discrete
//! decision the parity tests compare exactly (event kinds, tonal runs, roles,
//! the backbeat split, beats, the windows chosen, the pattern and the loop's
//! slots, and the swing read from them) must therefore sit clear of its
//! threshold. This test nudges every evidence value the lens reads by up to
//! 1e-4 relative, and the take's samples by up to 1e-5 relative, with a
//! counter hash, and asserts that each of those decisions comes out the same.
//! Onset times are not nudged: they are whole samples, equal on every
//! platform so far.

mod common;

use takedown_evidence::{Analysis, analyze};
use takedown_lens::{LoopSettings, find_loop, take_hits};

/// Relative nudge of each evidence value.
const EVIDENCE: f64 = 1e-4;
/// Relative nudge of each sample.
const SAMPLES: f64 = 1e-5;
const TRIALS: u64 = 6;

fn splitmix(mut z: u64) -> u64 {
    z = z.wrapping_add(0x9E37_79B9_7F4A_7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

/// A factor in `[1 - rel, 1 + rel]`, fixed by `(trial, stream, i)`.
fn factor(trial: u64, stream: u64, i: u64, rel: f64) -> f32 {
    let h = splitmix(splitmix(splitmix(trial) ^ stream) ^ i);
    let u = (h >> 11) as f64 / (1u64 << 53) as f64 * 2.0 - 1.0;
    (1.0 + rel * u) as f32
}

fn nudged(a: &Analysis, x: &[f32], trial: u64) -> (Analysis, Vec<f32>) {
    let mut a = a.clone();
    let mut i = 0u64;
    let mut next = |stream: u64, rel: f64| {
        i += 1;
        factor(trial, stream, i, rel)
    };
    for t in &mut a.timbre {
        t.loudness_db *= next(1, EVIDENCE);
        t.centroid_hz *= next(2, EVIDENCE);
        t.centroid_harm *= next(3, EVIDENCE);
        t.tilt_db_oct *= next(4, EVIDENCE);
    }
    for p in &mut a.pitch {
        p.voiced_p *= next(5, EVIDENCE);
        for k in 0..p.cand_p.len() {
            p.cand_p[k] *= next(6, EVIDENCE);
            p.cand_hz[k] *= next(7, EVIDENCE);
        }
    }
    for o in &mut a.onsets {
        o.strength *= next(8, EVIDENCE);
        o.rise_db *= next(9, EVIDENCE);
    }
    a.noise_floor_db *= next(10, EVIDENCE);
    let x = x.iter().map(|&v| v * next(11, SAMPLES)).collect::<Vec<_>>();
    (a, x)
}

/// Everything discrete the lens decides, in a comparable form.
#[derive(Debug, PartialEq)]
struct Decisions {
    tonal: Vec<bool>,
    events: Vec<(u64, &'static str)>,
    hits: Vec<(u64, &'static str)>,
    loops: Vec<LoopDecisions>,
}

#[derive(Debug, PartialEq)]
struct LoopDecisions {
    region: (usize, usize),
    split: String,
    pattern: Vec<(usize, u64, &'static str)>,
    fill: Vec<(usize, u64, &'static str)>,
    slots: Vec<(u32, u64, &'static str)>,
    /// Beats are tracked on whole frames, so the tempo is exact or wrong.
    bpm_bits: u64,
    /// Read from whole-sample onsets on that grid, so exact too.
    swing_bits: u64,
}

fn decisions(a: &Analysis, x: &[f32]) -> Decisions {
    let take = take_hits(a, x);
    let kind = |k| match k {
        takedown_lens::Kind::Hit => "hit",
        takedown_lens::Kind::Accent => "accent",
        takedown_lens::Kind::Dropped => "dropped",
    };
    let loops = [4, 8, 16]
        .into_iter()
        .map(|bars| {
            let l = find_loop(&take, x, LoopSettings { bars }).unwrap();
            let slotted = |p: &[takedown_lens::Slotted]| {
                p.iter()
                    .map(|s| {
                        let h = &l.region_hits[s.hit];
                        (s.slot, h.sample, h.role.name())
                    })
                    .collect::<Vec<_>>()
            };
            LoopDecisions {
                region: l.region,
                split: match l.split {
                    takedown_lens::Split::Backbeat { .. } => "backbeat".into(),
                    other => format!("{other:?}"),
                },
                pattern: slotted(&l.pattern),
                fill: slotted(&l.fill),
                slots: l
                    .hits
                    .iter()
                    .map(|h| (h.slot, h.src, h.role.name()))
                    .collect(),
                bpm_bits: l.bpm.to_bits(),
                swing_bits: l.swing.to_bits(),
            }
        })
        .collect();
    Decisions {
        tonal: take.tonal.clone(),
        events: take
            .events
            .iter()
            .map(|e| (e.sample, kind(e.kind)))
            .collect(),
        hits: take
            .hits
            .iter()
            .map(|h| (h.sample, h.role.name()))
            .collect(),
        loops,
    }
}

#[test]
fn decisions_hold_under_a_hundred_times_the_platform_difference() {
    let (x, _) = common::take();
    let a = analyze(&x, common::SR);
    let want = decisions(&a, &x);
    assert!(want.hits.len() >= 70, "{} hits", want.hits.len());
    for trial in 0..TRIALS {
        let (na, nx) = nudged(&a, &x, trial);
        let got = decisions(&na, &nx);
        assert_eq!(got.tonal, want.tonal, "tonal mask, trial {trial}");
        assert_eq!(got.events, want.events, "event kinds, trial {trial}");
        assert_eq!(got.hits, want.hits, "roles, trial {trial}");
        assert_eq!(got.loops, want.loops, "loops, trial {trial}");
    }
}
