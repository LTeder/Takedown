//! `takedown render take.wav` end to end, on the lens's synthetic take: six
//! bars of kick, snare and hat at 104 BPM with swing 0.2, a hum, clicks, a
//! noise bed and four bars at 92 BPM (`crates/lens/tests/common`), written to
//! a WAV and rendered by the binary.

#[allow(dead_code)]
#[path = "../../lens/tests/common/mod.rs"]
mod common;

use std::path::{Path, PathBuf};
use std::process::Command;

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("takedown-cli-pipeline-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    dir.join(name)
}

fn write_take(path: &Path) -> Vec<(u64, &'static str)> {
    let (x, truth) = common::take();
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: common::SR,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(path, spec).unwrap();
    for v in x {
        w.write_sample(v).unwrap();
    }
    w.finalize().unwrap();
    truth
}

fn takedown(args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_takedown"))
        .args(args)
        .output()
        .unwrap()
}

/// The summary line that starts with `label` (`take:`, `loop:`, `hum:`).
fn line<'a>(stderr: &'a str, label: &str) -> &'a str {
    stderr
        .lines()
        .find(|l| l.starts_with(label))
        .unwrap_or_else(|| panic!("no {label:?} line in {stderr}"))
}

/// The number just before `unit` in `line` (`"79 hits"`, `"104.01 BPM"`).
fn number_before(line: &str, unit: &str) -> f64 {
    let at = line
        .find(unit)
        .unwrap_or_else(|| panic!("no {unit:?} in {line}"));
    let head = line[..at].trim_end();
    let start = head
        .rfind(|c: char| !(c.is_ascii_digit() || c == '.' || c == '-'))
        .map_or(0, |i| i + 1);
    head[start..]
        .parse()
        .unwrap_or_else(|e| panic!("{line}: {e}"))
}

fn read_wav(path: &Path) -> (hound::WavSpec, Vec<f32>) {
    let mut r = hound::WavReader::open(path).unwrap();
    let spec = r.spec();
    (spec, r.samples::<f32>().map(Result::unwrap).collect())
}

#[test]
fn a_synthetic_take_renders_one_loop_at_its_tempo() {
    let take = scratch("take.wav");
    let out = scratch("loop.wav");
    let truth = write_take(&take);
    let o = takedown(&[
        "render",
        take.to_str().unwrap(),
        "--out",
        out.to_str().unwrap(),
    ]);
    let stderr = String::from_utf8_lossy(&o.stderr);
    assert!(o.status.success(), "{stderr}");

    // Within a tenth of the drum voices: the take's four quiet clicks are
    // meant to be dropped, and bursts on its noise bed that clear the floor
    // are hits (`crates/lens/tests/parity.rs` checks every hit's role).
    let drums = truth.iter().filter(|t| t.1 != "noise").count() as f64;
    let hits = number_before(line(&stderr, "take:"), "hits");
    assert!(
        (hits - drums).abs() <= 0.1 * drums,
        "{hits} hits for {drums} drum voices"
    );
    let bpm = number_before(line(&stderr, "loop:"), "BPM");
    assert!((bpm - 104.0).abs() < 0.5, "{bpm} BPM");
    // The hum is A, C, E, D, A: A minor, and a bassline over the loop.
    let hum = line(&stderr, "hum:");
    assert!(hum.contains("A minor"), "{hum}");
    let plucks = number_before(hum, "bass plucks");
    assert!(plucks >= 8.0, "{plucks} plucks");

    let (spec, y) = read_wav(&out);
    assert_eq!((spec.channels, spec.sample_rate), (1, common::SR));
    // One loop of 8 bars.
    let want = 128.0 * 15.0 / bpm * f64::from(common::SR);
    assert!(
        (y.len() as f64 - want).abs() < 0.002 * want,
        "{} samples, want about {want}",
        y.len()
    );
    assert!(y.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
    let rms = (y.iter().map(|&v| f64::from(v).powi(2)).sum::<f64>() / y.len() as f64).sqrt();
    assert!(rms > 0.02, "rms {rms}");
    // Sound in every bar, not just somewhere.
    for (b, bar) in y.chunks(y.len() / 8).take(8).enumerate() {
        assert!(bar.iter().any(|v| v.abs() > 0.05), "bar {b} is silent");
    }

    // The same loop as MPE MIDI beside it: as many hits and bass notes as
    // the voice played, at the loop's tempo, one loop long.
    let mid = out.with_extension("mid");
    let bytes = std::fs::read(&mid).unwrap();
    let rate = takedown_core::time::SampleRate::new(common::SR).unwrap();
    let read = takedown_midi::decode(&bytes, rate, None).unwrap();
    let voice = line(&stderr, out.to_str().unwrap());
    let hits = number_before(voice, "hits");
    let plucks = number_before(voice, "plucks");
    assert_eq!(read.track.hits().len() as f64, hits, "{voice}");
    assert_eq!(read.track.spans().len() as f64, plucks, "{voice}");
    let roles: Vec<&str> = read
        .track
        .roles()
        .iter()
        .map(takedown_core::hit::RoleName::as_str)
        .collect();
    assert_eq!(
        roles,
        ["hat_closed", "kick", "snare"],
        "GM keys 42, 36 and 38"
    );
    let us = read.binding.time.tempo().segments()[0].us_per_quarter;
    assert!(
        (60e6 / f64::from(us) - bpm).abs() < 0.01,
        "{us} us per quarter"
    );
    assert_eq!(
        read.track.len(),
        y.len() as u64,
        "the file is one loop long"
    );
}

#[test]
fn every_variant_renders_a_loop_and_the_output_defaults_beside_the_take() {
    let take = scratch("default.wav");
    write_take(&take);
    let t = take.to_str().unwrap();
    for (variant, bars) in [
        ("as-played", "4"),
        ("half-time", "4"),
        ("double-time", "16"),
        ("fill", "8"),
    ] {
        let _ = std::fs::remove_file(scratch("default-takedown.wav"));
        let o = takedown(&["render", t, "--variant", variant, "--bars", bars]);
        let stderr = String::from_utf8_lossy(&o.stderr);
        assert!(o.status.success(), "{variant}: {stderr}");
        let bpm = number_before(line(&stderr, "loop:"), "BPM");
        let (_, y) = read_wav(&scratch("default-takedown.wav"));
        let bars: f64 = bars.parse().unwrap();
        let want = bars * 16.0 * 15.0 / bpm * f64::from(common::SR);
        assert!(
            (y.len() as f64 - want).abs() < 0.002 * want,
            "{variant}: {} samples, want about {want}",
            y.len()
        );
        let rms = (y.iter().map(|&v| f64::from(v).powi(2)).sum::<f64>() / y.len() as f64).sqrt();
        assert!(rms > 0.02, "{variant}: rms {rms}");
    }
}

#[test]
fn bad_options_and_overwriting_the_take_are_refused() {
    let take = scratch("refused.wav");
    write_take(&take);
    let t = take.to_str().unwrap();
    // A take named .mid would be overwritten by the .mid of a WAV beside it.
    let named_mid = scratch("refused-take.mid");
    write_take(&named_mid);
    let beside = scratch("refused-take.wav");
    let (lower, upper) = (scratch("refused-loop.mid"), scratch("refused-loop.MID"));
    let (m, b) = (named_mid.to_str().unwrap(), beside.to_str().unwrap());
    let (lower_s, upper_s) = (lower.to_str().unwrap(), upper.to_str().unwrap());
    for args in [
        &["render"][..],
        &["render", t, "--bars", "6"][..],
        &["render", t, "--variant", "triple"][..],
        &["render", t, "--out", "--bars", "4"][..],
        &["render", t, "--cycles", "2"][..],
        &["render", t, "--last-cycle"][..],
        &["render", t, "--out", t][..],
        &["render", m, "--out", b][..],
        &["render", t, "--out", lower_s][..],
        &["render", t, "--out", upper_s][..],
        &["render", "no-such-take.wav"][..],
    ] {
        let o = takedown(args);
        assert!(!o.status.success(), "{args:?} succeeded");
        assert_ne!(o.stderr.len(), 0, "{args:?}: no message");
    }
    // The takes are still takes, and nothing was written.
    assert_eq!(read_wav(&take).1.len(), common::take().0.len());
    assert_eq!(read_wav(&named_mid).1.len(), common::take().0.len());
    for p in [&beside, &lower, &upper] {
        assert!(!p.exists(), "{} was written", p.display());
    }
}
