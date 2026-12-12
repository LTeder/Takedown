//! The formula voice's clock: a counter at [`STEP`] counts per 16th, warped
//! so the odd 16ths start late by the swing, as a pure function of the
//! absolute output sample.
//!
//! Every float operation is the sketch's, in the sketch's order
//! (`research/sketches/palettes/formula.py`, `render_loop`), so the integer
//! counter comes out identical.

/// Counts per 16th: bit 11 of the counter flips every 16th.
pub const STEP: i64 = 2048;

/// Tempo, swing and where the loop starts: static voice parameters.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Grid {
    /// Counter ticks per second (`STEP / sixteenth`).
    r: f64,
    /// Seconds per 16th.
    sixteenth: f64,
    /// How late the odd 16ths start, in 16ths, within [0, 0.5].
    swing: f64,
    /// Output samples per second.
    sr: f64,
    /// Each counter value is held for this many counts (at least 1).
    hold: i64,
    /// 16ths in the loop, a multiple of 32.
    slots: i64,
    /// The output sample where slot 0 of the loop starts.
    origin: u64,
}

impl Grid {
    pub fn new(r: f64, sixteenth: f64, swing: f64, slots: u32, hold: u32, origin: u64) -> Self {
        Self {
            r,
            sixteenth,
            swing: swing.clamp(0.0, 0.5),
            sr: 48_000.0,
            hold: i64::from(hold.max(1)),
            slots: i64::from(slots),
            origin,
        }
    }

    pub(crate) fn set_rate(&mut self, hz: u32) {
        self.sr = f64::from(hz);
    }

    pub fn r(&self) -> f64 {
        self.r
    }

    pub fn slots(&self) -> i64 {
        self.slots
    }

    pub fn origin(&self) -> u64 {
        self.origin
    }

    /// Output samples from the loop's start; negative before it.
    fn offset(&self, n: u64) -> f64 {
        (n as i64 - self.origin as i64) as f64
    }

    /// The counter tick that sounds at output sample `n`: held for `hold`
    /// counts, with the images left in (no anti-alias filter).
    pub fn held_tick(&self, n: u64) -> i64 {
        let k = (self.offset(n) * self.r / self.sr / self.hold as f64).floor() as i64;
        k * self.hold
    }

    /// The tick at output sample `n`, not held.
    pub fn tick(&self, n: u64) -> i64 {
        (self.offset(n) * self.r / self.sr).floor() as i64
    }

    /// The warped counter at tick `k`, unwrapped: slot `raw >> 11`, count
    /// within the slot `raw & (STEP - 1)`.
    pub fn raw(&self, k: i64) -> i64 {
        let sw = self.swing;
        let x = k as f64 / self.r / self.sixteenth;
        let e = (x / 2.0).floor();
        let u2 = x - 2.0 * e;
        let pp = if u2 < 1.0 + sw {
            u2 / (1.0 + sw)
        } else {
            1.0 + (u2 - 1.0 - sw) / (1.0 - sw)
        };
        ((2.0 * e + pp) * STEP as f64).floor() as i64
    }

    /// The slot an event at output sample `at` belongs to: the nearest slot
    /// start. The voice is a grid machine, so an event between slots is
    /// quantised.
    pub fn slot_of(&self, at: u64) -> i64 {
        (self.raw(self.tick(at)) + STEP / 2) >> 11
    }

    /// Seconds from the loop's start to the start of absolute slot `slot`
    /// (negative before it).
    pub fn slot_seconds(&self, slot: i64) -> f64 {
        let e = slot.div_euclid(2);
        let odd = slot.rem_euclid(2);
        ((2 * e) as f64 + odd as f64 * (1.0 + self.swing)) * self.sixteenth
    }
}
