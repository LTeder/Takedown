//! Finds the loop in a take and prints what the lens decided.
//!
//! ```text
//! cargo run --release -p takedown-lens --example loop -- TAKE.wav [--bars 8] [--json LOOP.json]
//! ```
//!
//! Prints the hit count by role, the beat region, tempo, swing, the snare and
//! hat split, the pattern and fill as grids (the same layout as
//! `research/sketches/loop.py`'s `loop.json`), and the hum's key, notes and
//! the bass plucks over the loop. `--json` writes the take's events, the loop
//! and the bass for `research/sketches/lens_compare.py`, which compares
//! them with the sketches' lens and can render the loop through Formula. It
//! is a measuring tool; `takedown render take.wav` is the command.

use std::path::PathBuf;
use std::process::ExitCode;

use serde::Serialize;
use takedown_core::project::json;
use takedown_evidence::analyze;
use takedown_lens::{
    Bass, Kind, Loop, LoopSettings, Role, Slotted, Split, TakeHits, bassline, find_loop, take_hits,
};

const USAGE: &str = "usage: loop TAKE.wav [--bars 4|8|16] [--json LOOP.json]";

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("loop: {e}");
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
            "--json" => out = Some(PathBuf::from(args.next().ok_or(USAGE)?)),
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
    let (x, sr) = read_mono(&input)?;
    let a = analyze(&x, sr);
    let take = take_hits(&a, &x);
    let l = find_loop(&take, &x, LoopSettings { bars }).map_err(|e| e.to_string())?;
    let bass = bassline(&take, &l);
    report(&input, &take, &l, x.len());
    report_bass(&l, &bass);
    if let Some(path) = out {
        let doc = Doc::new(&take, &l, &bass);
        let mut bytes = json::to_vec_pretty(&doc).map_err(|e| e.to_string())?;
        bytes.push(b'\n');
        std::fs::write(&path, bytes).map_err(|e| format!("{}: {e}", path.display()))?;
        println!("wrote {}", path.display());
    }
    Ok(())
}

fn count(take: &TakeHits, k: Kind) -> usize {
    take.events.iter().filter(|e| e.kind == k).count()
}

fn report(input: &std::path::Path, take: &TakeHits, l: &Loop, n: usize) {
    let sr = f64::from(take.sample_rate);
    let roles = |hits: &[takedown_lens::Hit]| {
        [Role::Kick, Role::Snare, Role::Hat]
            .map(|r| {
                format!(
                    "{} {}",
                    hits.iter().filter(|h| h.role == r).count(),
                    r.name()
                )
            })
            .join(", ")
    };
    println!(
        "{}: {:.1} s; {} hits ({}), {} phrase accents, {} onsets dropped; floor {:.1} dB",
        input.display(),
        n as f64 / sr,
        take.hits.len(),
        roles(&take.hits),
        count(take, Kind::Accent),
        count(take, Kind::Dropped),
        take.frames.floor_db,
    );
    println!(
        "loop: {:.2} BPM, swing {:.3} 16ths, {} bars ({:.2} s), {} hits; region {:.2} to {:.2} s; \
         pattern from {:.2} s, fill from {:.2} s",
        l.bpm,
        l.swing,
        l.bars,
        l.n as f64 / sr,
        l.hits.len(),
        l.region.0 as f64 / 200.0,
        l.region.1 as f64 / 200.0,
        l.pattern_from_s,
        l.fill_from_s,
    );
    println!("region roles after the split: {}", roles(&l.region_hits));
    println!("roles: {}", split_note(l.split));
    for role in [Role::Kick, Role::Snare, Role::Hat] {
        for (name, p) in [("pattern", &l.pattern), ("fill", &l.fill)] {
            println!(
                "  {:14} {}",
                format!("{name} {}", role.name()),
                grid(p, &l.region_hits, role)
            );
        }
    }
}

fn key_name(b: &Bass) -> String {
    b.key.map_or_else(|| "none".into(), |k| k.to_string())
}

fn report_bass(l: &Loop, b: &Bass) {
    let sr = f64::from(l.sample_rate);
    println!(
        "hum: {} notes, key {}; {} bass plucks",
        b.notes.len(),
        key_name(b),
        b.plucks.len()
    );
    for n in &b.notes {
        println!(
            "  note {:7.3} to {:7.3} s  midi {:6.2}  brightness {:.3}",
            n.start_s, n.end_s, n.midi, n.brt
        );
    }
    for p in &b.plucks {
        println!(
            "  pluck {:7.3} to {:7.3} s  midi {:3}  vel {:.2}  brightness {:.3}",
            p.start as f64 / sr,
            p.end as f64 / sr,
            p.midi,
            p.vel,
            p.brt
        );
    }
}

fn split_note(s: Split) -> String {
    match s {
        Split::TooFew => "too few hits to split".into(),
        Split::Backbeat {
            backbeat_db,
            offbeat_db,
            boundary_db,
        } => format!(
            "snare by backbeat: backbeat {backbeat_db:.1} dB, off-beats {offbeat_db:.1} dB, boundary {boundary_db:.1} dB"
        ),
        Split::Clusters => "snare by two clusters (backbeat and off-beats too alike)".into(),
    }
}

/// 32 slots in groups of four, one letter per hit of `role`.
fn grid(p: &[Slotted], hits: &[takedown_lens::Hit], role: Role) -> String {
    let ch = match role {
        Role::Kick => 'K',
        Role::Snare => 'S',
        Role::Hat => 'h',
    };
    let mut row = ['.'; 32];
    for q in p.iter().filter(|q| hits[q.hit].role == role) {
        row[q.slot] = ch;
    }
    row.chunks(4)
        .map(|c| c.iter().collect::<String>())
        .collect::<Vec<_>>()
        .join(" ")
}

#[derive(Serialize)]
struct Doc {
    format: &'static str,
    version: u32,
    sr: u32,
    floor_db: f64,
    events: Vec<DocEvent>,
    #[serde(rename = "loop")]
    loop_: DocLoop,
    /// The hum's notes, the key ("none" under 2 notes) and the bass plucks.
    hum: DocHum,
}

#[derive(Serialize)]
struct DocHum {
    key: String,
    /// (start s, end s, midi, brightness).
    notes: Vec<(f64, f64, f64, f64)>,
    bass: Vec<DocBass>,
}

#[derive(Serialize)]
struct DocBass {
    start: u64,
    end: u64,
    midi: i32,
    vel: f64,
    brt: f64,
}

#[derive(Serialize)]
struct DocEvent {
    sample: u64,
    kind: &'static str,
    /// The role from the whole take, before the backbeat split; empty for
    /// accents and dropped onsets.
    role: &'static str,
}

#[derive(Serialize)]
struct DocLoop {
    bars: u32,
    n: u64,
    bpm: f64,
    swing: f64,
    region_s: [f64; 2],
    pattern_from_s: f64,
    fill_from_s: f64,
    split: String,
    /// The loop region's hits with the roles the split gave them.
    region_roles: Vec<(u64, &'static str)>,
    pattern: Vec<(usize, u64, &'static str)>,
    fill: Vec<(usize, u64, &'static str)>,
    hits: Vec<DocHit>,
}

#[derive(Serialize)]
struct DocHit {
    sample: u64,
    src: u64,
    role: &'static str,
    vel: f64,
    bright: f64,
    dur: f64,
    slot: u32,
}

impl Doc {
    fn new(take: &TakeHits, l: &Loop, bass: &Bass) -> Self {
        let mut role_of = take.hits.iter().map(|h| (h.sample, h.role.name()));
        let events = take
            .events
            .iter()
            .map(|e| DocEvent {
                sample: e.sample,
                kind: match e.kind {
                    Kind::Hit => "hit",
                    Kind::Accent => "accent",
                    Kind::Dropped => "dropped",
                },
                role: if e.kind == Kind::Hit {
                    role_of.next().map_or("", |(_, r)| r)
                } else {
                    ""
                },
            })
            .collect();
        let slotted = |p: &[Slotted]| {
            p.iter()
                .map(|q| {
                    let h = &l.region_hits[q.hit];
                    (q.slot, h.sample, h.role.name())
                })
                .collect()
        };
        Self {
            format: "takedown-lens-loop",
            version: 1,
            sr: take.sample_rate,
            floor_db: take.frames.floor_db,
            events,
            hum: DocHum {
                key: key_name(bass),
                notes: bass
                    .notes
                    .iter()
                    .map(|n| (n.start_s, n.end_s, n.midi, n.brt))
                    .collect(),
                bass: bass
                    .plucks
                    .iter()
                    .map(|p| DocBass {
                        start: p.start,
                        end: p.end,
                        midi: p.midi,
                        vel: p.vel,
                        brt: p.brt,
                    })
                    .collect(),
            },
            loop_: DocLoop {
                bars: l.bars,
                n: l.n,
                bpm: l.bpm,
                swing: l.swing,
                region_s: [l.region.0 as f64 / 200.0, l.region.1 as f64 / 200.0],
                pattern_from_s: l.pattern_from_s,
                fill_from_s: l.fill_from_s,
                split: split_note(l.split),
                region_roles: l
                    .region_hits
                    .iter()
                    .map(|h| (h.sample, h.role.name()))
                    .collect(),
                pattern: slotted(&l.pattern),
                fill: slotted(&l.fill),
                hits: l
                    .hits
                    .iter()
                    .map(|h| DocHit {
                        sample: h.sample,
                        src: h.src,
                        role: h.role.name(),
                        vel: h.vel,
                        bright: h.bright,
                        dur: h.dur,
                        slot: h.slot,
                    })
                    .collect(),
            },
        }
    }
}

/// Any WAV hound reads, downmixed to mono `f32`, as `takedown analyze` reads
/// it (`crates/cli/src/wav.rs`).
fn read_mono(path: &std::path::Path) -> Result<(Vec<f32>, u32), String> {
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
    let x = interleaved
        .chunks_exact(channels)
        .map(|frame| frame.iter().sum::<f32>() / channels as f32)
        .collect();
    Ok((x, spec.sample_rate))
}
