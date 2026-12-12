//! The take's noise floor: the level its quietest stretches sit at.
//!
//! A take recorded on a laptop in a room never reaches silence; between hits it
//! sits on room tone, fans and mic hiss. Level above that floor is what makes a
//! sound a sound, whatever the input gain. The floor is the
//! [`FLOOR_PERCENTILE`]th percentile of frame loudness over the take, ignoring
//! frames at the analyser's silence floor (digital silence, padding), so
//! scaling a take by any gain moves the floor by exactly that gain.
//!
//! It is a function of the stored loudness column, so the lens can compute it
//! from saved evidence; [`crate::Analysis::noise_floor_db`] holds it for the
//! take just analysed. Thresholds on level above the floor are lens work.

use crate::timbre::LOUDNESS_FLOOR_DB;

/// Which percentile of frame loudness is the floor. Beatbox takes are mostly
/// gaps between hits, so the quietest tenth is room tone; in a take with no
/// gaps it is the quietest stretch of sound, still a fair floor for "level
/// above". The research lens has used the same percentile since round 1.
pub const FLOOR_PERCENTILE: f64 = 10.0;

/// The take's noise floor in dB A-weighted, from its per-frame loudness
/// (the `LoudnessDbA` column). Frames at or below the analyser's silence
/// floor and non-finite values are ignored; a take with no other frames has
/// the silence floor itself.
pub fn noise_floor_db(loudness_db: &[f32]) -> f32 {
    let mut heard: Vec<f32> = loudness_db
        .iter()
        .copied()
        .filter(|v| v.is_finite() && *v > LOUDNESS_FLOOR_DB)
        .collect();
    if heard.is_empty() {
        LOUDNESS_FLOOR_DB
    } else {
        percentile(&mut heard, FLOOR_PERCENTILE)
    }
}

/// The `p`th percentile (0 to 100) of `values` by nearest rank, reordering
/// them. Nearest rank keeps the result one of the inputs, so scaling every
/// input scales the result exactly. `values` must be non-empty and finite.
pub(crate) fn percentile(values: &mut [f32], p: f64) -> f32 {
    let i = ((values.len() - 1) as f64 * p / 100.0).round() as usize;
    *values.select_nth_unstable_by(i, f32::total_cmp).1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[allow(clippy::float_cmp)] // the floor is one of the inputs
    fn floor_is_the_tenth_percentile_of_heard_frames() {
        // Ten frames of digital silence are ignored; of the 21 heard frames
        // (-80, -78, ..., -40) the tenth percentile is the third, -76.
        let mut l: Vec<f32> = vec![LOUDNESS_FLOOR_DB; 10];
        l.extend((0..21).map(|i| -40.0 - 2.0 * i as f32));
        assert_eq!(noise_floor_db(&l), -76.0);
    }

    #[test]
    #[allow(clippy::float_cmp)]
    fn floor_moves_exactly_with_gain() {
        let l: Vec<f32> = (0..500).map(|i| -70.0 + (i % 37) as f32 * 1.3).collect();
        let quieter: Vec<f32> = l.iter().map(|v| v - 20.0).collect();
        assert_eq!(noise_floor_db(&quieter), noise_floor_db(&l) - 20.0);
    }

    #[test]
    #[allow(clippy::float_cmp)]
    fn silent_or_empty_take_has_the_silence_floor() {
        assert_eq!(noise_floor_db(&[]), LOUDNESS_FLOOR_DB);
        assert_eq!(noise_floor_db(&[LOUDNESS_FLOOR_DB; 4]), LOUDNESS_FLOOR_DB);
        assert_eq!(noise_floor_db(&[f32::NAN, -50.0]), -50.0);
    }
}
