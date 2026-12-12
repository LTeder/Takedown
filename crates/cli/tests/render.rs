//! `takedown render` end to end: the formula voice from an export file.

use std::path::{Path, PathBuf};
use std::process::Command;

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("takedown-cli-render-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    dir.join(name)
}

fn takedown(args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_takedown"))
        .args(args)
        .output()
        .unwrap()
}

/// The fixture's first case (the roll as performed, no approximate plucks):
/// its export written to a file, and the sketch's byte-stream hash.
fn roll1(path: &Path) -> (String, usize) {
    let text = include_str!("../../drums/tests/fixtures/formula.json");
    let f: serde_json::Value = serde_json::from_str(text).unwrap();
    let case = &f["cases"][0];
    assert_eq!(case["name"], "roll1");
    assert_eq!(case["bytes"]["skip"].as_array().map(Vec::len), Some(0));
    std::fs::write(path, serde_json::to_vec(&case["export"]).unwrap()).unwrap();
    (
        case["bytes"]["fnv1a64"].as_str().unwrap().to_owned(),
        case["bytes"]["len"].as_u64().unwrap() as usize,
    )
}

fn fnv1a64(data: &[u8]) -> String {
    let h = data.iter().fold(0xcbf2_9ce4_8422_2325u64, |h, &x| {
        (h ^ u64::from(x)).wrapping_mul(0x0000_0100_0000_01b3)
    });
    format!("{h:016x}")
}

fn read_float(path: &Path) -> (hound::WavSpec, Vec<f32>) {
    let mut r = hound::WavReader::open(path).unwrap();
    let spec = r.spec();
    let y = r.samples::<f32>().map(Result::unwrap).collect();
    (spec, y)
}

#[test]
fn the_last_cycle_without_the_dc_blocker_is_the_sketchs_byte_stream() {
    let export = scratch("roll1.json");
    let out = scratch("roll1-raw.wav");
    let (hash, len) = roll1(&export);
    let o = takedown(&[
        "render",
        export.to_str().unwrap(),
        "--voice",
        "formula",
        "--out",
        out.to_str().unwrap(),
        "--last-cycle",
        "--no-dc-block",
    ]);
    assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
    let (spec, y) = read_float(&out);
    assert_eq!((spec.channels, spec.sample_rate), (1, 48_000));
    assert_eq!(spec.sample_format, hound::SampleFormat::Float);
    assert_eq!(y.len(), len);
    let bytes: Vec<u8> = y.iter().map(|&v| (v * 128.0 + 128.0) as u8).collect();
    assert_eq!(fnv1a64(&bytes), hash);
}

#[test]
fn a_full_render_is_every_cycle_and_the_tail() {
    let export = scratch("roll1-full.json");
    let out = scratch("roll1-full.wav");
    let (_, len) = roll1(&export);
    let o = takedown(&[
        "render",
        export.to_str().unwrap(),
        "--voice",
        "formula",
        "--out",
        out.to_str().unwrap(),
        "--cycles",
        "3",
    ]);
    assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
    let (_, y) = read_float(&out);
    // Three loops and 100 control frames of tail at 48 kHz, plus the
    // contract's rounding slack of a frame.
    let tail = 100 * 240;
    assert!(
        (3 * len + tail..=3 * len + tail + 2 * 240).contains(&y.len()),
        "{} samples",
        y.len()
    );
    assert!(y.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
    assert!(y[len..2 * len].iter().any(|&v| v != 0.0));
}

#[test]
fn an_unknown_voice_or_a_missing_out_is_refused() {
    let export = scratch("roll1-refused.json");
    roll1(&export);
    let e = export.to_str().unwrap();
    for args in [
        &["render", e, "--voice", "pulsar", "--out", "x.wav"][..],
        &["render", e, "--voice", "formula"][..],
        &[
            "render", e, "--voice", "formula", "--out", "x.wav", "--cycles", "0",
        ][..],
    ] {
        let o = takedown(args);
        assert!(!o.status.success(), "{args:?} succeeded");
        assert_ne!(o.stderr.len(), 0, "{args:?}: no message");
    }
}
