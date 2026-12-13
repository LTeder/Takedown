//! Hum notes, the key and the bassline against the Python sketch, on the
//! synthetic take of `parity.rs`.
//!
//! `fixtures/lens.json` holds, for the loops of 4, 8 and 16 bars, what
//! `loop.hum_notes` and `loop.extract` made of the take's hum (written by
//! `research/sketches/lens_fixture.py`). Both sides read the same evidence, so
//! the notes' frames, the key and every bass note's samples and pitch must
//! agree exactly; the values that come through the analyser's f32 spectra and
//! pitch (a note's pitch and brightness) agree within tolerances that allow
//! for numpy against Rust and one platform against another. Windows CI once
//! read a brightness 1.0e-6 relative off macOS, which moves a hum note's
//! brightness by about 5e-7 and its pitch by about 2e-6 semitones; the
//! tolerances below are 1e-5 and 1e-4, still far from anything a pitch class
//! or a bass pluck turns on.
//!
//! The integers are compared exactly because the fixture keeps them far from
//! their rounding boundaries (see `margins_protect_the_exact_comparisons`).

mod common;

use std::collections::BTreeMap;

use serde::Deserialize;
use takedown_evidence::analyze;
use takedown_lens::{
    Bass, Loop, LoopSettings, Role, TakeHits, bassline, find_loop, hum_notes, snap, take_hits,
};

#[derive(Deserialize)]
struct Fixture {
    loops: BTreeMap<String, FxLoop>,
}

#[derive(Deserialize)]
struct FxLoop {
    hum_notes: Vec<FxNote>,
    /// "A minor", or "none".
    key: String,
    bass: Vec<FxBass>,
}

#[derive(Deserialize)]
struct FxNote {
    start_s: f64,
    end_s: f64,
    midi: f64,
    brt: f64,
}

#[derive(Deserialize)]
struct FxBass {
    start: u64,
    end: u64,
    midi: i32,
    vel: f64,
    brt: f64,
}

/// Hum pitch: f32 pitch to the 4th decimal through a median filter and log2.
const MIDI_TOL: f64 = 1e-4;
/// Hum brightness, `(log2(centroid) - 1) / 3`, from an f32 centroid.
const BRT_TOL: f64 = 1e-5;
const VEL_TOL: f64 = 1e-5;

struct Run {
    fx: Fixture,
    take: TakeHits,
    /// The loop and its bass at each bar count the fixture holds.
    loops: Vec<(String, Loop, Bass)>,
}

fn run() -> Run {
    let fx: Fixture = serde_json::from_str(include_str!("fixtures/lens.json")).unwrap();
    let (x, _) = common::take();
    let a = analyze(&x, common::SR);
    let take = take_hits(&a, &x);
    let loops = fx
        .loops
        .keys()
        .map(|bars| {
            let settings = LoopSettings {
                bars: bars.parse().unwrap(),
            };
            let l = find_loop(&take, &x, settings).unwrap();
            let b = bassline(&take, &l);
            (bars.clone(), l, b)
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

#[test]
fn the_hum_is_read_as_the_sketch_reads_it() {
    let Run { fx, take, loops } = run();
    let notes = hum_notes(&take.frames, &take.tonal);
    for (bars, _, b) in &loops {
        assert_eq!(b.notes, notes, "the hum does not depend on the loop");
        let want = &fx.loops[bars].hum_notes;
        assert_eq!(b.notes.len(), want.len(), "hum notes at {bars} bars");
        // The recipe is a hum of five notes: a real phrase, not a degenerate one.
        assert!(want.len() >= 3, "{} hum notes", want.len());
        for (g, w) in b.notes.iter().zip(want) {
            assert_eq!(g.start_s, w.start_s, "start");
            assert_eq!(g.end_s, w.end_s, "end");
            close("pitch", g.midi, w.midi, MIDI_TOL);
            close("brightness", g.brt, w.brt, BRT_TOL);
        }
    }
}

#[test]
fn the_key_is_the_sketchs() {
    let Run { fx, loops, .. } = run();
    for (bars, _, b) in &loops {
        let key = b.key.expect("a hum of several notes has a key");
        assert_eq!(key.to_string(), fx.loops[bars].key, "key at {bars} bars");
        assert_ne!(fx.loops[bars].key, "none");
    }
}

#[test]
fn the_bass_is_the_sketchs() {
    let Run { fx, loops, .. } = run();
    for (bars, l, b) in &loops {
        let want = &fx.loops[bars].bass;
        assert_eq!(b.plucks.len(), want.len(), "bass notes at {bars} bars");
        assert!(want.len() >= 8, "a real bassline: {} notes", want.len());
        for (g, w) in b.plucks.iter().zip(want) {
            assert_eq!((g.start, g.end, g.midi), (w.start, w.end, w.midi), "{g:?}");
            close("velocity", g.vel, w.vel, VEL_TOL);
            close("brightness", g.brt, w.brt, BRT_TOL);
        }
        // Every kick of the loop has a pluck on its 16th, at its velocity.
        let six = l.sixteenth();
        let sr = f64::from(l.sample_rate);
        for h in l.hits.iter().filter(|h| h.role == Role::Kick) {
            let start = (f64::from(h.slot) * six * sr).round_ties_even() as u64;
            assert!(b.plucks.iter().any(|p| p.start == start), "kick {}", h.slot);
        }
    }
}

/// The sketch's integers are matched exactly, which is only safe where
/// nothing sits near a rounding boundary: this measures how far each one is
/// (see the note at the top of the file for the float tolerances).
#[test]
fn margins_protect_the_exact_comparisons() {
    let Run { fx, loops, .. } = run();
    for (bars, _, b) in &loops {
        let key = b.key.unwrap();
        let notes = &fx.loops[bars].hum_notes;
        // snap: the pitch is far from the midpoint between two scale degrees,
        // so a 1e-4 semitone difference cannot change the snapped note.
        for n in notes {
            let (lo, hi) = (snap(n.midi - 0.25, key), snap(n.midi + 0.25, key));
            assert_eq!(
                lo, hi,
                "pitch {} is within 0.25 semitone of a snap boundary",
                n.midi
            );
        }
        // the change slots' rounding (the octave shift and the plucks'
        // sample positions are not checked here)
        let lens: Vec<f64> = notes.iter().map(|n| n.end_s - n.start_s).collect();
        let total: f64 = lens.iter().sum();
        let mut run = 0.0;
        for l in &lens[..lens.len() - 1] {
            run += l;
            let slots = run / total * f64::from(bars.parse::<u32>().unwrap()) * 16.0;
            let frac = (slots - slots.floor() - 0.5).abs();
            assert!(
                frac > 0.01,
                "a note change at 16th {slots} is near a rounding boundary"
            );
        }
    }
}
