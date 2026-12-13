//! `takedown render`: a take in, one loop of the Formula voice out, with no
//! Python. The take is analysed (`takedown_evidence::analyze`), the lens finds
//! its hits, loop and bassline (`takedown_lens`), the loop is arranged for the
//! variant (`takedown_drums::formula::arrange`) and the voice renders it
//! through the render contract's driver.
//!
//! The output is one loop, mono 32-bit float at the take's rate, made to be
//! looped, and beside it the same loop as an MPE `.mid` (`takedown-midi`):
//! hits on GM drum keys with velocity and CC74 brightness, bass plucks as
//! MPE notes, at the loop's tempo. The `.mid` is the voice's track for one
//! loop on the file's ticks, so it reads back to what the voice plays within
//! half a tick. The voice's tables are circular (a hit near the end of the loop
//! rings into its start), so two loops are rendered and the second is
//! written: the loop the sketch renders, which one priming loop settles
//! (more change nothing).

use std::path::{Path, PathBuf};

use takedown_core::canonical::QuantiseReport;
use takedown_drums::formula::{self, BassIn, Variant};
use takedown_evidence::analyze;
use takedown_lens::{LoopSettings, Role, bassline, find_loop, take_hits};

use crate::wav::read_mono;

pub struct Args {
    pub input: PathBuf,
    /// Defaults to `<take>-takedown.wav` beside the take.
    pub out: Option<PathBuf>,
    pub bars: u32,
    pub variant: Variant,
}

/// The variant named on the command line.
pub fn variant(name: &str) -> Option<Variant> {
    match name {
        "as-played" => Some(Variant::AsPlayed),
        "half-time" => Some(Variant::HalfTime),
        "double-time" => Some(Variant::DoubleTime),
        "fill" => Some(Variant::Fill),
        _ => None,
    }
}

/// `<dir>/<stem>-takedown.wav` for `<dir>/<stem>.wav`.
pub fn default_out(input: &Path) -> PathBuf {
    let stem = input
        .file_stem()
        .map_or_else(|| "take".into(), |s| s.to_string_lossy().into_owned());
    input.with_file_name(format!("{stem}-takedown.wav"))
}

pub fn run(a: &Args) -> Result<(), String> {
    let out = a.out.clone().unwrap_or_else(|| default_out(&a.input));
    let mid = out.with_extension("mid");
    if same_file(&out, &a.input) || same_file(&mid, &a.input) {
        return Err(format!(
            "{}: the output would overwrite the take",
            out.display()
        ));
    }
    if out
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("mid"))
    {
        return Err(format!(
            "{}: the .mid is written beside the WAV; give --out a .wav name",
            out.display()
        ));
    }
    let take = read_mono(&a.input)?;
    let x = &take.samples;
    let analysis = analyze(x, take.sample_rate);
    let hits = take_hits(&analysis, x);
    let l = find_loop(&hits, x, LoopSettings { bars: a.bars })
        .map_err(|e| format!("{}: {e}", a.input.display()))?;
    let bass = bassline(&hits, &l);
    let plucks: Vec<BassIn> = bass
        .plucks
        .iter()
        .map(|p| BassIn {
            start: p.start,
            midi: i64::from(p.midi),
            vel: p.vel,
        })
        .collect();
    let ex = formula::arrange(&l, &plucks, a.variant);
    let built = formula::build(&ex, 2, true).map_err(|e| e.to_string())?;
    let y = built.render();
    let from = built.origin() as usize;
    let one = &y[from..from + ex.loop_samples as usize];

    // Both files are made before either is written, so a failure leaves neither.
    let binding = formula::midi_binding(&ex).map_err(|e| e.to_string())?;
    let track = formula::loop_track(&ex).map_err(|e| e.to_string())?;
    let file =
        takedown_midi::encode(&track, &binding).map_err(|e| format!("{}: {e}", mid.display()))?;
    write_wav(&out, one, take.sample_rate)?;
    std::fs::write(&mid, &file.bytes).map_err(|e| format!("{}: {e}", mid.display()))?;

    let count = |r: Role| hits.hits.iter().filter(|h| h.role == r).count();
    eprintln!(
        "take: {} hits (kick {}, snare {}, hat {}), {:.1} s",
        hits.hits.len(),
        count(Role::Kick),
        count(Role::Snare),
        count(Role::Hat),
        x.len() as f64 / f64::from(take.sample_rate)
    );
    eprintln!(
        "loop: {:.2} BPM, swing {:.3}, {} bars, {} hits, from {:.2} to {:.2} s of the take",
        l.bpm,
        l.swing,
        l.bars,
        l.hits.len(),
        l.region.0 as f64 / takedown_lens::FRAME_HZ,
        l.region.1 as f64 / takedown_lens::FRAME_HZ,
    );
    eprintln!(
        "hum: {} notes, key {}, {} bass plucks",
        bass.notes.len(),
        bass.key
            .map_or_else(|| "none".to_owned(), |k| k.to_string()),
        bass.plucks.len()
    );
    eprintln!(
        "{}: formula {:?}, {} hits, {} plucks, {:.2} s at {} Hz",
        out.display(),
        a.variant,
        ex.hits.len(),
        ex.plucks.len(),
        one.len() as f64 / f64::from(take.sample_rate),
        take.sample_rate
    );
    let r = file.report;
    eprintln!(
        "{}: {} hits on GM drum keys, {} bass notes as MPE notes, {} PPQ at {:.2} BPM{}",
        mid.display(),
        track.hits().len(),
        track.spans().len(),
        binding.time.ppq(),
        ex.bpm,
        if r == QuantiseReport::default() {
            String::new()
        } else {
            format!(
                "; quantising choked {} hits, dropped {} notes, clamped {} frames, remapped {} roles",
                r.choked_hits, r.dropped_spans, r.clamped_frames, r.remapped_roles
            )
        }
    );
    Ok(())
}

/// Whether two paths name one file that exists (the output may not exist yet).
fn same_file(a: &Path, b: &Path) -> bool {
    match (a.canonicalize(), b.canonicalize()) {
        (Ok(a), Ok(b)) => a == b,
        _ => false,
    }
}

fn write_wav(path: &Path, y: &[f32], sample_rate: u32) -> Result<(), String> {
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let fail = |e: hound::Error| format!("{}: {e}", path.display());
    let mut w = hound::WavWriter::create(path, spec).map_err(fail)?;
    for &v in y {
        w.write_sample(v).map_err(fail)?;
    }
    w.finalize().map_err(fail)
}
