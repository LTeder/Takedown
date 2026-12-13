//! Reads a take through the lens once and writes the Formula voice's export
//! for each groove, plus what the lens found, for the slider listening page.
//!
//! ```text
//! cargo run --release -p takedown-drums --example arrange -- TAKE.wav --out DIR [--bars 8]
//! ```
//!
//! Writes `DIR/as-played.json`, `DIR/half-time.json` and
//! `DIR/double-time.json` (exports that `render_export` renders, and that a
//! page may change the swing and machine settings of before rendering), and
//! `DIR/take.json`: the take's length, the loop's tempo, read swing, key and
//! region, every beat region with its tempo, and where the hum the bass comes
//! from lies. `takedown render take.wav` runs the same lens and arrangement
//! and renders one variant; this is a tool for listening tests.

use std::path::{Path, PathBuf};
use std::process::ExitCode;

use serde::Serialize;
use takedown_core::project::json;
use takedown_drums::formula::{self, BassIn, Variant};
use takedown_evidence::analyze;
use takedown_lens::{FRAME_HZ, LoopSettings, Role, bassline, find_loop, take_hits, tempo};

const USAGE: &str = "usage: arrange TAKE.wav --out DIR [--bars 4|8|16]";

const GROOVES: [(&str, Variant); 3] = [
    ("as-played", Variant::AsPlayed),
    ("half-time", Variant::HalfTime),
    ("double-time", Variant::DoubleTime),
];

#[derive(Serialize)]
struct TakeInfo {
    format: &'static str,
    file: String,
    seconds: f64,
    hits: Counts,
    bpm: f64,
    swing_read: f64,
    key: Option<String>,
    bars: u32,
    /// The beat region the loop comes from, in seconds.
    region_s: [f64; 2],
    pattern_from_s: f64,
    fill_from_s: f64,
    /// Every beat region after cutting where the beat changes, with its tempo.
    regions: Vec<Region>,
    /// Where the hummed notes the bass follows lie, in seconds.
    hum_s: Option<[f64; 2]>,
    grooves: Vec<&'static str>,
}

#[derive(Serialize)]
struct Counts {
    kick: usize,
    snare: usize,
    hat: usize,
}

#[derive(Serialize)]
struct Region {
    from_s: f64,
    to_s: f64,
    bpm: f64,
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("arrange: {e}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), String> {
    let mut input = None;
    let mut out = None;
    let mut bars = 8;
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        match a.as_str() {
            "--out" => out = Some(PathBuf::from(args.next().ok_or(USAGE)?)),
            "--bars" => {
                let v = args.next().ok_or(USAGE)?;
                bars = v.parse().map_err(|_| format!("--bars {v}: {USAGE}"))?;
            }
            s if s.starts_with('-') => return Err(USAGE.into()),
            s if input.is_none() => input = Some(PathBuf::from(s)),
            _ => return Err(USAGE.into()),
        }
    }
    let input = input.ok_or(USAGE)?;
    let out = out.ok_or(USAGE)?;
    std::fs::create_dir_all(&out).map_err(|e| format!("{}: {e}", out.display()))?;

    let (x, sr) = read_mono(&input)?;
    let a = analyze(&x, sr);
    let take = take_hits(&a, &x);
    let l = find_loop(&take, &x, LoopSettings { bars }).map_err(|e| e.to_string())?;
    let bass = bassline(&take, &l);
    let plucks: Vec<BassIn> = bass
        .plucks
        .iter()
        .map(|p| BassIn {
            start: p.start,
            midi: i64::from(p.midi),
            vel: p.vel,
        })
        .collect();
    for (name, variant) in GROOVES {
        let ex = formula::arrange(&l, &plucks, variant);
        let bytes = formula::write_export(&ex).map_err(|e| e.to_string())?;
        write(&out.join(format!("{name}.json")), &bytes)?;
    }

    let n = take.frames.len();
    let regions = tempo::beat_regions(n, &take.hits, &take.tonal)
        .into_iter()
        .flat_map(|r| tempo::steady_parts(r, &take.hits, n))
        .map(|(s, e)| {
            let rh: Vec<_> = take
                .hits
                .iter()
                .filter(|h| {
                    let f = h.t * FRAME_HZ;
                    s as f64 <= f && f < e as f64
                })
                .copied()
                .collect();
            let env = tempo::pulse(&rh, n);
            Region {
                from_s: s as f64 / FRAME_HZ,
                to_s: e as f64 / FRAME_HZ,
                bpm: 60.0 * FRAME_HZ / tempo::beat_period(&env[s..e]),
            }
        })
        .collect();
    let count = |r: Role| take.hits.iter().filter(|h| h.role == r).count();
    let info = TakeInfo {
        format: "takedown-arrange-take",
        file: input
            .file_name()
            .map_or_else(String::new, |s| s.to_string_lossy().into_owned()),
        seconds: x.len() as f64 / f64::from(sr),
        hits: Counts {
            kick: count(Role::Kick),
            snare: count(Role::Snare),
            hat: count(Role::Hat),
        },
        bpm: l.bpm,
        swing_read: l.swing,
        key: bass.key.map(|k| k.to_string()),
        bars: l.bars,
        region_s: [l.region.0 as f64 / FRAME_HZ, l.region.1 as f64 / FRAME_HZ],
        pattern_from_s: l.pattern_from_s,
        fill_from_s: l.fill_from_s,
        regions,
        hum_s: bass
            .notes
            .first()
            .zip(bass.notes.last())
            .map(|(a, b)| [a.start_s, b.end_s]),
        grooves: GROOVES.iter().map(|(name, _)| *name).collect(),
    };
    let mut bytes = json::to_vec_pretty(&info).map_err(|e| e.to_string())?;
    bytes.push(b'\n');
    write(&out.join("take.json"), &bytes)?;
    println!(
        "{}: {:.2} BPM, swing {:.3}, region {:.2} to {:.2} s; wrote {}",
        input.display(),
        l.bpm,
        l.swing,
        info.region_s[0],
        info.region_s[1],
        out.display()
    );
    Ok(())
}

fn write(path: &Path, bytes: &[u8]) -> Result<(), String> {
    std::fs::write(path, bytes).map_err(|e| format!("{}: {e}", path.display()))
}

fn read_mono(path: &Path) -> Result<(Vec<f32>, u32), String> {
    let fail = |e: hound::Error| format!("{}: {e}", path.display());
    let mut reader = hound::WavReader::open(path).map_err(fail)?;
    let spec = reader.spec();
    if spec.sample_rate == 0 {
        return Err(format!("{}: sample rate is 0", path.display()));
    }
    let channels = usize::from(spec.channels.max(1));
    let interleaved: Vec<f32> = match spec.sample_format {
        hound::SampleFormat::Float => reader
            .samples::<f32>()
            .collect::<Result<_, _>>()
            .map_err(fail)?,
        hound::SampleFormat::Int => {
            let scale = 1.0 / f64::from(1u32 << (spec.bits_per_sample.clamp(1, 32) - 1));
            reader
                .samples::<i32>()
                .map(|s| s.map(|v| (f64::from(v) * scale) as f32))
                .collect::<Result<_, _>>()
                .map_err(fail)?
        }
    };
    Ok((
        interleaved
            .chunks_exact(channels)
            .map(|frame| frame.iter().sum::<f32>() / channels as f32)
            .collect(),
        spec.sample_rate,
    ))
}
