//! The Rust half of the lens's export against the Python sketch's.
//!
//! `fixtures/formula.json` (written by `research/sketches/formula_export.py
//! --fixture`) records the synthetic loop the four cases were exported from and
//! each case's relationship to the performance, so `remap` can be held to the
//! sketch's own hits and plucks, exactly.

use serde::Deserialize;
use takedown_drums::formula::{self, BassIn, Export, Rel, Variant};
use takedown_lens::{Loop, LoopHit, Role};

#[derive(Deserialize)]
struct Doc {
    #[serde(rename = "loop")]
    the_loop: FixtureLoop,
    cases: Vec<Case>,
}

#[derive(Deserialize)]
struct FixtureLoop {
    sr: u32,
    n: u64,
    sixteenth: f64,
    hits: Vec<FixtureHit>,
    bass: Vec<FixtureBass>,
}

#[derive(Deserialize)]
struct FixtureHit {
    sample: u64,
    slot: u32,
    role: String,
    vel: f64,
    bright: f64,
    dur: f64,
}

#[derive(Deserialize)]
struct FixtureBass {
    start: u64,
    midi: i64,
    vel: f64,
}

#[derive(Deserialize)]
struct Case {
    name: String,
    rel: String,
    off: u32,
    export: Export,
}

fn rel(name: &str, off: u32) -> Rel {
    match name {
        "asis" => Rel::AsIs,
        "half" => Rel::Half { off },
        "double" => Rel::Double,
        "fill" => Rel::Fill,
        other => panic!("unknown rel {other}"),
    }
}

fn role(name: &str) -> Role {
    match name {
        "kick" => Role::Kick,
        "snare" => Role::Snare,
        "hat" => Role::Hat,
        other => panic!("unknown role {other}"),
    }
}

#[test]
fn remap_gives_the_sketchs_hits_and_plucks_in_every_case() {
    let doc: Doc = serde_json::from_str(include_str!("fixtures/formula.json")).unwrap();
    assert_eq!(doc.cases.len(), 4);
    let l = &doc.the_loop;
    let hits: Vec<LoopHit> = l
        .hits
        .iter()
        .map(|h| LoopHit {
            sample: h.sample,
            src: 0,
            role: role(&h.role),
            vel: h.vel,
            bright: h.bright,
            dur: h.dur,
            slot: h.slot,
        })
        .collect();
    let bass: Vec<BassIn> = l
        .bass
        .iter()
        .map(|b| BassIn {
            start: b.start,
            midi: b.midi,
            vel: b.vel,
        })
        .collect();
    let mut rels = Vec::new();
    for case in &doc.cases {
        let r = rel(&case.rel, case.off);
        rels.push(r);
        let (h, p) = formula::remap(&hits, &bass, l.n, l.sixteenth, l.sr, r);
        assert_eq!(h, case.export.hits, "{}: hits", case.name);
        assert_eq!(p, case.export.plucks, "{}: plucks", case.name);
    }
    // The four cases cover the four relationships.
    for want in [Rel::AsIs, Rel::Double, Rel::Fill] {
        assert!(rels.contains(&want));
    }
    assert!(rels.iter().any(|r| matches!(r, Rel::Half { .. })));
}

/// A loop as the lens would hand over: 8 bars at 150 BPM, 48 kHz, a swing past
/// the export's range, and hits of every role, with velocities off the 7-bit
/// grid.
fn a_loop() -> Loop {
    let sx = 4800.0;
    let mut hits = Vec::new();
    for s in 0..128_u32 {
        let k = s % 16;
        let mut roles = Vec::new();
        if matches!(k, 0 | 6 | 10) {
            roles.push(Role::Kick);
        }
        if matches!(k, 4 | 12) {
            roles.push(Role::Snare);
        }
        if k % 2 == 0 {
            roles.push(Role::Hat);
        }
        for role in roles {
            hits.push(LoopHit {
                sample: (f64::from(s) * sx) as u64,
                src: 0,
                role,
                vel: 0.3 + 0.7 * f64::from((s * 7) % 11) / 10.0,
                bright: f64::from((s * 5) % 13) / 12.0,
                dur: 0.1,
                slot: s,
            });
        }
    }
    Loop {
        sample_rate: 48_000,
        bars: 8,
        n: 614_400,
        bpm: 150.0,
        swing: 0.7,
        hits,
        region: (0, 0),
        region_hits: Vec::new(),
        pattern: Vec::new(),
        fill: Vec::new(),
        pattern_from_s: 0.0,
        fill_from_s: 0.0,
        score: 0.0,
        split: takedown_lens::roles::Split::TooFew,
    }
}

fn a_bass() -> Vec<BassIn> {
    vec![
        BassIn {
            start: 0,
            midi: 40,
            vel: 0.8,
        },
        BassIn {
            start: 40 * 4800,
            midi: 43,
            vel: 0.6,
        },
        BassIn {
            start: 80 * 4800,
            midi: 36,
            vel: 0.9,
        },
    ]
}

#[test]
fn arrange_fills_the_header() {
    let l = a_loop();
    let ex = formula::arrange(&l, &a_bass(), Variant::DoubleTime);
    assert_eq!(ex.format, formula::FORMAT);
    assert_eq!(ex.schema_version, formula::SCHEMA_VERSION);
    assert_eq!(ex.sr, 48_000);
    assert_eq!(ex.bpm, 150.0);
    assert_eq!(ex.sixteenth, 60.0 / 150.0 / 4.0);
    assert_eq!(ex.r, formula::STEP as f64 / ex.sixteenth);
    assert_eq!(ex.swing, 0.5, "swing is clipped to the export's range");
    assert_eq!(ex.slots, 128);
    assert_eq!(ex.loop_samples, 614_400);
    assert_eq!(ex.params, Variant::DoubleTime.params());
    assert_eq!(ex.plucks.len(), 6); // three notes, played twice
    // Everything on the 7-bit grid and in range.
    assert!(
        ex.hits
            .iter()
            .all(|h| (1..=127).contains(&h.vel) && h.bright <= 127)
    );
    assert!(ex.hits.iter().all(|h| (0..128).contains(&h.slot)));
    assert!(ex.params.check().is_ok());
}

#[test]
fn arrange_negative_swing_is_clipped_to_zero() {
    let mut l = a_loop();
    l.swing = -0.05;
    assert_eq!(formula::arrange(&l, &[], Variant::AsPlayed).swing, 0.0);
}

#[test]
fn variants_pass_the_voices_own_check() {
    for v in [
        Variant::AsPlayed,
        Variant::HalfTime,
        Variant::DoubleTime,
        Variant::Fill,
    ] {
        assert!(v.params().check().is_ok(), "{v:?}");
    }
    assert_eq!(Variant::AsPlayed.rel(), Rel::AsIs);
    assert_eq!(Variant::HalfTime.rel(), Rel::Half { off: 0 });
    assert_eq!(Variant::DoubleTime.rel(), Rel::Double);
    assert_eq!(Variant::Fill.rel(), Rel::Fill);
}

#[test]
fn an_arranged_loop_renders_non_silent_audio() {
    let l = a_loop();
    for v in [
        Variant::AsPlayed,
        Variant::HalfTime,
        Variant::DoubleTime,
        Variant::Fill,
    ] {
        let ex = formula::arrange(&l, &a_bass(), v);
        let built = formula::build(&ex, 2, true).unwrap_or_else(|e| panic!("{v:?}: {e}"));
        let y = built.render();
        let peak = y.iter().fold(0.0_f32, |m, s| m.max(s.abs()));
        assert!(peak > 0.05, "{v:?}: peak {peak}");
    }
}

#[test]
fn a_loop_with_no_bass_renders() {
    // A take with fewer than two hum notes has no key and no plucks.
    let ex = formula::arrange(&a_loop(), &[], Variant::AsPlayed);
    assert_eq!(ex.plucks, []);
    let y = formula::build(&ex, 2, true).unwrap().render();
    assert!(y.iter().any(|s| s.abs() > 0.05));
}

#[test]
fn the_written_loop_does_not_depend_on_how_many_loops_primed_it() {
    // `takedown render` writes the second of two loops. The voice's tables
    // wrap, so one loop primes them fully: the last loop of three is the same
    // byte stream as the last of two. (The loops before the last are not:
    // the counter's polymetric terms, every 3rd or 5th 16th, count from the
    // written loop's start, as in the sketch, whose one loop the drums parity
    // test pins byte for byte.)
    let l = a_loop();
    for v in [
        Variant::AsPlayed,
        Variant::HalfTime,
        Variant::DoubleTime,
        Variant::Fill,
    ] {
        let ex = formula::arrange(&l, &a_bass(), v);
        let n = ex.loop_samples as usize;
        let last = |cycles: u32| {
            let built = formula::build(&ex, cycles, false).unwrap();
            let from = built.origin() as usize;
            built.render()[from..from + n].to_vec()
        };
        assert!(
            last(2) == last(3),
            "{v:?}: the written loop depends on its priming"
        );
    }
}
