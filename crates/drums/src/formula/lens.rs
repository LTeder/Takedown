//! A thin lens for the formula voice: the export written by
//! `research/sketches/formula_export.py` (hits and bass plucks per 16th slot,
//! the roll's machine settings) to a `ControlTrack`, a voice and its route.
//!
//! The roll's relationship to the performance (half-time, double-time, built
//! on the fill) is applied before the export, so here a slot is where an
//! event plays. Each hit fires at the first output sample of its slot
//! (rounded down, so never after the sketch's own slot change) and lasts until
//! the next event of the track if that comes within a bar (otherwise
//! [`RING_S`]), which keeps the voice active between events. Each pluck is a
//! gate span reaching the next pluck, at most a bar, abutting spans linked by
//! `Retrigger`, with the pitch curve on the pluck's note from the frame it
//! starts in. Velocity and brightness arrive in the 7 bits
//! the track carries.
//!
//! `cycles` renders the loop that many times. The sketch's tables are
//! circular (a hit at the end of the loop rings into its start), so a loop
//! heard from cold differs from the sketch in its first beats; the last cycle
//! of a two-cycle render is the steady state the sketch renders.

use std::collections::BTreeSet;
use std::fmt;
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use takedown_core::canonical::{MidiBinding, MpeProfile, RoleMap};
use takedown_core::control::{
    ControlTrack, Curves, GateSpan, HitEvent, Link, TrackError, TrackParts, U7, Velocity,
};
use takedown_core::hit::RoleName;
use takedown_core::ids::TakeId;
use takedown_core::migrate::{self, DocumentError};
use takedown_core::musical::{TempoMap, TimeMap};
use takedown_core::project::json;
use takedown_core::seed::{Seed, SeedTree};
use takedown_core::time::{SampleRate, TimelinePos, TimelineSpan, frame_start, frames_covering};
use takedown_render::contract::{
    BindSpec, BoundTrack, Driver, RenderBackend, SliceSource, VoiceRoute,
};

use super::{FormulaParams, FormulaVoice, Grid, Roles};

/// The `format` field of an export.
pub const FORMAT: &str = "takedown-formula-export";
/// The export's `schema_version`.
pub const SCHEMA_VERSION: u32 = 1;
/// How long a hit keeps the voice active when no event follows within a
/// bar, in seconds.
pub const RING_S: f64 = 0.25;
/// The voice's name in the seed tree.
pub const VOICE: &str = "formula";
const ZERO: U7 = U7::new(0).unwrap();
/// Roles, sorted as a track wants them.
const ROLES: [&str; 3] = ["hat", "kick", "snare"];

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Export {
    pub format: String,
    pub schema_version: u32,
    pub sr: u32,
    pub bpm: f64,
    pub sixteenth: f64,
    /// Counter ticks per second, `STEP / sixteenth`, as the sketch computed it.
    pub r: f64,
    pub swing: f64,
    pub slots: u32,
    pub loop_samples: u64,
    pub params: FormulaParams,
    pub hits: Vec<ExportHit>,
    pub plucks: Vec<ExportPluck>,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ExportHit {
    pub slot: i64,
    pub role: String,
    pub vel: u8,
    pub bright: u8,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ExportPluck {
    pub slot: i64,
    pub midi: i64,
    pub vel: u8,
    /// False where the sketch's remapped roll changes note without a pluck;
    /// the voice can only re-pluck there.
    pub exact: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub enum LensError {
    Document(DocumentError),
    Format(String),
    Rate(u32),
    Slots(u32),
    Cycles,
    Params,
    Role(String),
    Pitch(i64),
    Track(TrackError),
    /// No exportable MIDI tempo map for this tempo.
    Tempo(f64),
    /// The export could not be written as JSON (a value that is not finite).
    Write(String),
}

impl fmt::Display for LensError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Document(e) => write!(f, "{e:?}"),
            Self::Format(s) => write!(f, "not a formula export (format {s:?})"),
            Self::Rate(r) => write!(f, "sample rate {r} is not accepted"),
            Self::Slots(s) => write!(f, "{s} slots: need a multiple of 32, at least 64"),
            Self::Cycles => write!(f, "cycles must be at least 1"),
            Self::Params => write!(f, "machine settings out of range"),
            Self::Role(r) => write!(f, "unknown role {r:?} (kick, snare or hat)"),
            Self::Pitch(m) => write!(f, "MIDI note {m} outside the pitch curve's range"),
            Self::Track(e) => write!(f, "{e}"),
            Self::Tempo(bpm) => write!(f, "{bpm} BPM has no exportable MIDI tempo map"),
            Self::Write(e) => write!(f, "the export could not be written: {e}"),
        }
    }
}

impl std::error::Error for LensError {}

/// Reads an export through the versioned loader.
pub fn read_export(bytes: &[u8]) -> Result<Export, LensError> {
    let (ex, _): (Export, _) =
        migrate::load(bytes, &[], SCHEMA_VERSION).map_err(LensError::Document)?;
    if ex.format != FORMAT {
        return Err(LensError::Format(ex.format));
    }
    Ok(ex)
}

/// The export as JSON that [`read_export`] reads back equal, written through
/// `core::project::json` so every float reads back exactly.
pub fn write_export(ex: &Export) -> Result<Vec<u8>, LensError> {
    let mut bytes = json::to_vec_pretty(ex).map_err(|e| LensError::Write(e.to_string()))?;
    bytes.push(b'\n');
    Ok(bytes)
}

/// A track, the voice that renders it, and its route.
#[derive(Clone, Debug)]
pub struct Built {
    track: Arc<ControlTrack>,
    voice: FormulaVoice,
    route: VoiceRoute,
    rate: SampleRate,
}

impl Built {
    pub fn track(&self) -> &Arc<ControlTrack> {
        &self.track
    }

    pub fn voice(&self) -> &FormulaVoice {
        &self.voice
    }

    pub fn route(&self) -> &VoiceRoute {
        &self.route
    }

    pub fn rate(&self) -> SampleRate {
        self.rate
    }

    /// The output sample where the last cycle starts.
    pub fn origin(&self) -> u64 {
        self.voice.grid().origin()
    }

    /// The same voice and loop playing another track, such as the loop read
    /// back from its `.mid` ([`loop_track`]): the voice finds its roles in
    /// that track by name, since a file keeps only the roles its hits use.
    #[must_use]
    pub fn with_track(&self, track: ControlTrack) -> Built {
        let at = |name: &str| {
            track
                .roles()
                .iter()
                .position(|r| r.as_str() == name)
                .and_then(|i| u8::try_from(i).ok())
        };
        let mut voice = self.voice.clone();
        voice.roles = Roles {
            hat: at("hat"),
            kick: at("kick"),
            snare: at("snare"),
        };
        let route = VoiceRoute {
            phrase: true,
            roles: track.roles().iter().cloned().collect(),
        };
        Built {
            track: Arc::new(track),
            voice,
            route,
            rate: self.rate,
        }
    }

    /// Binds the track to the voice at the track's rate. Allocates.
    pub fn bind(&self) -> BoundTrack {
        let mut v = self.voice.clone();
        let info = v.info();
        let prepared = v.prepare(self.rate, 4096);
        let seeds = SeedTree::new(Seed(0));
        let spec = BindSpec {
            voice: VOICE,
            route: &self.route,
            out_rate: self.rate,
            info: &info,
            prepared,
            seeds: &seeds,
        };
        BoundTrack::bind(Arc::clone(&self.track), &spec, &mut NoSlices)
    }

    /// The whole render, through the contract's driver.
    pub fn render(&self) -> Vec<f32> {
        let bound = self.bind();
        let mut v = self.voice.clone();
        let prepared = v.prepare(self.rate, 4096);
        let mut d = Driver::new(&v.info(), prepared, 4096);
        d.start(&mut v, &bound, 0);
        let mut out = vec![0.0; bound.end().0 as usize];
        d.process(&mut v, &bound, &mut out);
        out
    }
}

/// The MIDI keys of the voice's roles: GM kick 36, snare 38 and closed hat
/// 42, and GM percussion 56 for a role the map lacks.
pub const MIDI_KEYS: [(&str, u8); 4] = [("hat", 42), ("kick", 36), ("perc", 56), ("snare", 38)];
/// Ticks per quarter note in the `.mid` (refined if a tick would not be
/// exportable at the loop's rate).
pub const MIDI_PPQ: u16 = 960;

/// How the voice's track is written as MPE MIDI (`takedown-midi`): the
/// default MPE profile (phrase lane on channels 2 to 4, hits on 5 to 16,
/// bend range 48, CC74 brightness) with GM drum keys for the roles
/// ([`MIDI_KEYS`]), at the loop's tempo.
pub fn midi_binding(ex: &Export) -> Result<MidiBinding, LensError> {
    let rate = SampleRate::new(ex.sr).ok_or(LensError::Rate(ex.sr))?;
    let role = |r: &str| RoleName::new(r).map_err(|_| LensError::Role(r.to_owned()));
    let keys = MIDI_KEYS
        .iter()
        .map(|&(r, k)| Ok((role(r)?, k)))
        .collect::<Result<_, LensError>>()?;
    let profile = MpeProfile {
        roles: RoleMap {
            keys,
            fallback: role("perc")?,
        },
        ..MpeProfile::default()
    };
    let tempo = TempoMap::from_bpm(ex.bpm).map_err(|_| LensError::Tempo(ex.bpm))?;
    let time = TimeMap::new(MIDI_PPQ, tempo, 0)
        .ok()
        .and_then(|t| t.exportable_for(rate))
        .ok_or(LensError::Tempo(ex.bpm))?;
    Ok(MidiBinding { profile, time })
}

/// The loop as one track, for its `.mid`: the events of one loop at the
/// samples where the rendered loop plays them (a one-cycle build places
/// them exactly as the last cycle of a longer one), and nothing past the
/// loop's end, so the file is one loop long. A hit or gate that would ring
/// into the next repeat stops at the end. The next loop's first pluck can
/// land a sample before the end (slot times are rounded down); the voice
/// hears it only from its own slot, and the file leaves it out.
pub fn loop_track(ex: &Export) -> Result<ControlTrack, LensError> {
    let built = build(ex, 1, true)?;
    let grid = built.voice.grid();
    let len = ex.loop_samples;
    let mut parts = (*built.track).clone().into_parts();
    parts.len = len;
    for h in &mut parts.hits {
        h.dur = h.dur.min(len.saturating_sub(h.at.0)).max(1);
    }
    parts
        .spans
        .retain(|s| s.on.0 < len && grid.slot_of(s.on.0) < grid.slots());
    for s in &mut parts.spans {
        s.off = TimelinePos(s.off.0.min(len));
    }
    let frames = frames_covering(len, built.rate) as usize;
    for c in [
        &mut parts.curves.pitch_st,
        &mut parts.curves.amp_db,
        &mut parts.curves.bright,
        &mut parts.curves.breath,
        &mut parts.curves.vowel_x,
        &mut parts.curves.vowel_y,
    ] {
        c.truncate(frames);
    }
    ControlTrack::new(parts).map_err(LensError::Track)
}

/// The formula voice reads no take audio.
struct NoSlices;

impl SliceSource for NoSlices {
    fn read(&mut self, _: TakeId, _: TimelineSpan, _: SampleRate) -> Option<Vec<f32>> {
        None
    }
}

/// The export as a track of `cycles` loops, and the voice for it.
pub fn build(ex: &Export, cycles: u32, dc_block: bool) -> Result<Built, LensError> {
    let rate = SampleRate::new(ex.sr).ok_or(LensError::Rate(ex.sr))?;
    if ex.slots < 64 || !ex.slots.is_multiple_of(32) {
        return Err(LensError::Slots(ex.slots));
    }
    if cycles == 0 {
        return Err(LensError::Cycles);
    }
    ex.params.check()?;
    let origin = u64::from(cycles - 1) * ex.loop_samples;
    let grid = Grid::new(
        ex.r,
        ex.sixteenth,
        ex.swing,
        ex.slots,
        ex.params.hold,
        origin,
    );
    let tail = u64::from(super::TAIL_FRAMES) * frame_start(1, rate);
    let len = u64::from(cycles) * ex.loop_samples + tail;
    let placed = place(ex, cycles, &grid)?;
    let sr = f64::from(ex.sr);
    let reach = Reach {
        times: &placed.times,
        bar: (16.0 * ex.sixteenth * sr).round() as u64,
        ring: (RING_S * sr) as u64,
        len,
    };
    let hits = hit_events(&placed.hits, &reach)?;
    let spans = gate_spans(&placed.plucks, &reach, u64::from(cycles) * ex.loop_samples)?;
    let curves = pitch_curves(&placed.plucks, len, rate);

    let names: Vec<RoleName> = ROLES
        .iter()
        .map(|r| RoleName::new(r).map_err(|_| LensError::Role((*r).to_owned())))
        .collect::<Result<_, _>>()?;
    let route = VoiceRoute {
        phrase: true,
        roles: names.iter().cloned().collect::<BTreeSet<_>>(),
    };
    let track = ControlTrack::new(TrackParts {
        rate,
        len,
        take: None,
        roles: names,
        curves,
        spans,
        hits,
    })
    .map_err(LensError::Track)?;
    let roles = Roles {
        hat: Some(0),
        kick: Some(1),
        snare: Some(2),
    };
    let voice = FormulaVoice::new(ex.params, grid, roles, dc_block);
    Ok(Built {
        track: Arc::new(track),
        voice,
        route,
        rate,
    })
}

/// Events in output samples: hits `(at, role, vel, bright)` and plucks `(at,
/// midi, vel)`, sorted.
struct Placed {
    hits: Vec<(u64, u8, u8, u8)>,
    /// Includes the phantom loop's, which only end the last gates.
    plucks: Vec<(u64, i64, u8)>,
    /// Every event time, the phantom loop's too.
    times: Vec<u64>,
}

/// Events of `cycles` loops, and of one more for the times the last ones
/// reach to (a loop's end rings into its next start).
fn place(ex: &Export, cycles: u32, grid: &Grid) -> Result<Placed, LensError> {
    let sr = f64::from(ex.sr);
    let origin = grid.origin() as i64;
    let sample = |slot: i64| -> u64 {
        let rel = (grid.slot_seconds(slot) * sr).floor() as i64;
        (origin + rel).max(0) as u64
    };
    let mut out = Placed {
        hits: Vec::new(),
        plucks: Vec::new(),
        times: Vec::new(),
    };
    for c in 0..=i64::from(cycles) {
        let shift = (c - i64::from(cycles - 1)) * grid.slots();
        let past = c == i64::from(cycles);
        for h in &ex.hits {
            let role = ROLES
                .iter()
                .position(|r| *r == h.role)
                .ok_or_else(|| LensError::Role(h.role.clone()))? as u8;
            let at = sample(h.slot + shift);
            out.times.push(at);
            if !past {
                out.hits.push((at, role, h.vel, h.bright));
            }
        }
        for p in &ex.plucks {
            if !(-64..=192).contains(&p.midi) {
                return Err(LensError::Pitch(p.midi));
            }
            let at = sample(p.slot + shift);
            out.times.push(at);
            out.plucks.push((at, p.midi, p.vel));
        }
    }
    out.hits.sort_unstable();
    out.plucks.sort_unstable();
    out.plucks.dedup_by_key(|p| p.0);
    out.times.sort_unstable();
    out.times.dedup();
    Ok(out)
}

/// An event keeps the voice active until the next one if that comes within a
/// bar, so the ghosts and the buzz run through the loop as in the sketch; a
/// longer silence lets the voice go quiet.
struct Reach<'a> {
    times: &'a [u64],
    bar: u64,
    /// Samples a hit lasts with no event within a bar ([`RING_S`]).
    ring: u64,
    len: u64,
}

impl Reach<'_> {
    fn until(&self, at: u64, least: u64) -> u64 {
        let next = self.times.get(self.times.partition_point(|&t| t <= at));
        let to = match next {
            Some(&n) if n - at <= self.bar => n,
            _ => at + least,
        };
        to.min(self.len).max(at + 1)
    }
}

fn vel7(v: u8) -> Result<Velocity, LensError> {
    Velocity::new(v.clamp(1, 127)).ok_or(LensError::Params)
}

fn hit_events(hits: &[(u64, u8, u8, u8)], reach: &Reach<'_>) -> Result<Vec<HitEvent>, LensError> {
    hits.iter()
        .map(|&(at, role, vel, bright)| {
            Ok(HitEvent {
                at: TimelinePos(at),
                anchor: TimelinePos(at),
                dur: reach.until(at, reach.ring) - at,
                role,
                vel: vel7(vel)?,
                bright: U7::new(bright.min(127)).ok_or(LensError::Params)?,
                breath: ZERO,
                mouth: ZERO,
            })
        })
        .collect()
}

/// A pluck holds its gate until the next pluck, at most a bar; abutting gates
/// retrigger.
fn gate_spans(
    plucks: &[(u64, i64, u8)],
    reach: &Reach<'_>,
    end: u64,
) -> Result<Vec<GateSpan>, LensError> {
    let mut spans: Vec<GateSpan> = Vec::new();
    for (i, &(on, _, vel)) in plucks.iter().enumerate() {
        if on >= end {
            break;
        }
        let cap = on + reach.bar;
        let off = plucks
            .get(i + 1)
            .map_or(cap, |p| p.0.min(cap))
            .min(reach.len)
            .max(on + 1);
        let link = match spans.last() {
            Some(prev) if prev.off.0 == on => Link::Retrigger,
            _ => Link::Detached,
        };
        spans.push(GateSpan {
            on: TimelinePos(on),
            off: TimelinePos(off),
            anchor: TimelinePos(on),
            vel: vel7(vel)?,
            link,
        });
    }
    Ok(spans)
}

/// The pitch on each frame is the note sounding at the frame's end, so the
/// frame a pluck starts in already reads its note. The other curves are flat.
fn pitch_curves(plucks: &[(u64, i64, u8)], len: u64, rate: SampleRate) -> Curves {
    let frames = frames_covering(len, rate);
    let pitch: Vec<f32> = (0..frames)
        .map(|f| {
            let end = frame_start(f + 1, rate).min(len) - 1;
            let i = plucks.partition_point(|p| p.0 <= end);
            i.checked_sub(1)
                .map_or(super::terms::NO_NOTE, |i| plucks[i].1) as f32
        })
        .collect();
    let flat = |v: f32| vec![v; frames as usize];
    Curves {
        pitch_st: pitch,
        amp_db: flat(0.0),
        bright: flat(0.0),
        breath: flat(0.0),
        vowel_x: flat(0.0),
        vowel_y: flat(0.0),
    }
}
