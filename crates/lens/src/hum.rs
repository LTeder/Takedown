//! Hum notes, the key they sit in, and snapping a pitch to that key.
//!
//! Ported from `research/sketches/loop.py` (`hum_notes`, `best_key`, `snap`).
//! The take's hum is the stretch of 10 s with the most pitched sound; within
//! it each run of the eager tonal mask is cut where the median-filtered pitch
//! moves by more than 0.8 semitones and stays there for 80 ms, and every cut
//! piece of 80 ms or more is a note. The key is the one of 24 whose
//! Krumhansl-Kessler profile correlates best with the notes' pitch classes,
//! weighted by duration.
//!
//! Rounding is half to even throughout, as Python's and numpy's.

use std::fmt;

use crate::events::runs_of;
use crate::stats::median;
use crate::{FRAME_HZ, Frames};

/// The hum window, in frames: 10 s.
const WINDOW: usize = 10 * 200;
/// scipy's `medfilt` kernel over the pitch track.
const MEDFILT: usize = 11;
/// A cut piece shorter than this many frames (80 ms) is not a note.
const MIN_NOTE: usize = 16;
/// A pitch this far (semitones) from the note's reference starts a new note.
const CUT_ST: f64 = 0.8;

/// One sung note: seconds from the take's start, MIDI pitch as a float (the
/// median of the filtered pitch track), and brightness 0 to 1.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct HumNote {
    pub start_s: f64,
    pub end_s: f64,
    pub midi: f64,
    pub brt: f64,
}

/// `scipy.signal.medfilt(x, 11)`: the median of the 11 values around each
/// sample, with zeros beyond both ends.
fn medfilt(x: &[f64]) -> Vec<f64> {
    let half = MEDFILT / 2;
    (0..x.len())
        .map(|i| {
            let mut w = [0.0; MEDFILT];
            for (j, v) in w.iter_mut().enumerate() {
                // x[i + j - half], zero when that is off either end
                *v = (i + j)
                    .checked_sub(half)
                    .and_then(|k| x.get(k))
                    .copied()
                    .unwrap_or(0.0);
            }
            w.sort_by(f64::total_cmp);
            w[half]
        })
        .collect()
}

/// The hum notes of a take, from its frames and the eager tonal mask.
///
/// Python (`loop.hum_notes`):
/// ```text
/// w = 2000; a = 0 if n <= w else argmax(window sums of tonal, w frames)  # first maximum
/// b = min(n, a + w)
/// st = medfilt(69 + 12 * log2(clip(f0_hz, 20, None) / 440), 11)         # zero-padded
/// for (s, e) in runs_of(tonal[a:b]) (shifted by a):
///     cut = [s]; ref = st[s]
///     for k in s..e:
///         if |st[k] - ref| > 0.8 and k + 16 <= e and all |st[k..k+16] - st[k]| < 0.8:
///             cut.append(k); ref = st[k]
///     cut.append(e)
///     for (p, q) in pairs of cut with q - p >= 16:
///         c = centroid_harm[p..q] where finite and > 0
///         brt = clip((log2(median(c)) - 1) / 3, 0, 1) if c else 0.5
///         notes.append((p / 200, q / 200, median(st[p..q]), brt))
/// ```
pub fn hum_notes(frames: &Frames, tonal: &[bool]) -> Vec<HumNote> {
    let n = frames.f0_hz.len();
    debug_assert_eq!(tonal.len(), n);
    debug_assert_eq!(frames.centroid_harm.len(), n);
    let a = window_start(&tonal[..n.min(tonal.len())]);
    let b = n.min(a + WINDOW);
    let st = medfilt(
        &frames
            .f0_hz
            .iter()
            .map(|&f| 69.0 + 12.0 * (f.max(20.0) / 440.0).log2())
            .collect::<Vec<_>>(),
    );
    let ch = &frames.centroid_harm;
    let mut notes = Vec::new();
    for (s, e) in runs_of(&tonal[a..b]) {
        let (s, e) = (s + a, e + a);
        let mut cut = vec![s];
        let mut reference = st[s];
        for k in s..e {
            if (st[k] - reference).abs() > CUT_ST
                && k + MIN_NOTE <= e
                && st[k..k + MIN_NOTE]
                    .iter()
                    .all(|&v| (v - st[k]).abs() < CUT_ST)
            {
                cut.push(k);
                reference = st[k];
            }
        }
        cut.push(e);
        for w in cut.windows(2) {
            let (p, q) = (w[0], w[1]);
            if q - p >= MIN_NOTE {
                let c: Vec<f64> = ch[p..q]
                    .iter()
                    .copied()
                    .filter(|v| v.is_finite() && *v > 0.0)
                    .collect();
                let brt = if c.is_empty() {
                    0.5
                } else {
                    ((median(&c).log2() - 1.0) / 3.0).clamp(0.0, 1.0)
                };
                notes.push(HumNote {
                    start_s: p as f64 / FRAME_HZ,
                    end_s: q as f64 / FRAME_HZ,
                    midi: median(&st[p..q]),
                    brt,
                });
            }
        }
    }
    notes
}

/// The first frame of the 10 s window holding the most tonal frames (the
/// first such window on a tie); 0 when the take is no longer than that.
fn window_start(tonal: &[bool]) -> usize {
    let n = tonal.len();
    if n <= WINDOW {
        return 0;
    }
    let mut prefix = Vec::with_capacity(n + 1);
    prefix.push(0usize);
    for &t in tonal {
        prefix.push(prefix[prefix.len() - 1] + usize::from(t));
    }
    let mut best = (0, 0);
    for i in 0..=n - WINDOW {
        let sum = prefix[i + WINDOW] - prefix[i];
        if sum > best.1 {
            best = (i, sum);
        }
    }
    best.0
}

/// A key: the tonic as a pitch class (0 is C) and the mode.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Key {
    pub root: u8,
    pub minor: bool,
}

const KRUMHANSL_MAJOR: [f64; 12] = [
    6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88,
];
const KRUMHANSL_MINOR: [f64; 12] = [
    6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17,
];
const MAJOR: [i32; 7] = [0, 2, 4, 5, 7, 9, 11];
const MINOR: [i32; 7] = [0, 2, 3, 5, 7, 8, 10];
const NAMES: [&str; 12] = [
    "C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B",
];

impl Key {
    /// The scale's degrees in semitones above the root.
    pub fn scale(self) -> [i32; 7] {
        if self.minor { MINOR } else { MAJOR }
    }
}

impl fmt::Display for Key {
    /// "A minor", "Eb major": the sketch's names.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "{} {}",
            NAMES[usize::from(self.root) % 12],
            if self.minor { "minor" } else { "major" }
        )
    }
}

/// Sum with numpy's pairwise summation, so sums that decide a rounding match
/// to the last bit: blocks of 8 interleaved accumulators up to 128 values,
/// halves above that.
pub(crate) fn numpy_sum(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut r = 0.0;
        for &v in a {
            r += v;
        }
        return r;
    }
    if n <= 128 {
        let mut r = [a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]];
        let full = n - n % 8;
        for chunk in a[8..full].as_chunks::<8>().0 {
            for (acc, &v) in r.iter_mut().zip(chunk) {
                *acc += v;
            }
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for &v in &a[full..] {
            res += v;
        }
        return res;
    }
    let mut half = n / 2;
    half -= half % 8;
    numpy_sum(&a[..half]) + numpy_sum(&a[half..])
}

/// `numpy.corrcoef(x, y)[0, 1]` for 12 values: NaN when either is exactly
/// constant. numpy's covariance goes through a BLAS dot, so the result can
/// differ from it in the last bits (8.9e-16 at most over 20,000 random
/// histograms); only a near-tie between two keys could notice.
fn corrcoef(x: &[f64; 12], y: &[f64; 12]) -> f64 {
    let (mx, my) = (numpy_sum(x) / 12.0, numpy_sum(y) / 12.0);
    let (mut sxx, mut syy, mut sxy) = (0.0, 0.0, 0.0);
    for (&a, &b) in x.iter().zip(y) {
        let (da, db) = (a - mx, b - my);
        sxx += da * da;
        syy += db * db;
        sxy += da * db;
    }
    // numpy divides each covariance by n - 1, then by both deviations in turn.
    let (sx, sy) = ((sxx / 11.0).sqrt(), (syy / 11.0).sqrt());
    (sxy / 11.0 / sx / sy).clamp(-1.0, 1.0)
}

/// The key whose Krumhansl-Kessler profile best fits the notes' pitch
/// classes, each weighted by its duration. Ties and the degenerate cases
/// follow the sketch: a correlation that is NaN never beats the best so far,
/// so a histogram that is exactly constant (all 12 classes equally long, in
/// floating point) keeps the initial C major, and with no notes the first
/// candidate, C major, wins at 0. A histogram that is flat but not exactly
/// constant (12 classes of 0.1 s) correlates at rounding noise, and the key
/// is whichever noise wins, in the sketch too.
///
/// Python (`loop.best_key`):
/// ```text
/// hist[int(round(m)) % 12] += e - s   for each note
/// for root in 0..12, for (profile, scale) in (major, minor):
///     r = corrcoef(hist, roll(profile, root))[0, 1] if hist.any() else 0.0
///     if r > best: best, key = r, (root, scale)       # best starts at -inf, key at C major
/// ```
pub fn best_key(notes: &[HumNote]) -> Key {
    let mut hist = [0.0; 12];
    for n in notes {
        let class = (n.midi.round_ties_even() as i64).rem_euclid(12) as usize;
        hist[class] += n.end_s - n.start_s;
    }
    let any = hist.iter().any(|&h| h != 0.0);
    let mut best = f64::NEG_INFINITY;
    let mut key = Key {
        root: 0,
        minor: false,
    };
    for root in 0..12u8 {
        for (profile, minor) in [(&KRUMHANSL_MAJOR, false), (&KRUMHANSL_MINOR, true)] {
            let r = if any {
                // np.roll(profile, root)[i] == profile[(i - root) mod 12]
                let rolled: [f64; 12] =
                    std::array::from_fn(|i| profile[(i + 12 - usize::from(root)) % 12]);
                corrcoef(&hist, &rolled)
            } else {
                0.0
            };
            if r > best {
                best = r;
                key = Key { root, minor };
            }
        }
    }
    key
}

/// The MIDI note of the key's scale nearest `m`, over octaves 0 to 10 (so up
/// to 142); the lower one when two are equally near.
///
/// Python (`loop.snap`): `min(o * 12 + root + d for o in 0..=10 for d in scale,
/// key=|c - m|)`, which keeps the first of equal candidates.
pub fn snap(m: f64, key: Key) -> i32 {
    let scale = key.scale();
    let mut best = (f64::INFINITY, 0);
    let mut first = true;
    for o in 0..=10 {
        for d in scale {
            let c = o * 12 + i32::from(key.root) + d;
            let dist = (f64::from(c) - m).abs();
            if first || dist < best.0 {
                best = (dist, c);
                first = false;
            }
        }
    }
    best.1
}

#[cfg(test)]
#[allow(clippy::unreadable_literal, clippy::float_cmp)]
mod tests {
    use super::*;

    fn frames(f0: &[f64], ch: &[f64]) -> Frames {
        Frames {
            f0_hz: f0.to_vec(),
            centroid_harm: ch.to_vec(),
            ..Frames::default()
        }
    }

    fn assert_notes(got: &[HumNote], want: &[(f64, f64, f64, f64)]) {
        assert_eq!(got.len(), want.len(), "{got:?}");
        for (g, w) in got.iter().zip(want) {
            assert!(
                (g.start_s - w.0).abs() < 1e-12
                    && (g.end_s - w.1).abs() < 1e-12
                    && (g.midi - w.2).abs() < 1e-9
                    && (g.brt - w.3).abs() < 1e-9,
                "got {g:?}, want {w:?}"
            );
        }
    }

    // The expected notes below are what `loop.hum_notes` returned on the same
    // frames, with `fr` a structured array of `f0_hz` and `centroid_harm`.

    #[test]
    fn a_jump_of_pitch_cuts_a_note_and_brightness_skips_undefined_frames() {
        // f0 = 110 Hz for 50 frames, then 164.81 Hz; tonal throughout;
        // ch = 5.0 with NaN in 0..10, 0.0 in 10..20, inf in 20..25, 3.0 in
        // 25..30 and NaN from 60 on.
        // lp.hum_notes(...) == [(0.0, 0.25, 45.0, 0.4406426982957874),
        //                       (0.25, 0.6, 51.99960309948123, 0.4406426982957874)]
        let f0: Vec<f64> = (0..120)
            .map(|i| if i < 50 { 110.0 } else { 164.81 })
            .collect();
        let mut ch = vec![5.0; 120];
        ch[..10].fill(f64::NAN);
        ch[10..20].fill(0.0);
        ch[20..25].fill(f64::INFINITY);
        ch[25..30].fill(3.0);
        ch[60..].fill(f64::NAN);
        let got = hum_notes(&frames(&f0, &ch), &[true; 120]);
        assert_notes(
            &got,
            &[
                (0.0, 0.25, 45.0, 0.4406426982957874),
                (0.25, 0.6, 51.99960309948123, 0.4406426982957874),
            ],
        );
    }

    #[test]
    fn the_filter_pads_with_zeros_at_both_ends() {
        // f0 = 110 * 2^(min(i, 40) / 60) for 100 frames: the first and last
        // five frames see zeros in their window of 11.
        // == [(0.0, 0.18, 48.5, 1.0), (0.18, 0.5, 53.0, 1.0)]
        let f0: Vec<f64> = (0..100)
            .map(|i| 110.0 * 2f64.powf(f64::from(i.min(40)) / 60.0))
            .collect();
        let got = hum_notes(&frames(&f0, &[16.0; 100]), &[true; 100]);
        assert_notes(&got, &[(0.0, 0.18, 48.5, 1.0), (0.18, 0.5, 53.0, 1.0)]);
    }

    #[test]
    fn blips_gaps_and_short_runs() {
        // 200 frames: f0 130.81 Hz with 196 Hz in 75..90 (15 frames, too short
        // to cut) and 98 Hz from 100; tonal except 110..120 and 140..150;
        // ch = linspace(2, 4, 200). The 98 Hz stretch of the first run is
        // under 16 frames to its end, so not cut; the 20-frame run at 120
        // is a note, the 50-frame run at 150 another.
        // == [(0.0, 0.55, 47.999631727872, 0.11640577215323056),
        //     (0.6, 0.7, 43.00020156708658, 0.2410416465928936),
        //     (0.75, 1.0, 43.00020156708658, 0.3027799374151961)]
        let mut f0 = vec![130.81; 200];
        f0[75..90].fill(196.0);
        f0[100..].fill(98.0);
        let ch: Vec<f64> = (0..200).map(|i| 2.0 + 2.0 * f64::from(i) / 199.0).collect();
        let mut tonal = vec![true; 200];
        tonal[110..120].fill(false);
        tonal[140..150].fill(false);
        let got = hum_notes(&frames(&f0, &ch), &tonal);
        assert_notes(
            &got,
            &[
                (0.0, 0.55, 47.999631727872, 0.11640577215323056),
                (0.6, 0.7, 43.00020156708658, 0.2410416465928936),
                (0.75, 1.0, 43.00020156708658, 0.3027799374151961),
            ],
        );
    }

    #[test]
    fn a_change_in_the_last_16_frames_of_a_run_is_not_a_cut() {
        // f0 = 110 Hz, 220 Hz from frame 50 of 60: one note, median 45.
        let mut f0 = vec![110.0; 60];
        f0[50..].fill(220.0);
        let got = hum_notes(&frames(&f0, &[8.0; 60]), &[true; 60]);
        assert_notes(&got, &[(0.0, 0.3, 45.0, 0.6666666666666666)]);
    }

    #[test]
    fn brightness_is_clipped_and_defaults_to_half() {
        // ch = 1.5 -> (log2 1.5 - 1) / 3 < 0 -> 0.0; ch = 40 -> 1.0;
        // all NaN, or all 0 or negative: no finite positive value -> 0.5.
        let f0 = [110.0; 40];
        let t = [true; 40];
        assert_notes(
            &hum_notes(&frames(&f0, &[1.5; 40]), &t),
            &[(0.0, 0.2, 45.0, 0.0)],
        );
        assert_notes(
            &hum_notes(&frames(&f0, &[40.0; 40]), &t),
            &[(0.0, 0.2, 45.0, 1.0)],
        );
        for v in [f64::NAN, 0.0, -2.0, f64::INFINITY] {
            assert_notes(
                &hum_notes(&frames(&f0, &[v; 40]), &t),
                &[(0.0, 0.2, 45.0, 0.5)],
            );
        }
    }

    #[test]
    fn pitch_below_20_hz_is_clipped_to_20() {
        // f0 = 0 everywhere: st = 69 + 12 * log2(20 / 440) = 15.486820576352429.
        let got = hum_notes(&frames(&[0.0; 40], &[4.0; 40]), &[true; 40]);
        assert_notes(&got, &[(0.0, 0.2, 15.486820576352429, 1.0 / 3.0)]);
    }

    #[test]
    fn the_window_is_the_10_s_with_the_most_tonal_frames_first_on_a_tie() {
        // n = 3000; tonal in 100..300 and 2200..2700; f0 220 Hz in the first
        // run, 110 Hz from 2200, 130.81 Hz in 2200..2450 and 146.83 Hz after.
        // Windows starting at 700 to 1000 each hold the second run whole
        // (500 frames): the first, 700, wins, and the first run is left out.
        // == [(11.0, 12.25, 47.999631727872, 1/3), (12.25, 13.5, 49.99971891595893, 1/3)]
        let mut f0 = vec![110.0; 3000];
        f0[100..300].fill(220.0);
        f0[2200..2450].fill(130.81);
        f0[2450..].fill(146.83);
        let mut tonal = vec![false; 3000];
        tonal[100..300].fill(true);
        tonal[2200..2700].fill(true);
        assert_eq!(window_start(&tonal), 700);
        let got = hum_notes(&frames(&f0, &vec![4.0; 3000]), &tonal);
        assert_notes(
            &got,
            &[
                (11.0, 12.25, 47.999631727872, 1.0 / 3.0),
                (12.25, 13.5, 49.99971891595893, 1.0 / 3.0),
            ],
        );
    }

    #[test]
    fn a_run_inside_a_window_that_ends_before_it_is_clipped_to_the_window() {
        // n = 2400; tonal in 0..300 and 1900..2400; f0 110 Hz, 123.47 Hz from
        // 2200. The best window starts at 400 and ends at 2400.
        // == [(9.5, 11.0, 45.0, 1/3), (11.0, 12.0, 46.99988427901705, 1/3)]
        let mut f0 = vec![110.0; 2400];
        f0[2200..].fill(123.47);
        let mut tonal = vec![false; 2400];
        tonal[..300].fill(true);
        tonal[1900..].fill(true);
        assert_eq!(window_start(&tonal), 400);
        let got = hum_notes(&frames(&f0, &vec![4.0; 2400]), &tonal);
        assert_notes(
            &got,
            &[
                (9.5, 11.0, 45.0, 1.0 / 3.0),
                (11.0, 12.0, 46.99988427901705, 1.0 / 3.0),
            ],
        );
    }

    #[test]
    fn no_tonal_frames_no_notes() {
        assert_eq!(
            hum_notes(&frames(&[110.0; 50], &[4.0; 50]), &[false; 50]).len(),
            0
        );
        assert_eq!(hum_notes(&Frames::default(), &[]).len(), 0);
    }

    fn note(s: f64, e: f64, m: f64) -> HumNote {
        HumNote {
            start_s: s,
            end_s: e,
            midi: m,
            brt: 0.5,
        }
    }

    fn key(root: u8, minor: bool) -> Key {
        Key { root, minor }
    }

    #[test]
    fn keys_fit_the_notes() {
        // lp.best_key on A2 C3 E3 D3 A2 (0.8 s each, the last 1.2 s): A minor.
        let a = [
            note(0.0, 0.8, 45.0),
            note(0.8, 1.6, 48.0),
            note(1.6, 2.4, 52.0),
            note(2.4, 3.2, 50.0),
            note(3.2, 4.4, 45.0),
        ];
        assert_eq!(best_key(&a), key(9, true));
        assert_eq!(best_key(&a).to_string(), "A minor");
        // Eb3 G3 Bb3 Ab3 Eb3: Eb major.
        let eb = [
            note(0.0, 1.0, 51.0),
            note(1.0, 2.0, 55.0),
            note(2.0, 3.0, 58.0),
            note(3.0, 4.0, 56.0),
            note(4.0, 5.5, 51.0),
        ];
        assert_eq!(best_key(&eb), key(3, false));
        assert_eq!(best_key(&eb).to_string(), "Eb major");
        // A2 and E3 (the second three times as long): E major.
        let two = [note(0.0, 1.0, 45.0), note(1.0, 4.0, 52.0)];
        assert_eq!(best_key(&two), key(4, false));
        // Two pitch classes, a histogram with one nonzero pair: A major.
        let one = [note(0.0, 1.0, 45.2), note(1.0, 2.5, 57.4)];
        assert_eq!(best_key(&one), key(9, false));
        // Classes of 60.5, 61.5 and 62.5 are round-half-even 60, 62, 62.
        let ties = [
            note(0.0, 1.0, 60.5),
            note(1.0, 2.0, 61.5),
            note(2.0, 3.0, 62.5),
        ];
        assert_eq!(best_key(&ties), key(2, true));
        // Pitch below 12 still has a class: 0.4 and 2.0 (D minor).
        assert_eq!(
            best_key(&[note(0.0, 1.0, 0.4), note(1.0, 3.0, 2.0)]),
            key(2, true)
        );
    }

    #[test]
    fn no_notes_and_flat_histograms_give_c_major() {
        // No notes: hist is all zero, r = 0.0 for the first candidate beats
        // -inf, and nothing later beats 0.0.
        assert_eq!(best_key(&[]), key(0, false));
        assert_eq!(best_key(&[]).to_string(), "C major");
        // 12 notes of 1 s, one in every pitch class: the histogram is
        // constant, every correlation is NaN, nothing beats -inf and the
        // initial C major stays (lp.best_key == (0, MAJOR), with warnings).
        let flat: Vec<HumNote> = (0..12)
            .map(|i| note(f64::from(i), f64::from(i) + 1.0, 60.0 + f64::from(i)))
            .collect();
        assert_eq!(best_key(&flat), key(0, false));
    }

    #[test]
    fn one_pitch_class_is_not_degenerate() {
        // A histogram with all its weight on one class still correlates:
        // lp.best_key([(0, 1, 45.0, .5)]) == (9, MAJOR): A major.
        let got = best_key(&[note(0.0, 1.0, 45.0)]);
        assert_eq!(got, key(9, false));
    }

    #[test]
    fn snapping_goes_to_the_nearest_degree_and_the_lower_on_a_tie() {
        // lp.snap(m, root, scale) for each row.
        let a_minor = key(9, true);
        let c_major = key(0, false);
        assert_eq!(snap(45.0, a_minor), 45);
        assert_eq!(snap(46.5, a_minor), 47);
        assert_eq!(snap(40.0, c_major), 40);
        assert_eq!(snap(61.0, c_major), 60); // equally near 60 and 62
        assert_eq!(snap(61.0, key(2, false)), 61);
        assert_eq!(snap(63.0, c_major), 62); // equally near 62 and 64
        assert_eq!(snap(0.4, key(3, false)), 3);
        assert_eq!(snap(-3.0, a_minor), 9);
        assert_eq!(snap(131.0, key(6, true)), 131);
        assert_eq!(snap(143.9, key(11, false)), 142);
        assert_eq!(snap(150.0, key(5, false)), 136); // nothing above octave 10
        assert_eq!(snap(48.5, c_major), 48);
        assert_eq!(snap(59.9999, key(10, true)), 60);
        // NaN: every distance is NaN, nothing is less, the first candidate stays.
        assert_eq!(snap(f64::NAN, a_minor), 9);
    }

    #[test]
    fn pairwise_sums_match_numpy() {
        // sum of 0.1 + 0.9 * ((i * 37) % 101) / 101 for i in 0..n, numpy's `sum`.
        let data = |n: usize| -> Vec<f64> {
            (0..n)
                .map(|i| 0.1 + 0.9 * ((i * 37) % 101) as f64 / 101.0)
                .collect()
        };
        for (n, want) in [
            (8, 3.731683168316832),
            (9, 4.66930693069307),
            (12, 5.860396039603961),
            (17, 8.73960396039604),
            (25, 13.21089108910891),
            (60, 32.47425742574258),
            (125, 67.49801980198022),
        ] {
            assert_eq!(numpy_sum(&data(n)).to_bits(), f64::to_bits(want), "{n}");
        }
    }
}
