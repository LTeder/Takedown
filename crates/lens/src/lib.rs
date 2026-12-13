//! The lens: a take's evidence and samples in, musical material out.
//!
//! Evidence is observation; everything here is opinion, and anything a slider
//! will change lives here. Ported from the Python sketches that got from the
//! founder's take to the loop he heard (`research/sketches/render.py` for
//! hits, `loop.py` for the rest). The port matches their behaviour, not their
//! bits: every threshold was read off one take, and a second take may move
//! them.
//!
//! - [`events`]: which picked onsets are hits, phrase accents or dropped, and
//!   the eager tonal mask that decides accents.
//! - [`roles`]: kick by low-band punch, snare against hat by brightness, then
//!   by what lands on beats 2 and 4 once a bar exists.
//! - [`tempo`]: beatboxed regions cut where the beat changes, the pulse
//!   train, tempo by autocorrelation, dynamic-programming beat tracking and
//!   the 16th grid.
//! - [`pattern`]: the 2-bar windows, pattern and fill, swing, and the loop's
//!   hits on its own grid.
//!
//! - [`hum`]: the hum's notes, the key they sit in and snapping to it.
//! - [`bass`]: the bassline, plucks on the loop's kicks and the hum's note
//!   changes.
//!
//! [`take_hits`] runs the first two over a whole take; [`find_loop`] the
//! next two; [`bassline`] reads [`TakeHits::frames`], [`TakeHits::tonal`] and
//! the loop's kicks.

pub mod bass;
pub mod events;
pub mod hum;
pub mod pattern;
pub mod roles;
pub mod stats;
pub mod tempo;

use std::fmt;

use takedown_evidence::Analysis;
use takedown_evidence::decode::{DecodeParams, decode};
use takedown_evidence::onset::{PickParams, pick};

pub use bass::{Bass, BassNote, bassline};
pub use events::{Event, Kind};
pub use hum::{HumNote, Key, best_key, hum_notes, snap};
pub use pattern::{LoopHit, Slotted};
pub use roles::{Hit, Role, Split};

/// Evidence frames per second (`takedown_evidence::frame::CONTROL_HZ`).
pub const FRAME_HZ: f64 = 200.0;
/// A loop needs this many tracked beats in its region.
pub const MIN_BEATS: usize = 10;
/// The fill is the best window at least this many beats from the pattern's.
pub const FILL_MIN_BEATS: usize = 8;

/// The per-frame columns the lens reads, as `f64`, with the decoder's default
/// path. NaN marks a frame where a column is undefined (see
/// `takedown_evidence::timbre`).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Frames {
    pub loudness_db: Vec<f64>,
    pub centroid_hz: Vec<f64>,
    pub centroid_harm: Vec<f64>,
    pub tilt_db_oct: Vec<f64>,
    pub voiced_p: Vec<f64>,
    /// Decoded f0, held through unvoiced frames; 0 where nothing was in range.
    pub f0_hz: Vec<f64>,
    pub voiced: Vec<bool>,
    /// The take's noise floor (`Analysis::noise_floor_db`).
    pub floor_db: f64,
}

impl Frames {
    /// Reads an analysis, decoding pitch with the default settings that
    /// `takedown analyze` writes and the sketches read.
    pub fn new(a: &Analysis) -> Self {
        let d = decode(&a.pitch, &DecodeParams::default());
        let col = |f: fn(&takedown_evidence::timbre::TimbreFrame) -> f32| {
            a.timbre.iter().map(|t| f64::from(f(t))).collect::<Vec<_>>()
        };
        Self {
            loudness_db: col(|t| t.loudness_db),
            centroid_hz: col(|t| t.centroid_hz),
            centroid_harm: col(|t| t.centroid_harm),
            tilt_db_oct: col(|t| t.tilt_db_oct),
            voiced_p: a.pitch.iter().map(|p| f64::from(p.voiced_p)).collect(),
            f0_hz: d.f0_hz.iter().map(|&v| f64::from(v)).collect(),
            voiced: d.voiced,
            floor_db: f64::from(a.noise_floor_db),
        }
    }

    pub fn len(&self) -> usize {
        self.loudness_db.len()
    }

    pub fn is_empty(&self) -> bool {
        self.loudness_db.is_empty()
    }
}

/// A take read as events: every picked onset with what it became, and the
/// hits among them with roles from the whole take.
#[derive(Clone, Debug, PartialEq)]
pub struct TakeHits {
    pub sample_rate: u32,
    pub frames: Frames,
    /// Eager voicing for sound ([`events::tonal_mask`]).
    pub tonal: Vec<bool>,
    pub events: Vec<Event>,
    /// The events of kind [`Kind::Hit`], in time order, with roles.
    pub hits: Vec<Hit>,
}

/// Events and hits of a whole take. `x` is the take at its capture rate, the
/// signal `a` was analysed from. Onsets are the evidence's default pick.
pub fn take_hits(a: &Analysis, x: &[f32]) -> TakeHits {
    let frames = Frames::new(a);
    let tonal = events::tonal_mask(&frames);
    let picked = pick(&a.onsets, a.sample_rate, &PickParams::default());
    let events = events::onset_events(&frames, &picked, a.sample_rate, &tonal);
    let hits = roles::assign_roles(&events, x, a.sample_rate);
    TakeHits {
        sample_rate: a.sample_rate,
        frames,
        tonal,
        events,
        hits,
    }
}

/// How long a loop is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct LoopSettings {
    /// 4, 8 or 16; the last two bars play the fill.
    pub bars: u32,
}

impl Default for LoopSettings {
    fn default() -> Self {
        Self { bars: 8 }
    }
}

/// A loop found in a take: tempo, swing and the hits placed on its own grid,
/// with where they came from.
#[derive(Clone, Debug, PartialEq)]
pub struct Loop {
    pub sample_rate: u32,
    pub bars: u32,
    /// Length in samples.
    pub n: u64,
    pub bpm: f64,
    /// How late the odd 16ths sit, in 16ths, over the whole beat region
    /// ([`pattern::region_swing`]).
    pub swing: f64,
    /// The loop's hits: the pattern in every 2 bars but the last, which play
    /// the fill.
    pub hits: Vec<LoopHit>,
    /// The beatboxed region the loop comes from, frames `[start, end)`.
    pub region: (usize, usize),
    /// The region's hits, with the roles the backbeat split gave them.
    /// [`Slotted::hit`] indexes this.
    pub region_hits: Vec<Hit>,
    pub pattern: Vec<Slotted>,
    pub fill: Vec<Slotted>,
    /// Where the pattern and the fill start in the take, in seconds.
    pub pattern_from_s: f64,
    pub fill_from_s: f64,
    /// The pattern window's score ([`pattern::window_score`]).
    pub score: f64,
    /// How snare and hat were told apart.
    pub split: Split,
}

impl Loop {
    /// Seconds per 16th.
    pub fn sixteenth(&self) -> f64 {
        60.0 / self.bpm / 4.0
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LoopError {
    /// No stretch of 4 s or more with 2 or more hits per second and little pitch.
    NoBeatRegion,
    /// Beat tracking found fewer than [`MIN_BEATS`] beats in every region.
    TooFewBeats,
    /// A loop is 4, 8 or 16 bars.
    Bars(u32),
}

impl fmt::Display for LoopError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoBeatRegion => write!(
                f,
                "no beatboxed stretch: need 4 s or more with 2 or more hits per second and little pitch"
            ),
            Self::TooFewBeats => write!(
                f,
                "beat tracking found fewer than {MIN_BEATS} beats in every beatboxed stretch"
            ),
            Self::Bars(b) => write!(f, "{b} bars: a loop is 4, 8 or 16"),
        }
    }
}

impl std::error::Error for LoopError {}

/// The best-scoring window over every region: (score, window, grid, the
/// region's hits, region).
struct Best {
    score: f64,
    b: usize,
    grid: Vec<f64>,
    hits: Vec<Hit>,
    region: (usize, usize),
}

/// Finds the loop: tempo and beats in each beatboxed region, cut where its
/// hits stop fitting its beat ([`tempo::steady_parts`]), the best 2-bar
/// window over all of them as the pattern, the best window at least
/// [`FILL_MIN_BEATS`] beats away in the same region as the fill, snare against
/// hat by the pattern's backbeat, then the hits placed on the loop's grid.
/// `x` is the take the hits were found in.
pub fn find_loop(take: &TakeHits, x: &[f32], settings: LoopSettings) -> Result<Loop, LoopError> {
    if !matches!(settings.bars, 4 | 8 | 16) {
        return Err(LoopError::Bars(settings.bars));
    }
    let n = take.frames.len();
    let regions: Vec<(usize, usize)> = tempo::beat_regions(n, &take.hits, &take.tonal)
        .into_iter()
        .flat_map(|r| tempo::steady_parts(r, &take.hits, n))
        .collect();
    if regions.is_empty() {
        return Err(LoopError::NoBeatRegion);
    }
    let mut best: Option<Best> = None;
    for &(s, e) in &regions {
        let rh: Vec<Hit> = take
            .hits
            .iter()
            .filter(|h| {
                let f = h.t * FRAME_HZ;
                s as f64 <= f && f < e as f64
            })
            .copied()
            .collect();
        let env = tempo::pulse(&rh, n);
        let env = &env[s..e];
        let period = tempo::beat_period(env);
        let beats: Vec<f64> = tempo::track_beats(env, period)
            .iter()
            .map(|b| b + s as f64)
            .collect();
        if beats.len() < MIN_BEATS {
            continue;
        }
        let grid = tempo::sixteenths(&beats);
        for b in 0..pattern::window_count(&grid) {
            let score = pattern::window_score(&rh, &grid, b);
            if best.as_ref().is_none_or(|x| score > x.score) {
                best = Some(Best {
                    score,
                    b,
                    grid: grid.clone(),
                    hits: rh.clone(),
                    region: (s, e),
                });
            }
        }
    }
    let Best {
        score,
        b,
        grid,
        mut hits,
        region,
    } = best.ok_or(LoopError::TooFewBeats)?;
    let fill_b = pattern::fill_window(&hits, &grid, b);
    // The split reads the pattern as the first roles placed it, then the
    // pattern and fill are taken again with the split's roles.
    let (back, off) = pattern::backbeat_and_offbeats(&pattern::take_pattern(&hits, &grid, b));
    let split = roles::split_snare_hat(&mut hits, &back, &off, x, take.sample_rate);
    let pat = pattern::take_pattern(&hits, &grid, b);
    let fill = pattern::take_pattern(&hits, &grid, fill_b);
    let bpm = pattern::window_bpm(&grid, b);
    let swing = pattern::region_swing(&hits, &grid);
    let six = 60.0 / bpm / 4.0;
    let sr = f64::from(take.sample_rate);
    let n_loop = (f64::from(settings.bars) * 16.0 * six * sr).round_ties_even() as u64;
    let loop_hits = pattern::place(
        &pat,
        &fill,
        &hits,
        settings.bars,
        swing,
        six,
        take.sample_rate,
    );
    Ok(Loop {
        sample_rate: take.sample_rate,
        bars: settings.bars,
        n: n_loop,
        bpm,
        swing,
        hits: loop_hits,
        region,
        region_hits: hits,
        pattern: pat,
        fill,
        pattern_from_s: grid[4 * b] / FRAME_HZ,
        fill_from_s: grid[4 * fill_b] / FRAME_HZ,
        score,
        split,
    })
}
