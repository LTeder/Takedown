//! The lens against the Python sketches it was ported from, on a synthetic
//! take.
//!
//! `fixtures/lens.json` is written by `research/sketches/lens_fixture.py`: the
//! take's recipe and fingerprint, and every intermediate of the sketches' lens
//! (`render.py`, `loop.py`) run on it through `takedown analyze`. The test
//! rebuilds the take (`common`), analyses it and runs the Rust lens. Both
//! sides read the same evidence, so events, roles, beats, the windows chosen
//! and the loop's hits must agree exactly; continuous values agree within
//! tolerances that allow for floating-point differences between numpy and
//! Rust, and between platforms (`margins.rs` checks that the discrete
//! decisions sit clear of their thresholds). Two differences are deliberate.
//! The floor: the lens uses the evidence's nearest-rank floor that ignores
//! digital silence, the sketch a linear percentile over every frame. Swing:
//! the lens reads it over the whole beat region
//! (`takedown_lens::pattern::region_swing`), the sketch over the pattern's
//! few odd-16th hits, so swing is checked against the take's own (0.2) and
//! the loop's odd-16th hits may sit where the difference in swing moves them.

mod common;

use std::collections::BTreeMap;

use serde::Deserialize;
use takedown_evidence::analyze;
use takedown_lens::{
    Kind, Loop, LoopSettings, Role, Slotted, Split, TakeHits, find_loop, take_hits, tempo,
};

#[derive(Deserialize)]
struct Fixture {
    format: String,
    version: u32,
    take: Take,
    floor_db: f64,
    frames: usize,
    tonal_runs: Vec<[usize; 2]>,
    events: Vec<FxEvent>,
    hits: Vec<FxHit>,
    regions: Vec<[usize; 2]>,
    tracked: Vec<Tracked>,
    window: Window,
    split: FxSplit,
    region_roles: Vec<FxRole>,
    pattern: Vec<FxSlotted>,
    fill: Vec<FxSlotted>,
    /// Keyed by bar count: "4", "8", "16".
    loops: BTreeMap<String, FxLoop>,
}

#[derive(Deserialize)]
struct Take {
    sr: u32,
    fingerprint: Fingerprint,
    truth: Vec<FxRole>,
}

#[derive(Deserialize)]
struct Fingerprint {
    every: usize,
    values: Vec<f64>,
    sum_sq: f64,
}

#[derive(Deserialize)]
struct FxEvent {
    sample: u64,
    kind: String,
    dur: f64,
    peak_db: f64,
    bright_hz: Option<f64>,
    tilt: Option<f64>,
}

#[derive(Deserialize)]
struct FxHit {
    sample: u64,
    role: String,
    low_rise: f64,
    vel: f64,
    bright: f64,
}

#[derive(Deserialize)]
struct Tracked {
    region: [usize; 2],
    period: f64,
    beats: Vec<f64>,
}

#[derive(Deserialize)]
struct Window {
    region: [usize; 2],
    b: usize,
    fill_b: usize,
    score: f64,
    bpm: f64,
    swing: f64,
    pattern_from_s: f64,
    fill_from_s: f64,
}

#[derive(Deserialize)]
struct FxSplit {
    method: String,
    backbeat_db: Option<f64>,
    offbeat_db: Option<f64>,
}

#[derive(Deserialize)]
struct FxRole {
    sample: u64,
    role: String,
}

#[derive(Deserialize)]
struct FxSlotted {
    slot: usize,
    dev: f64,
    sample: u64,
    role: String,
}

#[derive(Deserialize)]
struct FxLoop {
    n: u64,
    hits: Vec<FxLoopHit>,
}

#[derive(Deserialize)]
struct FxLoopHit {
    sample: u64,
    src: u64,
    role: String,
    vel: f64,
    bright: f64,
    dur: f64,
    slot: u32,
}

struct Run {
    fx: Fixture,
    take: TakeHits,
    /// The loop at each bar count the fixture holds.
    loops: Vec<(String, Loop)>,
}

fn run() -> Run {
    let fx: Fixture = serde_json::from_str(include_str!("fixtures/lens.json")).unwrap();
    assert_eq!(fx.format, "takedown-lens-fixture");
    assert_eq!(fx.version, 1);
    let (x, _) = common::take();
    assert_eq!(fx.take.sr, common::SR);
    let a = analyze(&x, common::SR);
    let take = take_hits(&a, &x);
    let loops = fx
        .loops
        .keys()
        .map(|bars| {
            let settings = LoopSettings {
                bars: bars.parse().unwrap(),
            };
            (bars.clone(), find_loop(&take, &x, settings).unwrap())
        })
        .collect();
    Run { fx, take, loops }
}

fn close(what: &str, got: f64, want: f64, tol: f64) {
    assert!(
        (got - want).abs() <= tol,
        "{what}: got {got}, want {want} (tolerance {tol})"
    );
}

fn kind(k: Kind) -> &'static str {
    match k {
        Kind::Hit => "hit",
        Kind::Accent => "accent",
        Kind::Dropped => "dropped",
    }
}

#[test]
fn the_take_is_rebuilt_as_the_sketch_wrote_it() {
    let fx: Fixture = serde_json::from_str(include_str!("fixtures/lens.json")).unwrap();
    let (x, truth) = common::take();
    let fp = &fx.take.fingerprint;
    let sampled: Vec<f64> = x.iter().step_by(fp.every).map(|&v| f64::from(v)).collect();
    assert_eq!(sampled.len(), fp.values.len());
    // sin, exp and pow may differ by an ulp between numpy and Rust, or between
    // platforms, which can move an f32 by a step (1.2e-7 just above 1.0).
    for (i, (&got, &want)) in sampled.iter().zip(&fp.values).enumerate() {
        close(&format!("sample {}", i * fp.every), got, want, 1e-6);
    }
    let sum_sq: f64 = x.iter().map(|&v| f64::from(v).powi(2)).sum();
    close("sum of squares", sum_sq, fp.sum_sq, 1e-9 * fp.sum_sq);
    assert_eq!(truth.len(), fx.take.truth.len());
    for (&(s, role), t) in truth.iter().zip(&fx.take.truth) {
        assert_eq!((s, role), (t.sample, t.role.as_str()));
    }
}

#[test]
fn hits_and_roles_match_the_sketch() {
    let Run { fx, take, .. } = run();
    assert_eq!(take.frames.len(), fx.frames);
    close("floor", take.frames.floor_db, fx.floor_db, 0.05);
    let runs: Vec<[usize; 2]> = take
        .tonal
        .iter()
        .enumerate()
        .filter(|&(k, &t)| t && (k == 0 || !take.tonal[k - 1]))
        .map(|(k, _)| [k, k + take.tonal[k..].iter().take_while(|&&t| t).count()])
        .collect();
    assert_eq!(runs, fx.tonal_runs, "tonal runs");

    assert_eq!(take.events.len(), fx.events.len(), "events");
    for (e, w) in take.events.iter().zip(&fx.events) {
        assert_eq!(e.sample, w.sample);
        assert_eq!(kind(e.kind), w.kind, "kind of the onset at {}", e.sample);
        close("dur", e.dur, w.dur, 1e-9);
        close("peak", e.peak_db, w.peak_db, 1e-4);
        // The sketch reads each f32 as the shortest decimal that names it,
        // and the analyser's f32 spectra differ slightly between platforms
        // (Windows CI read 526.36951 Hz where macOS reads 526.37004, 1.0e-6
        // relative), so allow 1e-5 relative: still far below any brightness
        // a role decision could turn on.
        match w.bright_hz {
            Some(b) => close("bright", e.bright_hz, b, 1e-5 * b.abs()),
            None => assert!(e.bright_hz.is_nan(), "bright at {}", e.sample),
        }
        match w.tilt {
            Some(t) => close("tilt", e.tilt, t, 1e-4),
            None => assert!(e.tilt.is_nan(), "tilt at {}", e.sample),
        }
    }

    assert_eq!(take.hits.len(), fx.hits.len(), "hits");
    for (h, w) in take.hits.iter().zip(&fx.hits) {
        assert_eq!(h.sample, w.sample);
        assert_eq!(h.role.name(), w.role, "role of the hit at {}", h.sample);
        close("low rise", h.low_rise, w.low_rise, 1e-3);
        close("velocity", h.vel, w.vel, 1e-5);
        close("brightness", h.bright, w.bright, 1e-9);
    }
}

#[test]
fn beats_match_the_sketch() {
    let Run { fx, take, .. } = run();
    let n = take.frames.len();
    let regions = tempo::beat_regions(n, &take.hits, &take.tonal);
    let want: Vec<(usize, usize)> = fx.regions.iter().map(|r| (r[0], r[1])).collect();
    assert_eq!(regions, want);
    // The sketch tracks each region's steady parts; the synthetic take's
    // regions hold one tempo each, so the parts are the regions.
    let parts: Vec<(usize, usize)> = regions
        .iter()
        .flat_map(|&r| tempo::steady_parts(r, &take.hits, n))
        .collect();
    let tracked: Vec<(usize, usize)> = fx
        .tracked
        .iter()
        .map(|t| (t.region[0], t.region[1]))
        .collect();
    assert_eq!(parts, tracked);
    for t in &fx.tracked {
        let (s, e) = (t.region[0], t.region[1]);
        let rh: Vec<_> = take
            .hits
            .iter()
            .filter(|h| {
                let f = h.t * 200.0;
                s as f64 <= f && f < e as f64
            })
            .copied()
            .collect();
        let env = tempo::pulse(&rh, n);
        let period = tempo::beat_period(&env[s..e]);
        close("period", period, t.period, 1e-9);
        let beats: Vec<f64> = tempo::track_beats(&env[s..e], period)
            .iter()
            .map(|b| b + s as f64)
            .collect();
        assert_eq!(beats, t.beats);
    }
}

fn slotted(what: &str, got: &[Slotted], hits: &[takedown_lens::Hit], want: &[FxSlotted]) {
    assert_eq!(got.len(), want.len(), "{what} entries");
    for (p, w) in got.iter().zip(want) {
        let h = &hits[p.hit];
        assert_eq!(
            (p.slot, h.sample, h.role.name()),
            (w.slot, w.sample, w.role.as_str()),
            "{what}"
        );
        close(&format!("{what} deviation"), p.dev, w.dev, 1e-9);
    }
}

#[test]
fn the_loop_matches_the_sketch() {
    let Run { fx, loops, .. } = run();
    assert_eq!(loops.len(), 3, "loops of 4, 8 and 16 bars");
    for (bars, l) in &loops {
        same_loop(&fx, bars, l);
    }
}

fn same_loop(fx: &Fixture, bars: &str, l: &Loop) {
    let w = &fx.window;
    assert_eq!(l.region, (w.region[0], w.region[1]));
    // Velocities agree within 1e-5 and the score sums a few dozen of them.
    close("score", l.score, w.score, 1e-5 * w.score);
    close("bpm", l.bpm, w.bpm, 1e-9);
    // The synthetic take is played with swing 0.2; the sketch read 0.197
    // from the pattern's odd-16th hits. The lens reads it from the region's
    // hits on the region's grid, which are the sketch's (checked below and
    // in `beats_match_the_sketch`).
    close("swing", l.swing, common::SWING, 0.02);
    let tracked = fx
        .tracked
        .iter()
        .find(|t| (t.region[0], t.region[1]) == l.region)
        .expect("the loop's region was tracked");
    let grid = tempo::sixteenths(&tracked.beats);
    assert_eq!(
        l.swing.to_bits(),
        takedown_lens::pattern::region_swing(&l.region_hits, &grid).to_bits(),
        "swing from the region's hits and grid"
    );
    close("pattern start", l.pattern_from_s, w.pattern_from_s, 1e-9);
    close("fill start", l.fill_from_s, w.fill_from_s, 1e-9);
    let _ = (w.b, w.fill_b); // the starts above pin the windows

    match (fx.split.method.as_str(), l.split) {
        (
            "backbeat",
            Split::Backbeat {
                backbeat_db,
                offbeat_db,
                ..
            },
        ) => {
            // High-band ratios in dB from the take's samples, which may differ
            // by an ulp between platforms; the split needs them 3 dB apart.
            close("backbeat", backbeat_db, fx.split.backbeat_db.unwrap(), 1e-4);
            close("off-beats", offbeat_db, fx.split.offbeat_db.unwrap(), 1e-4);
        }
        ("clusters", Split::Clusters) | ("too_few", Split::TooFew) => {}
        (want, got) => panic!("split: got {got:?}, want {want}"),
    }
    assert_eq!(l.region_hits.len(), fx.region_roles.len());
    for (h, r) in l.region_hits.iter().zip(&fx.region_roles) {
        assert_eq!((h.sample, h.role.name()), (r.sample, r.role.as_str()));
    }
    slotted("pattern", &l.pattern, &l.region_hits, &fx.pattern);
    slotted("fill", &l.fill, &l.region_hits, &fx.fill);

    let want = &fx.loops[bars];
    assert_eq!(l.n, want.n, "{bars} bars");
    assert_eq!(l.hits.len(), want.hits.len(), "hits in {bars} bars");
    // A hit on an odd 16th keeps the swing and half of what is left of its
    // deviation, so it moves by half the difference in swing.
    let moved = 0.5 * (l.swing - w.swing) * l.sixteenth() * f64::from(l.sample_rate);
    for (h, w) in l.hits.iter().zip(&want.hits) {
        assert_eq!(
            (h.src, h.role.name(), h.slot),
            (w.src, w.role.as_str(), w.slot)
        );
        if h.slot % 2 == 0 {
            assert_eq!(h.sample, w.sample, "the hit on 16th {}", h.slot);
        } else {
            close(
                &format!("the hit on 16th {}", h.slot),
                h.sample as f64,
                w.sample as f64 + moved,
                1.0,
            );
        }
        close("velocity", h.vel, w.vel, 1e-5);
        close("brightness", h.bright, w.bright, 1e-9);
        close("length", h.dur, w.dur, 1e-9);
    }
}

#[test]
fn roles_find_the_synthesised_voices() {
    let Run { fx, take, .. } = run();
    // The truth is when each voice started; an onset may be refined a few ms
    // either side of it.
    // The noise bed and its bursts have no true role and are left out.
    let truth = &fx.take.truth;
    let (mut drums, mut right) = (0, 0);
    for h in &take.hits {
        let t = truth
            .iter()
            .min_by_key(|t| t.sample.abs_diff(h.sample))
            .unwrap();
        assert!(
            t.sample.abs_diff(h.sample) < 960,
            "a hit 20 ms from any voice"
        );
        if t.role != "noise" {
            drums += 1;
            right += usize::from(h.role.name() == t.role);
        }
    }
    assert_eq!(right, drums, "every synthesised voice gets its role");
    assert!(drums >= 70, "{drums} drum hits");
    assert!(take.hits.iter().any(|h| h.role == Role::Kick));
}
