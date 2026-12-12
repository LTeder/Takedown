//! `takedown render`: a voice from an export file, through the render
//! contract's driver, to a mono 32-bit float WAV at the export's rate.
//!
//! The only voice so far is `formula`, from an export written by
//! `research/sketches/formula_export.py`. The track holds `--cycles` loops (2 by
//! default): the sketch's tables are circular, so the first loop primes the
//! state the later ones start from. `--last-cycle` writes only the last loop,
//! which is what the sketch renders; `--no-dc-block` leaves out the 12 Hz
//! high-pass and the voice's fixed -6 dB after it, so each sample is the
//! 8-bit byte exactly.

use std::path::PathBuf;

use takedown_drums::formula;

pub struct Args {
    pub input: PathBuf,
    pub voice: String,
    pub out: PathBuf,
    pub cycles: u32,
    pub last_cycle: bool,
    pub dc_block: bool,
}

pub fn run(a: &Args) -> Result<(), String> {
    if a.voice != "formula" {
        return Err(format!("unknown voice {:?} (have: formula)", a.voice));
    }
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
