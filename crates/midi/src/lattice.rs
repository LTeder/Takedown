//! The values a MPE file can carry (the wire table of core-types §2.9), as
//! pure functions shared by `quantise`, `encode` and `decode` so all three
//! agree bit for bit.
//!
//! A frame's six curve values travel as [`Vals`]: pitch, amp, bright, breath,
//! vowel x, vowel y. On the wire they are one 14-bit bend, a pressure byte
//! and four CC bytes ([`Wire`]).

use takedown_core::control::{AMP_FLOOR_DB, Curve};

pub(crate) type Vals = [f32; 6];
pub(crate) type Wire = [u16; 6];

/// What a frame holds with nothing to say: middle C, silence, centred.
pub(crate) const REST: Vals = [60.0, AMP_FLOOR_DB, 0.0, 0.0, 0.0, 0.0];
/// The bend value with no bend.
pub(crate) const BEND_CENTRE: i64 = 8192;
/// The default wire values when a file never set a controller.
pub(crate) const WIRE_DEFAULT: Wire = [8192, 0, 0, 0, 64, 64];

/// `key + j * range / 8192` semitones. Exact in f32: the product is below
/// 2^20, the divisor a power of two, and the sum needs 21 bits.
pub(crate) fn pitch_of_j(j: i64, key: u8, range: u8) -> f32 {
    f32::from(key) + (j as f32 * f32::from(range)) / 8192.0
}

fn floor_div(n: i64, d: i64) -> i64 {
    n.div_euclid(d)
}

/// The bends whose pitch stays inside the curve range, as inclusive bounds
/// on `j` (the lattice is cut where the type's range ends).
pub(crate) fn j_bounds(key: u8, range: u8) -> (i64, i64) {
    let (key, range) = (i64::from(key), i64::from(range));
    let (lo_p, hi_p) = Curve::PitchSt.range();
    let (lo_p, hi_p) = (lo_p as i64, hi_p as i64);
    let lo = -floor_div((lo_p - key) * -8192, range);
    let hi = floor_div((hi_p - key) * 8192, range);
    (lo.max(-BEND_CENTRE), hi.min(BEND_CENTRE - 1))
}

fn semitone(p: f32) -> i32 {
    p.round() as i32
}

/// The lattice point nearest `p` that keeps `p`'s rounded semitone (so the
/// note's key, a median of rounded values, survives quantising), cut to the
/// bend range; the flag says `p` was beyond it.
pub(crate) fn snap_pitch(p: f32, key: u8, range: u8) -> (i64, bool) {
    let (lo, hi) = j_bounds(key, range);
    let x = (f64::from(p) - f64::from(key)) * 8192.0 / f64::from(range);
    let near = x.round() as i64;
    let mut j = near.clamp(lo, hi);
    let clamped = near != j;
    let value = |j| pitch_of_j(j, key, range);
    if semitone(value(j)) != semitone(p) {
        let k = if value(j) > p { j - 1 } else { j + 1 };
        if (lo..=hi).contains(&k) && semitone(value(k)) == semitone(p) {
            j = k;
        }
    }
    (j, clamped)
}

/// Channel pressure `p` is `-63.5 + 0.5 p` dB.
pub(crate) fn amp_of_pressure(p: u8) -> f32 {
    -63.5 + 0.5 * f32::from(p)
}

pub(crate) fn pressure_of_amp(db: f32) -> (u8, bool) {
    let x = ((db + 63.5) * 2.0).round();
    (x.clamp(0.0, 127.0) as u8, !(0.0..=127.0).contains(&x))
}

/// CC `q` is `q / 127`.
pub(crate) fn unit_of_q(q: u8) -> f32 {
    f32::from(q) / 127.0
}

pub(crate) fn q_of_unit(v: f32) -> u8 {
    (v * 127.0).round().clamp(0.0, 127.0) as u8
}

/// CC `q` is `(q - 64) / 64`; +1 is one step beyond the top.
pub(crate) fn vowel_of_q(q: u8) -> f32 {
    (f32::from(q) - 64.0) / 64.0
}

pub(crate) fn q_of_vowel(v: f32) -> (u8, bool) {
    let x = (v * 64.0 + 64.0).round();
    (x.clamp(0.0, 127.0) as u8, x > 127.0)
}

/// The wire values nearest `v` for a note on `key`, and whether any was out
/// of reach (pitch beyond the bend range, amp outside the pressure range,
/// vowel at the top).
pub(crate) fn wire_of_vals(v: &Vals, key: u8, range: u8) -> (Wire, bool) {
    let (j, c0) = snap_pitch(v[0], key, range);
    let (p, c1) = pressure_of_amp(v[1]);
    let (vx, c2) = q_of_vowel(v[4]);
    let (vy, c3) = q_of_vowel(v[5]);
    let w = [
        (j + BEND_CENTRE) as u16,
        u16::from(p),
        u16::from(q_of_unit(v[2])),
        u16::from(q_of_unit(v[3])),
        u16::from(vx),
        u16::from(vy),
    ];
    (w, c0 || c1 || c2 || c3)
}

/// The inverse: every wire value reads as exactly one curve value, with the
/// bend cut to the pitch range.
pub(crate) fn vals_of_wire(w: &Wire, key: u8, range: u8) -> Vals {
    let (lo, hi) = j_bounds(key, range);
    let j = (i64::from(w[0]) - BEND_CENTRE).clamp(lo, hi);
    [
        pitch_of_j(j, key, range),
        amp_of_pressure(w[1] as u8),
        unit_of_q(w[2] as u8),
        unit_of_q(w[3] as u8),
        vowel_of_q(w[4] as u8),
        vowel_of_q(w[5] as u8),
    ]
}

/// The lattice value of `v` and whether it was clamped.
pub(crate) fn lattice(v: &Vals, key: u8, range: u8) -> (Vals, bool) {
    let (w, clamped) = wire_of_vals(v, key, range);
    (vals_of_wire(&w, key, range), clamped)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bounds_keep_pitch_in_range() {
        for key in [0u8, 1, 60, 126, 127] {
            for range in [1u8, 2, 48, 96, 127] {
                let (lo, hi) = j_bounds(key, range);
                assert!(pitch_of_j(lo, key, range) >= -64.0);
                assert!(pitch_of_j(hi, key, range) <= 192.0);
                assert!(lo >= -8192 && hi <= 8191 && lo <= 0 && 0 <= hi);
            }
        }
    }

    #[test]
    fn a_lattice_value_is_its_own_lattice_value() {
        for (p, key, range) in [
            (60.3_f32, 60u8, 48u8),
            (45.0, 45, 2),
            (130.0, 127, 1),
            (-5.0, 0, 96),
        ] {
            let (j, _) = snap_pitch(p, key, range);
            let v = pitch_of_j(j, key, range);
            assert_eq!(snap_pitch(v, key, range).0, j);
        }
    }

    #[test]
    fn snapping_keeps_the_rounded_semitone() {
        // 60.4999 sits between two lattice points that straddle the edge.
        let p = 60.499_9_f32;
        let (j, _) = snap_pitch(p, 60, 96);
        assert_eq!(pitch_of_j(j, 60, 96).round(), 60.0);
    }
}
