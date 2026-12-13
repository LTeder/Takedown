//! Onset events: which picked onsets are drum hits, phrase accents or noise.
//!
//! Ported from `research/sketches/render.py` (`runs_of`, `tonal_mask`,
//! `onset_events`); the rules and their measurements are in `docs/DECISIONS.md`
//! ("Hit selection in the research lens").
//!
//! - An onset is a phrase **accent** when a tonal run of 300 ms or more starts
//!   within 60 ms of it (a sung note starting), or when it sits inside a
//!   phrase (at least half of the 4 frames before and of the 20 frames from it
//!   are tonal).
//! - Otherwise it is **dropped** when its peak is under 18 dB above the take's
//!   floor, or it is weak on both counts (strength under 1.5 and rise under
//!   22 dB).
//! - Anything else is a **hit**.
//!
//! The tonal mask is eager, for sound: a frame is tonal if the decoder called
//! it voiced or gave it a voiced probability of 0.25 or more, it is 15 dB
//! above the floor (which silences the room's 59 Hz tone), and its f0 is
//! above 0. Gaps under 60 ms are bridged and runs under 80 ms dropped.

use takedown_evidence::onset::OnsetCandidate;

use crate::stats::{argmax, mean, median};
use crate::{FRAME_HZ, Frames};

/// What an onset became.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Hit,
    Accent,
    Dropped,
}

/// One picked onset, measured.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Event {
    /// Refined onset position at capture rate.
    pub sample: u64,
    /// `sample / sample_rate`, in seconds.
    pub t: f64,
    /// Seconds from the onset until loudness falls 25 dB below the peak (or
    /// the next onset, or 1.5 s), at least 0.02.
    pub dur: f64,
    /// Peak loudness in the first 50 ms, dB A-weighted.
    pub peak_db: f64,
    /// Median centroid over the attack's loud frames, Hz; NaN when none.
    pub bright_hz: f64,
    /// Median tilt over the same frames, dB per octave; NaN when none.
    pub tilt: f64,
    pub strength: f64,
    pub rise_db: f64,
    pub kind: Kind,
}

/// A tonal run must be this long (frames) to survive, 80 ms.
const MIN_RUN: usize = 16;
/// Tonal runs closer than this many frames are one phrase, 60 ms.
const BRIDGE: usize = 12;
/// Frames after an onset in which a tonal run may start for it to be a note
/// start, 60 ms.
const NOTE_WINDOW: usize = 12;
/// A note start's run lasts at least this many frames, 300 ms.
const NOTE_MIN: usize = 60;
/// Longest a hit's tail is followed, in frames (1.5 s).
const MAX_DUR: usize = 300;
/// The peak is the loudest of this many frames from the onset, 50 ms.
const PEAK_WINDOW: usize = 10;
/// Brightness is read over this many frames from the onset.
const ATTACK_FRAMES: usize = 8;
/// A hit has ended when loudness is this far below its peak, dB.
const DECAY_DB: f64 = 25.0;
/// Attack frames count towards brightness within this many dB of the peak.
const NEAR_PEAK_DB: f64 = 20.0;
/// An onset whose peak is under the floor plus this many dB is noise.
const MIN_ABOVE_FLOOR_DB: f64 = 18.0;
/// An onset weaker than this in strength and in rise (dB) is noise.
const WEAK_STRENGTH: f64 = 1.5;
const WEAK_RISE_DB: f64 = 22.0;
/// A frame is tonal only this far above the floor, dB.
const TONAL_ABOVE_FLOOR_DB: f64 = 15.0;
/// Voiced probability at which a frame counts as voiced for the tonal mask.
const TONAL_VOICED_P: f64 = 0.25;

/// `[start, end)` of each run of `true`, in order.
///
/// Python: `runs_of(mask)`.
pub fn runs_of(mask: &[bool]) -> Vec<(usize, usize)> {
    let mut runs = Vec::new();
    let mut start = None;
    for (i, &m) in mask.iter().enumerate() {
        match (m, start) {
            (true, None) => start = Some(i),
            (false, Some(s)) => {
                runs.push((s, i));
                start = None;
            }
            _ => {}
        }
    }
    if let Some(s) = start {
        runs.push((s, mask.len()));
    }
    runs
}

/// Eager voicing for sound; see the module docs.
///
/// Python (`render.tonal_mask`), with `floor = fr.floor_db`:
/// ```text
/// m = ((voiced == 1) | (voiced_p >= 0.25)) & (loudness_db > floor + 15) & (f0_hz > 0)
/// merged = []
/// for s, e in runs_of(m):
///     if merged and s - merged[-1][1] < 12: merged[-1][1] = e     # bridge gaps under 12 frames
///     else: merged.append([s, e])
/// out[s:e] = True for each merged run with e - s >= 16
/// ```
pub fn tonal_mask(fr: &Frames) -> Vec<bool> {
    let m: Vec<bool> = (0..fr.len())
        .map(|i| {
            (fr.voiced[i] || fr.voiced_p[i] >= TONAL_VOICED_P)
                && fr.loudness_db[i] > fr.floor_db + TONAL_ABOVE_FLOOR_DB
                && fr.f0_hz[i] > 0.0
        })
        .collect();
    let mut merged: Vec<(usize, usize)> = Vec::new();
    for (s, e) in runs_of(&m) {
        match merged.last_mut() {
            Some(last) if s - last.1 < BRIDGE => last.1 = e,
            _ => merged.push((s, e)),
        }
    }
    let mut out = vec![false; m.len()];
    for (s, e) in merged {
        if e - s >= MIN_RUN {
            out[s..e].fill(true);
        }
    }
    out
}

/// Measures each picked onset and says what it is. `picked` is in time order.
///
/// Python (`render.onset_events`), with `loud, cent, tilt` the frame columns,
/// `n` the frame count, `t_i = sample_i / sample_rate` and `floor = fr.floor_db`:
/// ```text
/// starts = clip(round_half_even(t_i * 200), 0, n - 1)        # the refined onset's frame
/// for i, f in enumerate(starts):
///     nxt = starts[i + 1] if i + 1 < len(starts) else n
///     lim = max(f + 1, min(nxt, f + 300, n))
///     head = loud[f : min(f + 10, lim)]
///     pk, peak = f + argmax(head) (first max), max(head)
///     below = first j with loud[pk + j] < peak - 25, j over loud[pk:lim]
///     dur = max(0.02, ((pk + below) if found else lim) - f) / 200)
///     att = f .. min(f + 8, lim)
///     near = loud[att] > peak - 20
///     c  = cent[att][near], keeping finite and > 0
///     tl = tilt[att][near], keeping finite
///     bright_hz = median(c) if c else NaN; tilt = median(tl) if tl else NaN
///     # the tonal run that starts within 60 ms of the onset, and how long it lasts
///     k = f; while k < min(n, f + 12) and not tonal[k]: k += 1
///     j = k; while j < n and tonal[j]: j += 1
///     note_start = k < min(n, f + 12) and (j - k) / 200 >= 0.3
///     mid_phrase = f >= 4 and mean(tonal[f-4 : f]) >= 0.5 and mean(tonal[f : f+20]) >= 0.5   # slice clipped at n
///     kind = Accent if note_start or mid_phrase
///            else Dropped if peak < floor + 18 or (strength < 1.5 and rise_db < 22)
///            else Hit
/// ```
/// `median` averages the middle pair of an even count (`crate::stats::median`).
pub fn onset_events(
    fr: &Frames,
    picked: &[OnsetCandidate],
    sample_rate: u32,
    tonal: &[bool],
) -> Vec<Event> {
    let n = fr.len();
    if n == 0 {
        return Vec::new();
    }
    let sr = f64::from(sample_rate);
    let time = |c: &OnsetCandidate| c.sample as f64 / sr;
    // The refined onset's frame, not the detection frame (the flux peak, a few
    // ms later).
    let starts: Vec<usize> = picked
        .iter()
        .map(|c| {
            (time(c) * FRAME_HZ)
                .round_ties_even()
                .clamp(0.0, (n - 1) as f64) as usize
        })
        .collect();
    let mut events = Vec::with_capacity(picked.len());
    for (i, (c, &f)) in picked.iter().zip(&starts).enumerate() {
        let nxt = starts.get(i + 1).copied().unwrap_or(n);
        let lim = (f + 1).max(nxt.min(f + MAX_DUR).min(n));
        let loud = &fr.loudness_db;
        let head = &loud[f..(f + PEAK_WINDOW).min(lim)];
        let pk = f + argmax(head);
        let peak = head.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        let end = loud[pk..lim]
            .iter()
            .position(|&v| v < peak - DECAY_DB)
            .map_or(lim, |j| pk + j);
        let dur = ((end - f) as f64 / FRAME_HZ).max(0.02);

        let (mut cs, mut tls) = (Vec::new(), Vec::new());
        for a in f..(f + ATTACK_FRAMES).min(lim) {
            if loud[a] > peak - NEAR_PEAK_DB {
                let (cv, tv) = (fr.centroid_hz[a], fr.tilt_db_oct[a]);
                if cv.is_finite() && cv > 0.0 {
                    cs.push(cv);
                }
                if tv.is_finite() {
                    tls.push(tv);
                }
            }
        }

        // The tonal run that starts within 60 ms of the onset, and how long it lasts.
        let window_end = n.min(f + NOTE_WINDOW);
        let k = (f..window_end).find(|&k| tonal[k]).unwrap_or(window_end);
        let run_end = k + tonal[k..].iter().take_while(|&&t| t).count();
        let note_start = k < window_end && run_end - k >= NOTE_MIN;
        let share = |s: &[bool]| {
            mean(
                &s.iter()
                    .map(|&t| f64::from(u8::from(t)))
                    .collect::<Vec<_>>(),
            )
        };
        let mid_phrase =
            f >= 4 && share(&tonal[f - 4..f]) >= 0.5 && share(&tonal[f..(f + 20).min(n)]) >= 0.5;

        let (strength, rise_db) = (f64::from(c.strength), f64::from(c.rise_db));
        let kind = if note_start || mid_phrase {
            Kind::Accent
        } else if peak < fr.floor_db + MIN_ABOVE_FLOOR_DB
            || (strength < WEAK_STRENGTH && rise_db < WEAK_RISE_DB)
        {
            Kind::Dropped
        } else {
            Kind::Hit
        };
        events.push(Event {
            sample: c.sample,
            t: time(c),
            dur,
            peak_db: peak,
            bright_hz: median(&cs),
            tilt: median(&tls),
            strength,
            rise_db,
            kind,
        });
    }
    events
}

#[cfg(test)]
mod tests {
    use super::*;

    const FLOOR: f64 = -60.0;

    fn frames(n: usize) -> Frames {
        Frames {
            loudness_db: vec![FLOOR; n],
            centroid_hz: vec![2000.0; n],
            centroid_harm: vec![f64::NAN; n],
            tilt_db_oct: vec![-6.0; n],
            voiced_p: vec![0.0; n],
            f0_hz: vec![0.0; n],
            voiced: vec![false; n],
            floor_db: FLOOR,
        }
    }

    /// Frames `s..e` voiced, loud enough and with an f0.
    fn voice(fr: &mut Frames, s: usize, e: usize) {
        for i in s..e {
            fr.voiced[i] = true;
            fr.loudness_db[i] = FLOOR + 30.0;
            fr.f0_hz[i] = 220.0;
        }
    }

    fn mask(runs: &[(usize, usize)], n: usize) -> Vec<bool> {
        let mut m = vec![false; n];
        for &(s, e) in runs {
            m[s..e].fill(true);
        }
        m
    }

    fn cand(sample: u64, strength: f32, rise_db: f32) -> OnsetCandidate {
        OnsetCandidate {
            sample,
            frame: 0,
            strength,
            rise_db,
        }
    }

    /// Sample rate 200 so a frame is a sample.
    const SR: u32 = 200;

    fn run(fr: &Frames, picked: &[OnsetCandidate]) -> Vec<Event> {
        // Quiet frames would be dropped as noise; give each onset a peak.
        let mut fr = fr.clone();
        for c in picked {
            let f = c.sample as usize;
            if f < fr.len() && fr.loudness_db[f] < FLOOR + 20.0 {
                fr.loudness_db[f] = FLOOR + 20.0;
            }
        }
        onset_events(&fr, picked, SR, &tonal_mask(&fr))
    }

    #[test]
    fn runs_at_both_ends_and_none() {
        assert_eq!(runs_of(&[true, true, false, true]), vec![(0, 2), (3, 4)]);
        assert_eq!(
            runs_of(&[false, true, false, true, true]),
            vec![(1, 2), (3, 5)]
        );
        assert_eq!(runs_of(&[false; 5]), vec![]);
        assert_eq!(runs_of(&[]), vec![]);
    }

    #[test]
    fn tonal_bridges_11_but_not_12() {
        let mut fr = frames(100);
        voice(&mut fr, 0, 10);
        voice(&mut fr, 21, 31); // gap of 11
        assert_eq!(tonal_mask(&fr), mask(&[(0, 31)], 100));
        let mut fr = frames(100);
        voice(&mut fr, 0, 16);
        voice(&mut fr, 28, 44); // gap of 12, both long enough alone
        assert_eq!(tonal_mask(&fr), mask(&[(0, 16), (28, 44)], 100));
    }

    #[test]
    fn tonal_drops_15_keeps_16() {
        let mut fr = frames(100);
        voice(&mut fr, 5, 20);
        assert!(!tonal_mask(&fr).iter().any(|&t| t));
        let mut fr = frames(100);
        voice(&mut fr, 5, 21);
        assert_eq!(tonal_mask(&fr), mask(&[(5, 21)], 100));
        // Merged runs are judged after bridging.
        let mut fr = frames(100);
        voice(&mut fr, 5, 13);
        voice(&mut fr, 20, 28);
        assert_eq!(tonal_mask(&fr), mask(&[(5, 28)], 100));
    }

    #[test]
    fn tonal_needs_every_condition() {
        let base = |edit: fn(&mut Frames, usize)| {
            let mut fr = frames(40);
            voice(&mut fr, 0, 40);
            edit(&mut fr, 20);
            tonal_mask(&fr)
        };
        let all = vec![true; 40];
        assert_eq!(base(|_, _| {}), all);
        // A hole of one frame inside is bridged, so look at the frame via a
        // take where the whole run fails instead.
        let fails = |edit: fn(&mut Frames)| {
            let mut fr = frames(40);
            voice(&mut fr, 0, 40);
            edit(&mut fr);
            tonal_mask(&fr).iter().any(|&t| t)
        };
        assert!(!fails(|fr| fr.loudness_db.fill(FLOOR + 15.0))); // not above floor + 15
        assert!(fails(|fr| fr.loudness_db.fill(FLOOR + 15.5)));
        assert!(!fails(|fr| fr.f0_hz.fill(0.0)));
        assert!(!fails(|fr| {
            fr.voiced.fill(false);
            fr.voiced_p.fill(0.24);
        }));
        assert!(fails(|fr| {
            fr.voiced.fill(false);
            fr.voiced_p.fill(0.25);
        }));
    }

    #[test]
    fn note_start_within_60_ms_and_the_299_ms_boundary() {
        // Run 300 ms (60 frames) starting 11 frames after the onset.
        let mut fr = frames(200);
        voice(&mut fr, 111, 171);
        let e = run(&fr, &[cand(100, 3.0, 30.0)]);
        assert_eq!(e[0].kind, Kind::Accent);
        // 12 frames after is too late for a note start; and no phrase.
        let mut fr = frames(200);
        voice(&mut fr, 112, 172);
        assert_eq!(run(&fr, &[cand(100, 3.0, 30.0)])[0].kind, Kind::Hit);
        // 299 ms (59.8 frames) cannot be made of frames; 59 frames is short.
        let mut fr = frames(200);
        voice(&mut fr, 110, 169);
        assert_eq!(run(&fr, &[cand(100, 3.0, 30.0)])[0].kind, Kind::Hit);
    }

    #[test]
    fn mid_phrase_is_an_accent() {
        let mut fr = frames(300);
        voice(&mut fr, 90, 150); // onset 100: 10 before, 50 after
        let e = run(&fr, &[cand(100, 0.1, 1.0)]);
        assert_eq!(e[0].kind, Kind::Accent);
        // Not enough tonal before.
        let mut fr = frames(300);
        voice(&mut fr, 102, 150);
        assert_ne!(run(&fr, &[cand(100, 3.0, 30.0)])[0].kind, Kind::Accent);
        // Mid-phrase needs f >= 4.
        let mut fr = frames(300);
        voice(&mut fr, 0, 50);
        assert_eq!(run(&fr, &[cand(2, 3.0, 30.0)])[0].kind, Kind::Hit);
        // At frame 4 the four before are tonal too.
        assert_eq!(run(&fr, &[cand(4, 3.0, 30.0)])[0].kind, Kind::Accent);
    }

    #[test]
    fn drops_and_keeps() {
        let raw = |fr: &Frames, c: OnsetCandidate| onset_events(fr, &[c], SR, &tonal_mask(fr));
        let mut fr = frames(100);
        fr.loudness_db[50] = FLOOR + 17.5;
        assert_eq!(raw(&fr, cand(50, 3.0, 30.0))[0].kind, Kind::Dropped);
        fr.loudness_db[50] = FLOOR + 18.0;
        assert_eq!(raw(&fr, cand(50, 3.0, 30.0))[0].kind, Kind::Hit);
        // Weak on both counts drops; weak on one keeps.
        assert_eq!(run(&fr, &[cand(50, 1.4, 21.0)])[0].kind, Kind::Dropped);
        assert_eq!(run(&fr, &[cand(50, 1.4, 22.0)])[0].kind, Kind::Hit);
        assert_eq!(run(&fr, &[cand(50, 1.5, 21.0)])[0].kind, Kind::Hit);
    }

    #[test]
    fn duration_runs_to_the_limit_has_a_minimum_and_stops_at_the_next_onset() {
        // Never falls 25 dB: runs to f + 300 clipped at n.
        let mut fr = frames(500);
        fr.loudness_db.fill(-20.0);
        let e = run(&fr, &[cand(10, 3.0, 30.0)]);
        assert!((e[0].dur - 1.5).abs() < 1e-12);
        let e = run(&fr, &[cand(300, 3.0, 30.0)]); // clipped at the take's end
        assert!((e[0].dur - 1.0).abs() < 1e-12);
        // Falls 25 dB below the peak at 4 frames after the peak: 0.02 s minimum.
        let mut fr = frames(100);
        fr.loudness_db[20] = -20.0;
        let e = run(&fr, &[cand(20, 3.0, 30.0)]);
        assert!((e[0].dur - 0.02).abs() < 1e-12);
        // The decay is found when it is deep enough: peak at frame 22.
        let mut fr = frames(100);
        fr.loudness_db.fill(-20.0);
        fr.loudness_db[30..].fill(-45.5);
        let e = run(&fr, &[cand(20, 3.0, 30.0)]);
        assert!((e[0].dur - 0.05).abs() < 1e-12);
        // The next onset caps it.
        let mut fr = frames(500);
        fr.loudness_db.fill(-20.0);
        let e = run(&fr, &[cand(20, 3.0, 30.0), cand(60, 3.0, 30.0)]);
        assert!((e[0].dur - 0.2).abs() < 1e-12);
    }

    #[test]
    fn brightness_uses_only_loud_finite_positive_frames() {
        let mut fr = frames(100);
        fr.loudness_db[50..58]
            .copy_from_slice(&[-20.0, -50.0, -30.0, -30.0, -30.0, -30.0, -30.0, -30.0]);
        // Peak -20; near is > -40: frames 50, 52..58. Drop 52 (NaN) and 53 (0).
        fr.centroid_hz[52] = f64::NAN;
        fr.centroid_hz[53] = 0.0;
        fr.centroid_hz[50] = 1000.0;
        fr.tilt_db_oct[50] = -2.0;
        fr.tilt_db_oct[54] = f64::NAN;
        fr.tilt_db_oct[51] = 99.0; // quiet frame, ignored
        let e = run(&fr, &[cand(50, 3.0, 30.0)]);
        // centroids kept: 50 (1000), 54..58 (2000 x4): median 2000.
        assert!((e[0].bright_hz - 2000.0).abs() < 1e-9);
        // tilt kept: 50 (-2), 52, 53, 55..58 (-6 x6): median -6.
        assert!((e[0].tilt + 6.0).abs() < 1e-9);
        // None at all.
        let mut fr = frames(100);
        fr.centroid_hz.fill(f64::NAN);
        fr.tilt_db_oct.fill(f64::NAN);
        let e = run(&fr, &[cand(50, 3.0, 30.0)]);
        assert!(e[0].bright_hz.is_nan() && e[0].tilt.is_nan());
    }

    #[test]
    fn two_onsets_on_one_frame() {
        let fr = frames(100);
        let e = run(&fr, &[cand(50, 3.0, 30.0), cand(50, 3.0, 30.0)]);
        assert_eq!(e.len(), 2);
        // lim = max(f + 1, min(nxt, ..)) keeps a one-frame window.
        assert!((e[0].dur - 0.02).abs() < 1e-12);
        assert_eq!(e[0].sample, 50);
    }

    #[test]
    fn event_time_and_frame_rounding() {
        let fr = frames(100);
        // 0.5 frames rounds to even: sample 1 at 400 Hz is frame 0.5 -> 0.
        let e = onset_events(&fr, &[cand(1, 3.0, 30.0)], 400, &tonal_mask(&fr));
        assert!((e[0].t - 0.0025).abs() < 1e-15);
        // Past the end clips to the last frame without panicking.
        let e = run(&fr, &[cand(5000, 3.0, 30.0)]);
        assert_eq!(e.len(), 1);
    }
}
