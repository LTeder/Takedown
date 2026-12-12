//! The formulas: every voice is a few shifts, multiplies, XORs and masks of
//! a counter or of the counts since the voice's last event. Ported term for
//! term from `research/sketches/palettes/formula.py`; Python's `//` and `%` on
//! non-negative values are Rust's `/` and `%`, and where a value can be
//! negative the port says `div_euclid`.

use super::FormulaParams;
use super::grid::STEP;

/// Phase bits: a term's saw has period `2^P` in phase units.
const P: i64 = 16;

/// The pitch the voice tunes to before any pluck: A2.
pub(crate) const NO_NOTE: i64 = 45;

/// One drum event as the formulas read it: the slot it started on, and the
/// integer quantities the sketch derives from its velocity and brightness.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct HitState {
    pub slot: i64,
    amp: i64,
    b6: i64,
    b12: i64,
    b24: i64,
    bright: bool,
}

impl HitState {
    /// `vel` and `bright` in [0, 1], as the sketch holds them.
    pub fn new(slot: i64, vel: f64, bright: f64) -> Self {
        Self {
            slot,
            amp: 2 + (vel * 6.0) as i64,
            b6: (bright * 6.0) as i64,
            b12: (bright * 12.0) as i64,
            b24: (bright * 24.0) as i64,
            bright: bright > 0.5,
        }
    }
}

/// The sketch's polymetric ghost snare: velocity 0.3, brightness 0.9.
fn ghost_snare() -> HitState {
    HitState::new(0, 0.3, 0.9)
}

/// The sketch's hat ratchet: velocity 0.2, brightness 0.5.
fn ghost_hat() -> HitState {
    HitState::new(0, 0.2, 0.5)
}

/// One bass pluck: the slot, the MIDI note and its two multipliers.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Pluck {
    pub slot: i64,
    pub m: i64,
    pub m2: i64,
}

impl Pluck {
    pub fn new(slot: i64, midi: i64, r: f64) -> Self {
        Self {
            slot,
            m: mult(midi, r, 0),
            m2: mult(midi, r, 2),
        }
    }
}

/// Phase increment per tick that puts a `2^P`-period saw on a MIDI note,
/// `octave` octaves up. Rounds half to even, as numpy does.
pub(crate) fn mult(midi: i64, r: f64, octave: u32) -> i64 {
    let f = 440.0 * 2f64.powf((midi - 69) as f64 / 12.0) * f64::from(1u32 << octave);
    (f * (1i64 << P) as f64 / r).round_ties_even() as i64
}

fn tri(ph: i64) -> i64 {
    let w = (ph >> (P - 8)) & 255;
    (w - 128).abs() * 2 - 128
}

fn saw(ph: i64) -> i64 {
    ((ph >> (P - 8)) & 255) - 128
}

fn env(age: i64, l: i64) -> i64 {
    let e = (l - age).max(0);
    e * e * 256 / (l * l)
}

/// Drops the low `bits` bits, rounding: the byte loses resolution.
fn shed(w: i64, bits: i64) -> i64 {
    let h = (1i64 << bits) >> 1;
    ((w + h) >> bits) << bits
}

fn length(base: i64, tight: f64) -> i64 {
    (base as f64 * tight) as i64
}

/// Three formula-native kicks; `q` is the quarter of the loop the hit
/// started in (the second half swaps operators).
fn kick(age: i64, h: &HitState, m: i64, q: i64, p: &FormulaParams) -> i64 {
    let l = length(2700, p.tight);
    if age >= l {
        return 0;
    }
    let mk = m / 2;
    let w = match p.kick {
        0 => {
            // A staircase: the multiplier falls in integer steps.
            let d = p.seg;
            let sg = (age / d).min(4) as usize;
            let cum: i64 = p.steps[..sg].iter().map(|s| s * d).sum();
            let ph = mk * (cum + p.steps[sg] * (age - sg as i64 * d));
            let sub = tri(ph >> 1) >> 3;
            let w = shed(tri(ph) + sub, (1 + age / 450).min(6));
            let w2 = (saw(ph) ^ (tri(ph * p.kratio[0] / p.kratio[1]) >> 1)) & 255;
            let w2 = shed(if w2 > 127 { w2 - 256 } else { w2 }, (2 + age / 300).min(6));
            if q < 2 { w } else { w2 }
        }
        1 => {
            // Bit-masked sub-octaves: each octave down knocks bits out.
            let en = (l - age).max(0);
            let ph = age * mk * 3 - ((en * en * ((p.kd * (2 + h.b6)) >> 2)) >> 6);
            let a = saw(ph) & 255;
            let b = saw(ph >> 1) & 255;
            let c = saw(ph >> 2) & 255;
            let w = if q < 2 {
                (((a & (b | 0x40)) ^ (c & 0x30)) & 255) - 64
            } else {
                ((a ^ b) & (c | 0x80)) - 100
            };
            shed(w, (2 + age / 700).min(5))
        }
        _ => {
            // Counter reset: each ramp an integer count longer than the last.
            let p0 = (p.reset - h.b24 + (age >> 4) + (mk & 7)).max(1);
            let x = (age % p0) * 256 / p0;
            let w = if q < 2 {
                (x - 128).abs() * 2 - 128
            } else {
                ((x * 3) & 255) - 128
            };
            shed(w ^ (((age / p0) & 3) * 8), (1 + age / 600).min(5))
        }
    };
    (w * env(age, l) * h.amp) >> 11
}

fn snare(age: i64, h: &HitState, m: i64, q: i64, p: &FormulaParams) -> i64 {
    let l = length(3600, p.tight);
    if age >= l {
        return 0;
    }
    let x = age;
    let rate = 1 + h.b12;
    let (ra, rb) = (p.sratio[0], p.sratio[1]);
    let w = if q < 2 {
        let c = (x * x * rate) >> 9;
        let d = (x * (m * ra / rb / 3 + 1)) >> (P - 8);
        let w1 = ((c ^ d) & 255) - 128;
        w1 ^ (((x * (x >> 4)) >> 6) & 31)
    } else {
        // The chirp runs backwards and lower; a tuned square replaces the rasp.
        let c2 = (x * x * (rate + 3)) >> 12;
        let d2 = (x * (m * ra / rb / 6 + 1)) >> (P - 8);
        let w2 = (((c2 | d2) & 255) ^ (((x * 5) >> 3) & 255)) - 128;
        (w2 & !7) | ((x >> 5) & 7)
    };
    (w * env(age, l) * h.amp) >> 11
}

fn hat(age: i64, h: &HitState, m: i64, q: i64, p: &FormulaParams) -> i64 {
    let l = length(if q < 2 { 1800 } else { 3400 }, p.tight);
    if age >= l {
        return 0;
    }
    let (k1, k2) = (p.hatbits[0], p.hatbits[1]);
    let x = age;
    let w = if q < 2 {
        let w1 = (((x * (0x5A5B + 16 * (m & 15))) >> 8) ^ ((x * x) >> (k1 + 2))) & 128;
        let w2 = (((x * 0x3335) >> 9) ^ (x >> k2)) & 64;
        let w3 = if h.bright {
            (((x * 0x7777) >> 7) ^ (x >> 1)) & 32
        } else {
            0
        };
        w1 + w2 + w3 - if h.bright { 112 } else { 96 }
    } else {
        // Longer, with the bits moved down: a darker, hissing hat.
        let w1 = (((x * 0x1D1D) >> 8) ^ ((x * x) >> (k1 + 5))) & 64;
        let w2 = (((x * 0x0A0B) >> 8) ^ (x >> (k2 + 1))) & 32;
        w1 + w2 - 48 + ((x >> 6) & 7)
    };
    (w * env(age, l) * (1 + h.amp / 2)) >> 11
}

/// The phase is the age of the note, so a note over the loop seam stays
/// continuous.
fn bass(age: i64, m: i64, q: i64, p: &FormulaParams) -> i64 {
    if age >= p.bl {
        return 0;
    }
    let ph = age * m;
    let (w1, w2) = match p.bv {
        1 => (
            // A pulse whose width is another saw.
            if ((ph >> (P - 8)) & 255) > (((ph * 7) >> (P - 3)) & 255) + 40 {
                0xE0
            } else {
                0x18
            },
            ((ph >> (P - 8)) & ((ph * 3) >> (P - 8))) & 0xF0,
        ),
        2 => {
            // A bit-masked square stepped by the counter's age.
            let a = (ph >> (P - 8)) & 255;
            let b = (ph >> (P - 7)) & 255;
            (
                (((a & b) | 0x30) & 0xE0) | ((age >> 7) & 0x10),
                (a ^ (b >> 1) ^ (((ph * 5) >> (P - 4)) & 64)) & 0xF0,
            )
        }
        _ => (
            (((ph >> (P - 8)) & 255) ^ (((ph * 3) >> (P - 6)) & 255)) & 0xF8,
            ((((ph >> (P - 8)) & (ph >> (P - 7))) & 255) ^ (((ph * p.bassx) >> (P - 5)) & 0x60))
                & 0xFC,
        ),
    };
    let w = if q < 2 { w1 } else { w2 } - 128;
    (w * env(age, p.bl) * 2) >> 11
}

/// What the formulas read at one tick: the voice's current events.
pub(crate) struct State<'a> {
    pub kick: Option<&'a HitState>,
    pub snare: Option<&'a HitState>,
    pub hat: Option<&'a HitState>,
    pub pluck: Option<&'a Pluck>,
    /// The note the drums tune to (the current pluck's, or [`NO_NOTE`]).
    pub m: i64,
    pub m2: i64,
}

/// The output byte (silence is 128) at the counter value `raw`: everything
/// summed, clipped to 8 bits, optionally shedding bits.
pub(crate) fn byte(raw: i64, slots: i64, st: &State<'_>, p: &FormulaParams) -> i64 {
    let slot = raw >> 11;
    let t = raw.rem_euclid(slots * STEP);
    let s = t >> 11;
    let u = t & (STEP - 1);
    let q = s * 4 / slots;
    let quarter = |start: i64| start.rem_euclid(slots) * 4 / slots;
    // Last half bar: snare and hat counters stutter on a 32nd.
    let u_s = if s >= slots - 8 && (s & 1) == 1 {
        u % p.stut
    } else {
        u
    };
    let mut out = 0i64;
    if let Some(h) = st.kick {
        out += kick((slot - h.slot) * STEP + u, h, st.m, quarter(h.slot), p);
    }
    if let Some(h) = st.snare {
        out += snare((slot - h.slot) * STEP + u_s, h, st.m, quarter(h.slot), p);
    }
    if let Some(h) = st.hat {
        out += hat((slot - h.slot) * STEP + u_s, h, st.m, quarter(h.slot), p);
    }
    if let Some(b) = st.pluck {
        out += bass((slot - b.slot) * STEP + u, b.m, quarter(b.slot), p);
    }
    // Polymetric ghosts: a snare rasp on the odd 32nd every m5-th 16th, hat
    // ratchets on 64ths.
    let (m5, m3) = (p.mods[0], p.mods[1]);
    if s % m5 == 0 && u >= 1024 && ((s >> 2) & 1) == (q & 1) {
        out += snare(u - 1024, &ghost_snare(), st.m, q, p).div_euclid(3);
    }
    if s % m3 == 1 && ((s >> 3) & 1) == 1 && q >= 1 {
        out += hat((u & 511) * 2, &ghost_hat(), st.m, q, p).div_euclid(2);
    }
    // A bass-octave blip every m5-th 16th, every m3-th in the second half.
    if s % (if q < 2 { m5 } else { m3 }) == 0 && u < 1024 {
        let blip = (tri(t * st.m2) * env(u, 1024)) >> 11;
        out += (blip * 5).div_euclid(2);
    }
    // Second half: a bit-crushed buzz gated on 64ths.
    if q >= 2 {
        let dr = (((t * (((t >> 12) & 7) | 9)) >> 2) & 63) ^ ((t >> 1) & 15);
        let gate = (t >> 7) & 1;
        out += ((shed(dr, 2) - 32) * gate * p.mut_).div_euclid(2);
    }
    if p.outbits != 0 {
        out = shed(out.clamp(-128, 127), p.outbits);
    }
    out.clamp(-128, 127) + 128
}
