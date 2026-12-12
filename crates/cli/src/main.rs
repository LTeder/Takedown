//! `takedown` command-line tool.
//!
//! ```text
//! takedown analyze IN.wav [--frames FRAMES.csv] [--onsets ONSETS.csv]
//! takedown render EXPORT.json --voice formula --out OUT.wav [--cycles N] [--last-cycle] [--no-dc-block]
//! ```
//!
//! `analyze` writes one CSV row per 200 Hz control frame (to stdout unless
//! `--frames` is given) and, with `--onsets`, every onset candidate with its
//! strength and the default pick. The CSV exists so `research/eval` can score
//! against the literature with mir_eval; it is an output format, not a store.
//!
//! `render` plays a voice from an export file (see `render.rs`).

mod analyze;
mod render;
mod wav;

use std::path::PathBuf;
use std::process::ExitCode;

const USAGE: &str = "usage: takedown analyze IN.wav [--frames FRAMES.csv] [--onsets ONSETS.csv]
       takedown render EXPORT.json --voice formula --out OUT.wav [--cycles N] [--last-cycle] [--no-dc-block]";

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

fn parse_render(args: &[String]) -> Result<render::Args, String> {
    let mut input = None;
    let mut voice = None;
    let mut out = None;
    let mut cycles = 2;
    let mut last_cycle = false;
    let mut dc_block = true;
    let mut it = args.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--voice" => voice = Some(it.next().ok_or(USAGE)?.clone()),
            "--out" => out = Some(PathBuf::from(it.next().ok_or(USAGE)?)),
            "--cycles" => {
                let v = it.next().ok_or(USAGE)?;
                cycles =
                    v.parse().ok().filter(|&c: &u32| c >= 1).ok_or_else(|| {
                        format!("--cycles {v}: need a whole number of at least 1")
                    })?;
            }
            "--last-cycle" => last_cycle = true,
            "--no-dc-block" => dc_block = false,
            s if s.starts_with('-') => return Err(format!("unknown option {s}\n{USAGE}")),
            s if input.is_none() => input = Some(PathBuf::from(s)),
            _ => return Err(USAGE.to_string()),
        }
    }
    Ok(render::Args {
        input: input.ok_or(USAGE)?,
        voice: voice.ok_or(USAGE)?,
        out: out.ok_or(USAGE)?,
        cycles,
        last_cycle,
        dc_block,
    })
}
