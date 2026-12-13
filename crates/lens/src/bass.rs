//! The bassline: the hum's notes spread over the loop, plucked on its kicks
//! and wherever the note changes.
//!
//! Ported from the bassline block of `loop.extract` in
//! `research/sketches/loop.py` (and its copy `form.bassline`). The hum's notes
//! are snapped to the key, moved by whole octaves so their median lies in C2
//! to B2, and laid over the loop in proportion to how long they were sung:
//! note `k` covers the 16ths `bounds[k]` to `bounds[k + 1]`. A pluck starts on
//! every 16th that holds a kick or a note change and lasts until the next one,
//! at most 4 16ths.

use std::collections::BTreeSet;

use crate::hum::{HumNote, Key, best_key, hum_notes, numpy_sum, snap};
use crate::roles::Role;
use crate::{Loop, LoopHit, TakeHits};

/// A pluck's frames are at least this long (30 ms) once its tail is trimmed.
const MIN_LEN_S: f64 = 0.03;
/// The tail of a pluck is trimmed this much (12 ms) so it ends before the next.
const TRIM_S: f64 = 0.012;
/// A pluck with no kick on its 16th plays at this velocity.
const NO_KICK_VEL: f64 = 0.75;
/// The median of the snapped notes goes into C2 to B2; this is its centre
/// (MIDI 41.5 is between F2 and F#2, and the octave is the nearest to it).
const CENTRE: f64 = 41.5;
/// A pluck is at most this many 16ths.
const MAX_LEN: i64 = 4;

/// One pluck of the bass, in samples at the take's rate from the loop's start.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BassNote {
    pub start: u64,
    pub end: u64,
    pub midi: i32,
    pub vel: f64,
    pub brt: f64,
}

/// What the lens made of the hum: its notes, their key, and the bass plucks
/// on the loop.
#[derive(Clone, Debug, PartialEq)]
pub struct Bass {
    pub notes: Vec<HumNote>,
    /// `None` with fewer than 2 notes, as the sketch's "none".
    pub key: Option<Key>,
    pub plucks: Vec<BassNote>,
}

/// The hum of a take as notes and a key, and the bass over a loop.
/// With fewer than 2 hum notes there is no key and no bass.
pub fn bassline(take: &TakeHits, l: &Loop) -> Bass {
    let notes = hum_notes(&take.frames, &take.tonal);
    if notes.len() < 2 {
        return Bass {
            notes,
            key: None,
            plucks: Vec::new(),
        };
    }
    let key = best_key(&notes);
    let plucks = plucks(&notes, key, &l.hits, l.bars, l.sixteenth(), l.sample_rate);
    Bass {
        notes,
        key: Some(key),
        plucks,
    }
}

/// Python (`loop.extract`), with `sr` the rate, `six` seconds per 16th:
/// ```text
/// mids = [snap(m, root, scale) for each note]
/// shift = 12 * round((median(mids) - 41.5) / 12); mids = [int(m - shift)]
/// lens = [e - s]; bounds = r_[0, cumsum(lens) / lens.sum()] * bars * 16
/// kick_slots = sorted({h.slot for h in loop_hits if h.role == "kick"})
/// change_slots = [int(round(v)) for v in bounds[:-1]]
/// for i, s in enumerate(sorted(set(kick_slots) | set(change_slots))):
///     k = clip(searchsorted(bounds, s, side="right") - 1, 0, len(notes) - 1)
///     nxt = trig[i + 1] if there is one else bars * 16
///     length = min(nxt - s, 4)
///     start = int(round(s * six * sr))
///     end = int(round((s + length) * six * sr - 0.012 * sr))
///     vel = vel of the first kick on slot s in loop order, else 0.75
///     BassNote(start, max(start + int(0.03 * sr), end), mids[k], vel, notes[k].brt)
/// ```
fn plucks(
    notes: &[HumNote],
    key: Key,
    hits: &[LoopHit],
    bars: u32,
    six: f64,
    sample_rate: u32,
) -> Vec<BassNote> {
    let sr = f64::from(sample_rate);
    let slots = i64::from(bars) * 16;
    let snapped: Vec<f64> = notes.iter().map(|n| f64::from(snap(n.midi, key))).collect();
    let shift = 12 * ((crate::stats::median(&snapped) - CENTRE) / 12.0).round_ties_even() as i32;
    let mids: Vec<i32> = snapped.iter().map(|&m| m as i32 - shift).collect();

    let lens: Vec<f64> = notes.iter().map(|n| n.end_s - n.start_s).collect();
    let total = numpy_sum(&lens);
    let mut bounds = vec![0.0];
    let mut run = 0.0;
    for l in &lens {
        run += l; // cumsum is sequential
        bounds.push(run / total * (slots as f64));
    }

    let mut trig: BTreeSet<i64> = hits
        .iter()
        .filter(|h| h.role == Role::Kick)
        .map(|h| i64::from(h.slot))
        .collect();
    trig.extend(
        bounds[..notes.len()]
            .iter()
            .map(|v| v.round_ties_even() as i64),
    );
    let trig: Vec<i64> = trig.into_iter().collect();

    let min_len = (MIN_LEN_S * sr) as i64;
    trig.iter()
        .enumerate()
        .map(|(i, &s)| {
            let sf = s as f64;
            // searchsorted(side="right") - 1: the last bound at or before s
            let k = bounds
                .partition_point(|&b| b <= sf)
                .saturating_sub(1)
                .min(notes.len() - 1);
            let next = trig.get(i + 1).copied().unwrap_or(slots);
            let length = (next - s).min(MAX_LEN);
            let start = (sf * six * sr).round_ties_even() as i64;
            let end = ((s + length) as f64 * six * sr - TRIM_S * sr).round_ties_even() as i64;
            let vel = hits
                .iter()
                .find(|h| i64::from(h.slot) == s && h.role == Role::Kick)
                .map_or(NO_KICK_VEL, |h| h.vel);
            BassNote {
                start: start as u64,
                end: end.max(start + min_len) as u64,
                midi: mids[k],
                vel,
                brt: notes[k].brt,
            }
        })
        .collect()
}

#[cfg(test)]
#[allow(clippy::unreadable_literal)]
mod tests {
    use super::*;

    fn note(s: f64, e: f64, m: f64, brt: f64) -> HumNote {
        HumNote {
            start_s: s,
            end_s: e,
            midi: m,
            brt,
        }
    }

    fn kicks(spec: &[(u32, Role, f64)]) -> Vec<LoopHit> {
        spec.iter()
            .map(|&(slot, role, vel)| LoopHit {
                sample: 0,
                src: 0,
                role,
                vel,
                bright: 0.5,
                dur: 0.1,
                slot,
            })
            .collect()
    }

    use Role::{Hat, Kick, Snare};

    fn check(got: &[BassNote], want: &[(u64, u64, i32, f64, f64)]) {
        assert_eq!(got.len(), want.len(), "{got:?}");
        for (g, w) in got.iter().zip(want) {
            assert_eq!((g.start, g.end, g.midi), (w.0, w.1, w.2), "{g:?}");
            assert!(
                (g.vel - w.3).abs() < 1e-12 && (g.brt - w.4).abs() < 1e-12,
                "{g:?}"
            );
        }
    }

    // The expected plucks are what `form.bassline(notes, root, scale, hits,
    // bars, six, sr)` (a copy of `loop.extract`'s bass block) returned for the
    // same notes and loop hits, with six = 60 / bpm / 4 and `hits` LoopHits.

    #[test]
    fn plucks_on_kicks_and_note_changes() {
        // bpm 100, 4 bars, 48 kHz; key A minor (lp.best_key); mids
        // [45, 48, 52, 50, 45], median 48 -> shift 12. A second kick on slot
        // 11 does not count (the first sets the velocity); the snare on 18
        // does not pluck.
        let notes = [
            note(15.6, 16.4, 45.0, 0.3),
            note(16.4, 17.2, 48.1, 0.4),
            note(17.2, 18.0, 51.9, 0.5),
            note(18.0, 18.8, 50.0, 0.6),
            note(18.8, 20.0, 45.0, 0.7),
        ];
        let hits = kicks(&[
            (0, Kick, 1.0),
            (8, Kick, 0.85),
            (11, Kick, 0.7),
            (11, Kick, 0.2),
            (16, Kick, 0.9),
            (18, Snare, 0.5),
            (24, Kick, 0.6),
            (27, Kick, 0.8),
            (32, Kick, 1.0),
            (40, Kick, 0.8),
            (43, Kick, 0.7),
            (48, Kick, 0.9),
            (56, Kick, 0.5),
            (63, Kick, 0.4),
        ]);
        let key = Key {
            root: 9,
            minor: true,
        };
        let got = plucks(&notes, key, &hits, 4, 60.0 / 100.0 / 4.0, 48_000);
        check(
            &got,
            &[
                (0, 28224, 33, 1.0, 0.3),
                (57600, 78624, 33, 0.85, 0.3),
                (79200, 85824, 33, 0.7, 0.3),
                (86400, 114624, 36, 0.75, 0.4),
                (115200, 143424, 36, 0.9, 0.4),
                (165600, 172224, 36, 0.75, 0.4),
                (172800, 193824, 40, 0.6, 0.5),
                (194400, 222624, 40, 0.8, 0.5),
                (230400, 251424, 40, 1.0, 0.5),
                (252000, 280224, 38, 0.75, 0.6),
                (288000, 309024, 38, 0.8, 0.6),
                (309600, 337824, 38, 0.7, 0.6),
                (338400, 345024, 33, 0.75, 0.7),
                (345600, 373824, 33, 0.9, 0.7),
                (403200, 431424, 33, 0.5, 0.7),
                (453600, 460224, 33, 0.4, 0.7),
            ],
        );
    }

    #[test]
    fn a_median_halfway_between_octaves_rounds_to_even() {
        // notes 36 and 59 in C major: median 47.5, (47.5 - 41.5) / 12 = 0.5,
        // round-half-even 0 (half up would shift an octave). bpm 120, 4 bars.
        let notes = [note(0.0, 1.0, 36.0, 0.2), note(1.0, 2.0, 59.0, 0.9)];
        let hits = kicks(&[(0, Kick, 1.0), (32, Kick, 0.9)]);
        let key = Key {
            root: 0,
            minor: false,
        };
        let got = plucks(&notes, key, &hits, 4, 60.0 / 120.0 / 4.0, 48_000);
        check(
            &got,
            &[(0, 23424, 36, 1.0, 0.2), (192_000, 215_424, 59, 0.9, 0.9)],
        );
    }

    #[test]
    fn short_plucks_last_at_least_30_ms_and_a_hat_does_not_pluck() {
        // bpm 420, 4 bars (a 16th is 35.7 ms, under the trim plus 30 ms).
        // A hat on slot 9 is not a kick; the last kicks are at 60 and 63.
        // Key A major, mids [45, 52, 57], median 52, shift 12.
        let notes = [
            note(0.0, 1.0, 45.0, 0.2),
            note(1.0, 2.0, 52.0, 0.9),
            note(2.0, 3.0, 57.0, 0.1),
        ];
        let hits = kicks(&[
            (0, Kick, 1.0),
            (1, Kick, 0.5),
            (2, Kick, 0.6),
            (7, Kick, 0.3),
            (9, Hat, 0.3),
            (60, Kick, 0.9),
            (63, Kick, 0.2),
        ]);
        let key = Key {
            root: 9,
            minor: false,
        };
        let got = plucks(&notes, key, &hits, 4, 60.0 / 420.0 / 4.0, 48_000);
        check(
            &got,
            &[
                (0, 1440, 33, 1.0, 0.2),
                (1714, 3154, 33, 0.5, 0.2),
                (3429, 9710, 33, 0.6, 0.2),
                (12000, 18281, 33, 0.3, 0.2),
                (36000, 42281, 33, 0.75, 0.2),
                (73714, 79995, 45, 0.75, 0.1),
                (102857, 107424, 45, 0.9, 0.1),
                (108000, 109440, 45, 0.2, 0.1),
            ],
        );
    }

    #[test]
    fn unequal_notes_over_eight_bars_at_44_1_khz() {
        // bpm 91, 8 bars, 44.1 kHz, key E minor; notes of 0.3, 2, 0.5 and
        // 0.7 s.
        let notes = [
            note(1.0, 1.3, 40.0, 0.1),
            note(2.0, 4.0, 43.0, 0.2),
            note(5.0, 5.5, 36.5, 0.3),
            note(6.0, 6.7, 40.0, 0.4),
        ];
        let hits = kicks(&[
            (0, Kick, 1.0),
            (4, Kick, 0.6),
            (12, Kick, 0.8),
            (70, Kick, 0.9),
            (100, Kick, 0.3),
            (127, Kick, 0.5),
        ]);
        let key = Key {
            root: 4,
            minor: true,
        };
        let got = plucks(&notes, key, &hits, 8, 60.0 / 91.0 / 4.0, 44_100);
        check(
            &got,
            &[
                (0, 28548, 40, 1.0, 0.1),
                (29077, 57625, 40, 0.6, 0.1),
                (79962, 86702, 43, 0.75, 0.2),
                (87231, 115778, 43, 0.8, 0.2),
                (508846, 537394, 43, 0.9, 0.2),
                (610615, 639163, 43, 0.75, 0.2),
                (726923, 740932, 36, 0.3, 0.3),
                (741462, 770009, 36, 0.75, 0.3),
                (923192, 929932, 40, 0.5, 0.4),
            ],
        );
    }

    #[test]
    fn high_notes_move_down_by_octaves() {
        // 95 and 100 in E major: snapped [95, 100], median 97.5, shift 60.
        let notes = [note(0.0, 1.0, 95.0, 0.2), note(1.0, 2.0, 100.0, 0.5)];
        let hits = kicks(&[(0, Kick, 1.0)]);
        let key = Key {
            root: 4,
            minor: false,
        };
        let got = plucks(&notes, key, &hits, 16, 60.0 / 104.0 / 4.0, 48_000);
        check(
            &got,
            &[(0, 27116, 35, 1.0, 0.2), (886_154, 913_270, 40, 0.75, 0.5)],
        );
    }
}
