//! Renders a formula export through the render contract's driver to a mono
//! 32-bit float WAV at the export's rate. The tool for checking the voice
//! against the Python sketch (`research/sketches/formula_export.py`), which
//! writes the exports:
//!
//! ```text
//! cargo run --release -p takedown-drums --example render_export -- \
//!     EXPORT.json --out OUT.wav [--cycles N] [--last-cycle] [--no-dc-block]
//! ```
//!
//! The track holds `--cycles` loops (2 by default): the sketch's tables are
//! circular, so the first loop primes the state the later ones start from.
//! `--last-cycle` writes only the last loop, which is what the sketch renders;
//! `--no-dc-block` leaves out the 12 Hz high-pass and the voice's fixed -6 dB
//! after it, so each sample is the 8-bit byte exactly.

use std::path::PathBuf;
use std::process::ExitCode;

use takedown_drums::formula;

const USAGE: &str =
    "usage: render_export EXPORT.json --out OUT.wav [--cycles N] [--last-cycle] [--no-dc-block]";

struct Args {
    input: PathBuf,
    out: PathBuf,
    cycles: u32,
    last_cycle: bool,
    dc_block: bool,
}

fn parse() -> Result<Args, String> {
    let mut input = None;
    let mut out = None;
    let mut cycles = 2;
    let mut last_cycle = false;
    let mut dc_block = true;
    let mut it = std::env::args().skip(1);
    while let Some(a) = it.next() {
        match a.as_str() {
            "--out" => out = Some(PathBuf::from(it.next().ok_or("--out needs a path")?)),
            "--cycles" => {
                let v = it.next().ok_or("--cycles needs a number")?;
                cycles =
                    v.parse::<u32>().ok().filter(|&c| c >= 1).ok_or_else(|| {
                        format!("--cycles {v}: need a whole number of at least 1")
                    })?;
            }
            "--last-cycle" => last_cycle = true,
            "--no-dc-block" => dc_block = false,
            _ if a.starts_with("--") => return Err(format!("unknown option {a}")),
            _ if input.is_none() => input = Some(PathBuf::from(a)),
            _ => return Err(format!("unexpected argument {a}")),
        }
    }
    Ok(Args {
        input: input.ok_or("no export given")?,
        out: out.ok_or("--out is required")?,
        cycles,
        last_cycle,
        dc_block,
    })
}

fn run(a: &Args) -> Result<(), String> {
    let bytes = std::fs::read(&a.input).map_err(|e| format!("{}: {e}", a.input.display()))?;
    let ex = formula::read_export(&bytes).map_err(|e| format!("{}: {e}", a.input.display()))?;
    let built = formula::build(&ex, a.cycles, a.dc_block).map_err(|e| e.to_string())?;
    let y = built.render();
    let y = if a.last_cycle {
        let from = built.origin() as usize;
        &y[from..from + ex.loop_samples as usize]
    } else {
        &y[..]
    };
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: ex.sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let fail = |e: hound::Error| format!("{}: {e}", a.out.display());
    let mut w = hound::WavWriter::create(&a.out, spec).map_err(fail)?;
    for &v in y {
        w.write_sample(v).map_err(fail)?;
    }
    w.finalize().map_err(fail)?;
    eprintln!(
        "{}: {} hits, {} plucks, {:.1} s at {} Hz",
        a.out.display(),
        built.track().hits().len(),
        built.track().spans().len(),
        y.len() as f64 / f64::from(ex.sr),
        ex.sr
    );
    Ok(())
}

fn main() -> ExitCode {
    let result = parse().and_then(|a| run(&a));
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("render_export: {e}\n{USAGE}");
            ExitCode::FAILURE
        }
    }
}
