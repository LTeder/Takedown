//! The formula voice against the Python sketch it was ported from, and
//! against the render contract's laws.
//!
//! `fixtures/formula.json` is written by `research/sketches/formula_export.py
//! --fixture` from a synthetic loop: one case per kind of roll (as is, half-time,
//! double-time, built on the fill), each with the sketch's own output.

use serde::Deserialize;
use takedown_drums::formula::{self, Built, Export};
use takedown_render::contract::testkit::{
    FIXED_BLOCKS, first_bit_difference, render_blocks, render_from_segment, render_mono,
    tail_overrun,
};
use takedown_render::contract::{Prepared, RenderBackend};

#[derive(Deserialize)]
struct Fixture {
    cases: Vec<Case>,
}

#[derive(Deserialize)]
struct Case {
    name: String,
    export: Export,
    bytes: Bytes,
    blocked: Blocked,
}

#[derive(Deserialize)]
struct Bytes {
    fnv1a64: String,
    len: usize,
    every: usize,
    sampled: Vec<u8>,
    /// Samples after an approximate pluck, which the voice need not match.
    skip: Vec<[usize; 2]>,
}

#[derive(Deserialize)]
struct Blocked {
    at: Vec<usize>,
    values: Vec<f64>,
}

fn cases() -> Vec<Case> {
    let f: Fixture = serde_json::from_str(include_str!("fixtures/formula.json")).unwrap();
    assert_eq!(f.cases.len(), 4);
    f.cases
}

fn fnv1a64(data: &[u8]) -> String {
    let h = data.iter().fold(0xcbf2_9ce4_8422_2325u64, |h, &x| {
        (h ^ u64::from(x)).wrapping_mul(0x0000_0100_0000_01b3)
    });
    format!("{h:016x}")
}

/// The last cycle of a two-cycle render: the first only primes the state, as
/// the sketch's tables are circular.
fn last_cycle(built: &Built, len: usize) -> Vec<f32> {
    let y = built.render();
    let from = built.origin() as usize;
    y[from..from + len].to_vec()
}

#[test]
fn the_byte_stream_matches_the_sketch_bit_for_bit() {
    for case in cases() {
        let built = formula::build(&case.export, 2, false).unwrap();
        let y = last_cycle(&built, case.bytes.len);
        let mut bytes: Vec<u8> = y
            .iter()
            .map(|&v| {
                let b = f64::from(v) * 128.0 + 128.0;
                assert_eq!(b, b.round(), "{}: output is not an 8-bit byte", case.name);
                b as u8
            })
            .collect();
        for &[a, b] in &case.bytes.skip {
            bytes[a..b].fill(128);
        }
        let first = bytes
            .iter()
            .step_by(case.bytes.every)
            .zip(&case.bytes.sampled)
            .position(|(a, b)| a != b);
        assert_eq!(
            first.map(|i| i * case.bytes.every),
            None,
            "{}: first sampled byte that differs (sample index)",
            case.name
        );
        assert_eq!(fnv1a64(&bytes), case.bytes.fnv1a64, "{}", case.name);
    }
}

#[test]
fn the_dc_blocked_output_matches_the_sketch() {
    for case in cases() {
        let built = formula::build(&case.export, 2, true).unwrap();
        let y = last_cycle(&built, case.bytes.len);
        let worst = case
            .blocked
            .at
            .iter()
            .zip(&case.blocked.values)
            .map(|(&i, &v)| (f64::from(y[i]) / formula::OUTPUT_GAIN - v).abs())
            .fold(0.0, f64::max);
        assert!(worst < 1e-5, "{}: worst difference {worst}", case.name);
        let peak = y.iter().fold(0.0f32, |p, v| p.max(v.abs()));
        assert!(peak <= 1.0, "{}: peak {peak}", case.name);
    }
}

fn prepared(built: &Built) -> (formula::FormulaVoice, Prepared) {
    let mut v = built.voice().clone();
    let p = v.prepare(built.rate(), 4096);
    (v, p)
}

#[test]
fn rendering_is_block_size_invariant() {
    for case in cases() {
        let built = formula::build(&case.export, 1, true).unwrap();
        let bound = built.bind();
        let len = bound.end().0;
        let (mut v, p) = prepared(&built);
        let mono = render_mono(&mut v, p, &bound, 4096, len);
        for blocks in [&FIXED_BLOCKS[..], &[1, 2, 3][..], &[4096, 1][..]] {
            let (mut v, p) = prepared(&built);
            let chunked = render_blocks(&mut v, p, &bound, 4096, len, blocks);
            assert_eq!(
                first_bit_difference(&mono, &chunked),
                None,
                "{}: blocks {blocks:?}",
                case.name
            );
        }
    }
}

/// Bars 3 to 5 emptied, so the track has quiet in it and more than one segment.
fn with_a_gap(ex: &Export) -> Export {
    let mut ex = ex.clone();
    ex.hits.retain(|h| !(32..80).contains(&h.slot));
    ex.plucks.retain(|p| !(32..80).contains(&p.slot));
    ex
}

#[test]
fn a_render_from_any_segment_matches_the_whole() {
    for case in cases() {
        let built = formula::build(&with_a_gap(&case.export), 1, true).unwrap();
        let bound = built.bind();
        let len = bound.end().0;
        assert!(bound.segments().len() > 1, "{}: no gap", case.name);
        let (mut v, p) = prepared(&built);
        let whole = render_mono(&mut v, p, &bound, 4096, len);
        for (i, seg) in bound.segments().iter().enumerate() {
            let (mut v, p) = prepared(&built);
            let part = render_from_segment(&mut v, p, &bound, 4096, i, len, &[777, 4096]);
            assert_eq!(
                first_bit_difference(&whole[seg.start.0 as usize..], &part),
                None,
                "{}: segment {i}",
                case.name
            );
        }
    }
}

#[test]
fn the_voice_is_silent_after_its_activity() {
    for case in cases() {
        let built = formula::build(&with_a_gap(&case.export), 1, true).unwrap();
        let bound = built.bind();
        let (mut v, _) = prepared(&built);
        assert_eq!(tail_overrun(&mut v, &bound, 4096), 0.0, "{}", case.name);
    }
}

#[test]
fn the_export_reads_through_the_versioned_loader() {
    let text = include_str!("fixtures/formula.json");
    let f: serde_json::Value = serde_json::from_str(text).unwrap();
    let export = serde_json::to_vec(&f["cases"][0]["export"]).unwrap();
    let ex = formula::read_export(&export).unwrap();
    assert_eq!(ex.slots, 128);
    let mut wrong = f["cases"][0]["export"].clone();
    wrong["schema_version"] = 2.into();
    assert!(formula::read_export(&serde_json::to_vec(&wrong).unwrap()).is_err());
}

#[test]
fn a_written_export_reads_back_equal() {
    for case in &cases() {
        let bytes = formula::write_export(&case.export).unwrap();
        assert_eq!(
            formula::read_export(&bytes).unwrap(),
            case.export,
            "{}",
            case.name
        );
    }
}
