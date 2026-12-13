//! Writes the lens's synthetic take (`crates/lens/tests/common`) as a mono
//! 32-bit float WAV, for the CI smoke step that runs `takedown render` on it:
//!
//! ```text
//! cargo run -p takedown-cli --example synthetic_take -- OUT.wav
//! ```

#[allow(dead_code)]
#[path = "../../lens/tests/common/mod.rs"]
mod common;

use std::process::ExitCode;

fn main() -> ExitCode {
    let Some(out) = std::env::args().nth(1) else {
        eprintln!("usage: synthetic_take OUT.wav");
        return ExitCode::FAILURE;
    };
    let (x, _) = common::take();
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: common::SR,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let written = hound::WavWriter::create(&out, spec).and_then(|mut w| {
        for &v in &x {
            w.write_sample(v)?;
        }
        w.finalize()
    });
    match written {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("{out}: {e}");
            ExitCode::FAILURE
        }
    }
}
