//! Formula: a drum loop as one-line integer formulas of a counter, in the
//! bytebeat tradition. Ported from `research/sketches/palettes/formula.py`, the
//! idea the founder marked "would use" in rounds 3 and 4 (roll 2, double-time,
//! "couldn't make this another way").
//!
//! There is no oscillator. A counter ticks at [`STEP`] counts per 16th, warped
//! so the odd 16ths start late by the swing ([`Grid`]). Kick, snare, hat and
//! bass are each a few shifts, multiplies, XORs and masks of the counts since
//! that voice's last event; the bass note's multiplier tunes all of them.
//! Polymetric ghosts, blips and, in the second half of the loop, a bit-crushed
//! buzz run off the counter itself. Everything is summed, clipped to 8 bits
//! and held for `hold` counts with no anti-alias filter: the folded-back
//! harmonics are the sound. A 12 Hz one-pole high-pass takes out the DC that
//! unsigned bytes carry.
//!
//! What the voice reads from the `ControlTrack`: hits (role, velocity,
//! brightness, time), and the phrase lane's gate events with the pitch curve
//! at each `NoteOn` or `Retrigger` (the bass pluck). Every one of those is
//! carried by the MPE projection, so audio and `.mid` describe the same
//! performance. Tempo, swing, loop length and where the loop starts are
//! static voice parameters, as are the roll's machine settings
//! ([`FormulaParams`]). The voice is a grid machine: an event is placed on the
//! nearest 16th. A pitch is latched at its gate event, and `NoteOff` does
//! nothing: a note rings until the next pluck, as in the sketch.
//!
//! Where it departs from the sketch: a fixed level ([`OUTPUT_GAIN`]) instead
//! of the peak normalisation of the whole render (a voice never sees the
//! whole render), and loops that are not 8 bars
//! have no tail mode (the sketch's piece-only feature); the voice simply runs.
//! The ghosts, blips and buzz belong to no event, so they sound only while the
//! lens keeps the voice active.

mod arrange;
mod grid;
mod lens;
mod terms;

use serde::{Deserialize, Serialize};
use takedown_core::seed::VoiceSeeds;
use takedown_core::time::{RenderPos, SampleRate};
use takedown_render::contract::{
    BackendInfo, BoundKind, BoundTrack, BoundTrigger, Prepared, RenderBackend,
};

pub use arrange::{BassIn, Rel, Variant, arrange, loop_slots, q7, remap};
pub use grid::{Grid, STEP};
pub use lens::{
    Built, Export, ExportHit, ExportPluck, FORMAT, LensError, MIDI_KEYS, MIDI_PPQ, SCHEMA_VERSION,
    build, loop_track, midi_binding, read_export, write_export,
};
use terms::{HitState, NO_NOTE, Pluck, State};

/// The level after the DC blocker. The blocker's output stays within twice
/// its input's range, so the byte stream at half level never passes full
/// scale; the sketch instead scales each whole render to a 0.9 peak, which a
/// voice cannot do.
pub const OUTPUT_GAIN: f64 = 0.5;

/// Control frames the voice may sound after its activity: the longest
/// envelope (the bass at 6,500 counts) is under half a second at any tempo
/// the sketches use.
pub const TAIL_FRAMES: u32 = 100;

/// One roll's machine settings. Field names are the sketch's.
#[derive(Clone, Copy, Debug, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct FormulaParams {
    /// 0 a falling staircase, 1 bit-masked sub-octaves, 2 a counter reset.
    pub kick: u8,
    /// The second half's inharmonic triangle under the staircase kick.
    pub kratio: [i64; 2],
    /// The snare's tuning against the bass note.
    pub sratio: [i64; 2],
    /// Ghost periods in 16ths.
    pub mods: [i64; 2],
    /// The sub-octave kick's fall.
    pub kd: i64,
    /// Shifts in the hat's bit terms.
    pub hatbits: [i64; 2],
    /// The bass's second-half operator ratio.
    pub bassx: i64,
    /// The buzz's level.
    #[serde(rename = "mut")]
    pub mut_: i64,
    /// 0 XORed saws, 1 a pulse, 2 a bit-masked square.
    pub bv: u8,
    /// The bass envelope in counts.
    pub bl: i64,
    /// The stutter's period in counts.
    pub stut: i64,
    /// The staircase kick's multipliers.
    pub steps: [i64; 5],
    /// Counts per staircase step.
    pub seg: i64,
    /// The counter-reset kick's first period.
    pub reset: i64,
    /// Counts each value is held: the output rate is the tick rate over this.
    pub hold: u32,
    /// Low bits the output byte sheds.
    pub outbits: i64,
    /// Envelope lengths scale by this.
    pub tight: f64,
}

impl FormulaParams {
    /// Values for which every formula is defined.
    pub fn check(&self) -> Result<(), LensError> {
        let positive = [
            self.kratio[1],
            self.sratio[1],
            self.mods[0],
            self.mods[1],
            self.bl,
            self.stut,
            self.seg,
            i64::from(self.hold),
        ];
        let ok = positive.iter().all(|&v| v > 0)
            && self.kick <= 2
            && self.bv <= 2
            && (0..8).contains(&self.outbits)
            && (0..=24).contains(&self.hatbits[0])
            && (0..=24).contains(&self.hatbits[1])
            && self.tight > 0.0
            && self.tight.is_finite();
        if ok { Ok(()) } else { Err(LensError::Params) }
    }
}

/// Which of the track's role indices are kick, snare and hat.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Roles {
    pub kick: Option<u8>,
    pub snare: Option<u8>,
    pub hat: Option<u8>,
}

/// The newest event and the one before it. The voice changes state on the
/// slot an event belongs to, so an event that arrives just before its slot
/// leaves the previous one sounding until the slot starts.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Pair<T> {
    cur: Option<T>,
    prev: Option<T>,
}

impl<T> Default for Pair<T> {
    fn default() -> Self {
        Self {
            cur: None,
            prev: None,
        }
    }
}

trait Slotted {
    fn slot(&self) -> i64;
}

impl Slotted for HitState {
    fn slot(&self) -> i64 {
        self.slot
    }
}

impl Slotted for Pluck {
    fn slot(&self) -> i64 {
        self.slot
    }
}

impl<T: Slotted> Pair<T> {
    fn push(&mut self, x: T) {
        self.prev = self.cur.take();
        self.cur = Some(x);
    }

    fn at(&self, slot: i64) -> Option<&T> {
        match &self.cur {
            Some(c) if c.slot() <= slot => Some(c),
            _ => self.prev.as_ref().filter(|p| p.slot() <= slot),
        }
    }
}

/// The formula voice. Construct with [`FormulaVoice::new`], or through the
/// lens ([`build`]).
#[derive(Clone, Debug)]
pub struct FormulaVoice {
    p: FormulaParams,
    grid: Grid,
    roles: Roles,
    dc_block: bool,
    kick: Pair<HitState>,
    snare: Pair<HitState>,
    hat: Pair<HitState>,
    bass: Pair<Pluck>,
    /// One-pole high-pass: `y = b0 x + b1 x[-1] - a1 y[-1]`.
    hp: [f64; 3],
    x1: f64,
    y1: f64,
    /// The last tick computed and its output, before the high-pass.
    cache: Option<(i64, f64)>,
}

impl FormulaVoice {
    /// `dc_block: false` leaves the 8-bit byte stream as it is, at full level
    /// (for checking the port bit for bit).
    pub fn new(p: FormulaParams, grid: Grid, roles: Roles, dc_block: bool) -> Self {
        let mut v = Self {
            p,
            grid,
            roles,
            dc_block,
            kick: Pair::default(),
            snare: Pair::default(),
            hat: Pair::default(),
            bass: Pair::default(),
            hp: [1.0, 0.0, 0.0],
            x1: 0.0,
            y1: 0.0,
            cache: None,
        };
        v.set_rate(48_000);
        v
    }

    fn set_rate(&mut self, hz: u32) {
        self.grid.set_rate(hz);
        // Butterworth, first order, bilinear with prewarping, at 12 Hz.
        let k = (std::f64::consts::PI * 12.0 / f64::from(hz)).tan();
        let b0 = 1.0 / (1.0 + k);
        self.hp = [b0, -b0, (k - 1.0) / (k + 1.0)];
    }

    pub fn params(&self) -> &FormulaParams {
        &self.p
    }

    pub fn grid(&self) -> &Grid {
        &self.grid
    }

    fn apply(&mut self, track: &BoundTrack, trig: &BoundTrigger) {
        let slot = self.grid.slot_of(trig.at.0);
        match trig.kind {
            BoundKind::Hit {
                role, vel, bright, ..
            } => {
                let h = HitState::new(
                    slot,
                    f64::from(vel.get()) / 127.0,
                    f64::from(bright.get()) / 127.0,
                );
                let r = Some(role);
                if r == self.roles.kick {
                    self.kick.push(h);
                } else if r == self.roles.snare {
                    self.snare.push(h);
                } else if r == self.roles.hat {
                    self.hat.push(h);
                }
            }
            BoundKind::NoteOn { .. } | BoundKind::Retrigger { .. } => {
                let midi = track
                    .cursor(trig.at)
                    .map_or(NO_NOTE, |c| f64::from(c.get().pitch_st).round() as i64);
                self.bass.push(Pluck::new(slot, midi, self.grid.r()));
            }
            BoundKind::NoteOff => {}
        }
        self.cache = None;
    }

    fn value(&mut self, n: u64) -> f64 {
        let k = self.grid.held_tick(n);
        if let Some((ck, x)) = self.cache
            && ck == k
        {
            return x;
        }
        let raw = self.grid.raw(k);
        let slot = raw >> 11;
        let pluck = self.bass.at(slot);
        let (m, m2) = pluck.map_or_else(
            || {
                let r = self.grid.r();
                (terms::mult(NO_NOTE, r, 0), terms::mult(NO_NOTE, r, 2))
            },
            |b| (b.m, b.m2),
        );
        let st = State {
            kick: self.kick.at(slot),
            snare: self.snare.at(slot),
            hat: self.hat.at(slot),
            pluck,
            m,
            m2,
        };
        let x = (terms::byte(raw, self.grid.slots(), &st, &self.p) - 128) as f64 / 128.0;
        self.cache = Some((k, x));
        x
    }
}

impl RenderBackend for FormulaVoice {
    fn info(&self) -> BackendInfo {
        BackendInfo {
            id: "formula",
            version: 1,
            realtime_capable: true,
            tail_frames: TAIL_FRAMES,
            cell: 0,
            slice_max_ms: 0,
        }
    }

    fn prepare(&mut self, rate: SampleRate, _max_block: usize) -> Prepared {
        self.set_rate(rate.hz());
        Prepared { latency: 0 }
    }

    /// The state at `at` is rebuilt from the track's events before it, so it
    /// is a pure function of `(track, at)`.
    fn reset(&mut self, track: &BoundTrack, _seeds: VoiceSeeds, at: RenderPos) {
        self.kick = Pair::default();
        self.snare = Pair::default();
        self.hat = Pair::default();
        self.bass = Pair::default();
        self.x1 = 0.0;
        self.y1 = 0.0;
        self.cache = None;
        for trig in track.triggers().iter().take_while(|t| t.at < at) {
            self.apply(track, trig);
        }
    }

    fn trigger(&mut self, track: &BoundTrack, trig: &BoundTrigger) {
        self.apply(track, trig);
    }

    fn run(&mut self, track: &BoundTrack, start: RenderPos, out: &mut [f32]) {
        // Silent outside the activity the lens gave (law 6), though the
        // counter's own terms would run on.
        let quiet_from = track
            .segments()
            .get(track.segment_at(start))
            .map_or(0, |s| s.quiet_from.0);
        let [b0, b1, a1] = self.hp;
        for (i, o) in out.iter_mut().enumerate() {
            let n = start.0 + i as u64;
            if n >= quiet_from {
                *o = 0.0;
                continue;
            }
            let x = self.value(n);
            let y = if self.dc_block {
                let y = b0 * x + b1 * self.x1 - a1 * self.y1;
                self.x1 = x;
                self.y1 = y;
                y * OUTPUT_GAIN
            } else {
                x
            };
            *o = y as f32;
        }
    }
}
