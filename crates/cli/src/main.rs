//! `takedown` command-line tool.
//!
//! ```text
//! takedown analyze IN.wav [--frames FRAMES.csv] [--onsets ONSETS.csv]
//! takedown render TAKE.wav [--out OUT.wav] [--bars 4|8|16] [--variant as-played|half-time|double-time|fill]
//! ```
//!
//! `analyze` writes one CSV row per 200 Hz control frame (to stdout unless
//! `--frames` is given) and, with `--onsets`, every onset candidate with its
//! strength and the default pick. The CSV exists so `research/eval` can score
//! against the literature with mir_eval; it is an output format, not a store.
//!
//! `render` turns a take into one loop of the Formula voice (see `render.rs`),
//! written to `OUT.wav`, by default `TAKE-takedown.wav` beside the take, and
//! the same loop as MPE MIDI in `OUT.mid` beside it.

mod analyze;
mod render;
mod wav;

use std::path::PathBuf;
use std::process::ExitCode;

const USAGE: &str = "usage: takedown analyze IN.wav [--frames FRAMES.csv] [--onsets ONSETS.csv]
       takedown render TAKE.wav [--out OUT.wav] [--bars 4|8|16] [--variant as-played|half-time|double-time|fill]";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.first().map(String::as_str) {
        Some("analyze") => parse_analyze(&args[1..]).and_then(|a| analyze::run(&a)),
        Some("render") => parse_render(&args[1..]).and_then(|a| render::run(&a)),
        Some("--version" | "-V") => {
            println!("takedown {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        _ => Err(USAGE.to_string()),
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("takedown: {e}");
            ExitCode::FAILURE
        }
    }
}

fn parse_analyze(args: &[String]) -> Result<analyze::Args, String> {
    let mut input = None;
    let mut frames = None;
    let mut onsets = None;
    let mut it = args.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--frames" => frames = Some(PathBuf::from(it.next().ok_or(USAGE)?)),
            "--onsets" => onsets = Some(PathBuf::from(it.next().ok_or(USAGE)?)),
            s if s.starts_with('-') => return Err(format!("unknown option {s}\n{USAGE}")),
            s if input.is_none() => input = Some(PathBuf::from(s)),
            _ => return Err(USAGE.to_string()),
        }
    }
    Ok(analyze::Args {
        input: input.ok_or(USAGE)?,
        frames,
        onsets,
    })
}

/// An option's value; another option where it belongs means it is missing.
fn value<'a>(it: &mut std::slice::Iter<'a, String>, opt: &str) -> Result<&'a String, String> {
    it.next()
        .filter(|v| !v.starts_with("--"))
        .ok_or_else(|| format!("{opt} needs a value\n{USAGE}"))
}

fn parse_render(args: &[String]) -> Result<render::Args, String> {
    let mut input = None;
    let mut out = None;
    let mut bars = 8;
    let mut variant = render::variant("as-played").expect("a known variant");
    let mut it = args.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--out" => out = Some(PathBuf::from(value(&mut it, "--out")?)),
            "--bars" => {
                let v = value(&mut it, "--bars")?;
                bars = v
                    .parse()
                    .ok()
                    .filter(|b| matches!(b, 4 | 8 | 16))
                    .ok_or_else(|| format!("--bars {v}: a loop is 4, 8 or 16 bars"))?;
            }
            "--variant" => {
                let v = value(&mut it, "--variant")?;
                variant = render::variant(v).ok_or_else(|| {
                    format!("--variant {v}: as-played, half-time, double-time or fill")
                })?;
            }
            s if s.starts_with('-') => return Err(format!("unknown option {s}\n{USAGE}")),
            s if input.is_none() => input = Some(PathBuf::from(s)),
            _ => return Err(USAGE.to_string()),
        }
    }
    Ok(render::Args {
        input: input.ok_or(USAGE)?,
        out,
        bars,
        variant,
    })
}
