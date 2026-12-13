//! The pattern and the fill: 2-bar windows of a region's 16th grid, scored,
//! snapped, and placed on the loop's own grid with the performed swing.
//!
//! Ported from `research/sketches/loop.py` (`window_score`, `take_pattern`,
//! and the bpm and placement steps of `extract`); see
//! `docs/DECISIONS.md` ("A loop takes the performance as material, not a
//! score").
//!
//! Every 2-bar window starting on a beat is scored by how well its hits sit on
//! the 16th grid, weighted by velocity, plus kicks on the downbeats and snares
//! on beats 2 and 4. The best is the pattern, the best window at least 8 beats
//! away the fill (both chosen in `crate::find_loop`). Hits snap to the nearest
//! 16th; the swing (how late the odd 16ths sit, read over the whole beat
//! region, [`region_swing`]) is kept, and half of each hit's remaining timing
//! deviation. Swing is the one place the port departs from the sketch, which
//! read it from the pattern's own few odd-16th hits.
//!
//! Rounding is half to even throughout (`f64::round_ties_even`), as numpy's.

use crate::roles::{Hit, Role};
use crate::stats::{interp, mean, median};
use std::collections::BTreeMap;

/// Control frames per second; the grid is in frames.
const FRAME_HZ: f64 = 200.0;

/// A window's hits are scored by `exp(-(dev / 0.25)^2)` of their deviation
/// from the nearest 16th, in 16ths.
pub const DEV_WIDTH: f64 = 0.25;
/// A hit further than this from its 16th stays out of the pattern.
pub const MAX_DEV: f64 = 0.45;
/// Swing is clipped to this range, in 16ths.
pub const SWING_RANGE: (f64, f64) = (-0.1, 0.4);

/// A hit snapped into a 2-bar window.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Slotted {
    /// 16th in the window, 0 to 31.
    pub slot: usize,
    /// How far from the slot it was performed, in 16ths (-0.45 to 0.45).
    pub dev: f64,
    /// Index into the hits the window was taken from.
    pub hit: usize,
}

/// One hit of the loop.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LoopHit {
    /// Where it plays in the loop, at the take's rate.
    pub sample: u64,
    /// Where it came from in the take.
    pub src: u64,
    pub role: Role,
    pub vel: f64,
    pub bright: f64,
    /// Seconds, as performed, at most a beat.
    pub dur: f64,
    /// 16th in the loop.
    pub slot: u32,
}

/// The nearest 16th (ties to even, as numpy) and the signed distance to it.
#[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)] // `pos` is never negative
fn snap(pos: f64) -> (usize, f64) {
    let slot = pos.round_ties_even();
    (slot as usize, pos - slot)
}

/// The hits inside the 2-bar window at `b`, with their index and their
/// position in 16ths on the window's grid (0 to 32).
fn window_hits<'a>(
    hits: &'a [Hit],
    grid: &'a [f64],
    b: usize,
) -> impl Iterator<Item = (usize, &'a Hit, f64)> + 'a {
    let seg = &grid[4 * b..=4 * b + 32];
    let (lo, hi) = (seg[0], seg[32]);
    let sixteenths: Vec<f64> = (0..=32).map(f64::from).collect();
    hits.iter().enumerate().filter_map(move |(i, h)| {
        let f = h.t * FRAME_HZ;
        // The window starts two frames before its first beat, so an attack
        // that leads the beat still belongs to it.
        (lo - 2.0 <= f && f < hi - 2.0).then(|| (i, h, interp(f, seg, &sixteenths)))
    })
}

/// The score of the 2-bar window starting at 16th `4 * b` of `grid`: each hit
/// in it adds its velocity times its closeness to the grid, a kick on a
/// downbeat 1.5 times its velocity more, a snare on beat 2 or 4 its velocity
/// more; a window with fewer than two roles counts 0.3 of that.
///
/// Python (`loop.window_score`), `grid` in frames:
/// ```text
/// lo, hi = grid[4b], grid[4b + 32]
/// for h in hits with lo - 2 <= h.t * 200 < hi - 2:
///     pos = interp(h.t * 200, grid[4b : 4b + 33], 0..32)
///     slot = round(pos); dev = pos - slot
///     total += h.vel * exp(-(dev / 0.25)^2)
///     if h.role is Kick and slot % 16 == 0: total += 1.5 h.vel
///     if h.role is Snare and slot % 8 == 4: total += 1.0 h.vel
///     roles.add(h.role)
/// return total * (1.0 if len(roles) >= 2 else 0.3)
/// ```
/// `slot` may be 32 here (no modulo), which counts as a downbeat.
pub fn window_score(hits: &[Hit], grid: &[f64], b: usize) -> f64 {
    let mut total = 0.0;
    let mut roles = [false; 3];
    for (_, h, pos) in window_hits(hits, grid, b) {
        let (slot, dev) = snap(pos);
        total += h.vel * (-(dev / DEV_WIDTH).powi(2)).exp();
        // No wrap here (unlike `take_pattern`): slot 32 counts as a downbeat.
        if h.role == Role::Kick && slot % 16 == 0 {
            total += 1.5 * h.vel;
        }
        if h.role == Role::Snare && slot % 8 == 4 {
            total += h.vel;
        }
        roles[h.role as usize] = true;
    }
    let roles = roles.into_iter().filter(|&r| r).count();
    total * if roles >= 2 { 1.0 } else { 0.3 }
}

/// The window's hits snapped to its 32 slots, one per (slot, role): the
/// loudest wins, the first on a tie. Sorted by (slot, role).
///
/// Python (`loop.take_pattern`):
/// ```text
/// seg = grid[4b : 4b + 33]
/// for h in hits (in order) with seg[0] - 2 <= h.t * 200 < seg[-1] - 2:
///     pos = interp(h.t * 200, seg, 0..32)
///     slot = round(pos) % 32; dev = pos - round(pos)
///     if |dev| > 0.45: skip
///     keep at key (slot, h.role) if the key is new or h.vel > the kept hit's vel
/// return entries sorted by (slot, role)
/// ```
pub fn take_pattern(hits: &[Hit], grid: &[f64], b: usize) -> Vec<Slotted> {
    let mut kept: BTreeMap<(usize, Role), Slotted> = BTreeMap::new();
    for (i, h, pos) in window_hits(hits, grid, b) {
        let (slot, dev) = snap(pos);
        if dev.abs() > MAX_DEV {
            continue;
        }
        let slot = slot % 32;
        // Strictly louder replaces, so the first wins a tie.
        if kept
            .get(&(slot, h.role))
            .is_none_or(|k| h.vel > hits[k.hit].vel)
        {
            kept.insert((slot, h.role), Slotted { slot, dev, hit: i });
        }
    }
    kept.into_values().collect()
}

/// The hits of a pattern on beats 2 and 4 (`slot % 8 == 4`) and on the
/// off-beat 8ths (`slot % 4 == 2`), as indices into the hits the pattern was
/// taken from ([`Slotted::hit`]), in pattern order. These feed
/// `crate::roles::split_snare_hat`.
pub fn backbeat_and_offbeats(pattern: &[Slotted]) -> (Vec<usize>, Vec<usize>) {
    let pick = |keep: fn(usize) -> bool| {
        pattern
            .iter()
            .filter(|p| keep(p.slot))
            .map(|p| p.hit)
            .collect()
    };
    (pick(|s| s % 8 == 4), pick(|s| s % 4 == 2))
}

/// How many 2-bar windows a grid offers, one per beat: the sketch's pattern
/// search runs over `range(0, len(beats) - 9)` and its fill search over
/// `range(0, (len(grid) - 1) // 4 - 8)`, the same windows, the last of which
/// ends a beat before the last tracked beat.
pub fn window_count(grid: &[f64]) -> usize {
    let beats = (grid.len() - 1) / 4 + 1;
    beats.saturating_sub(crate::MIN_BEATS - 1)
}

/// The fill: the best-scoring window at least [`crate::FILL_MIN_BEATS`]
/// beats from the pattern's window `b`, the later one on a tied score (the
/// sketch takes Python's `max` over (score, start) tuples); `b` itself when
/// no window is that far.
pub fn fill_window(hits: &[Hit], grid: &[f64], b: usize) -> usize {
    (0..window_count(grid))
        .filter(|c| c.abs_diff(b) >= crate::FILL_MIN_BEATS)
        .map(|c| (window_score(hits, grid, c), c))
        .max_by(|p, q| p.0.total_cmp(&q.0).then(p.1.cmp(&q.1)))
        .map_or(b, |(_, c)| c)
}

/// Tempo of the window at `b`: `60 * 200 / (mean(diff(grid[4b ..= 4b + 32])) * 4)`.
pub fn window_bpm(grid: &[f64], b: usize) -> f64 {
    let seg = &grid[4 * b..=4 * b + 32];
    let diffs: Vec<f64> = seg.windows(2).map(|w| w[1] - w[0]).collect();
    60.0 * FRAME_HZ / (mean(&diffs) * 4.0)
}

/// How late the odd 16ths sit, in 16ths, over a whole beat region: the median
/// deviation of every hit on an odd 16th minus that of every hit on an even
/// one, clipped to [`SWING_RANGE`]; 0 when no hit sits on an odd 16th. `grid`
/// is the region's 16th grid in frames, `hits` the region's hits.
///
/// A hit counts when it lies on the grid (from its first 16th to its last)
/// and within [`MAX_DEV`] of a 16th; a hit before the first 16th would be
/// read at it, with no deviation. The even side takes out the grid's own
/// phase error.
///
/// The sketch took this median over the pattern's own odd 16ths, five hits
/// on the founder's first take, so its swing moved with which quiet hits the
/// onset detector picked (0.21 through analyser v1, 0.05 through v2, on the
/// same window). Over the region the medians see every off-beat 16th of the
/// stretch, and a few misplaced hits (a flam, a quiet onset a detector may or
/// may not pick) move each median by a rank or two, not to the misplaced
/// value. See `docs/DECISIONS.md` ("Swing is read over the whole beat
/// region").
pub fn region_swing(hits: &[Hit], grid: &[f64]) -> f64 {
    let Some(&last) = grid.last() else {
        return 0.0;
    };
    let index: Vec<f64> = (0..grid.len()).map(|i| i as f64).collect();
    let (mut odd, mut even) = (Vec::new(), Vec::new());
    for h in hits {
        let f = h.t * FRAME_HZ;
        if !(grid[0] <= f && f <= last) {
            continue;
        }
        let (slot, dev) = snap(interp(f, grid, &index));
        if dev.abs() > MAX_DEV {
            continue;
        }
        if slot % 2 == 1 { &mut odd } else { &mut even }.push(dev);
    }
    if odd.is_empty() {
        return 0.0;
    }
    let even = if even.is_empty() { 0.0 } else { median(&even) };
    (median(&odd) - even).clamp(SWING_RANGE.0, SWING_RANGE.1)
}

/// The loop's hits: `bars / 2` copies of the 2-bar pattern, the last of them
/// the fill. `hits` is what the slotted entries index; `sixteenth_s` is
/// seconds per 16th.
///
/// Python (from `loop.extract`), with `six = sixteenth_s`, `sr = sample_rate`:
/// ```text
/// for bar in 0, 2, .., bars - 2:
///     src = fill if bar == bars - 2 else pattern
///     for p in src (in order):
///         slot = bar * 16 + p.slot
///         sw = swing if p.slot is odd else 0.0
///         dev = sw + 0.5 * (p.dev - sw)            # keep the swing and half the rest
///         sample = max(0, round((slot + dev) * six * sr))
///         h = hits[p.hit]
///         LoopHit(sample, src = h.sample, role = h.role, vel = h.vel, bright = h.bright,
///                 dur = min(h.dur, 4 * six), slot)
/// ```
pub fn place(
    pattern: &[Slotted],
    fill: &[Slotted],
    hits: &[Hit],
    bars: u32,
    swing: f64,
    sixteenth_s: f64,
    sample_rate: u32,
) -> Vec<LoopHit> {
    let mut out = Vec::new();
    for bar in (0..bars).step_by(2) {
        let source = if bar + 2 == bars { fill } else { pattern };
        for p in source {
            let slot = bar * 16 + p.slot as u32;
            let sw = if p.slot % 2 == 1 { swing } else { 0.0 };
            // Keep the performed swing and half of what is left of the deviation.
            let dev = sw + 0.5 * (p.dev - sw);
            let t = (f64::from(slot) + dev) * sixteenth_s;
            let h = &hits[p.hit];
            out.push(LoopHit {
                // Clamped at 0 first, so the cast cannot wrap.
                sample: (t * f64::from(sample_rate)).round_ties_even().max(0.0) as u64,
                src: h.sample,
                role: h.role,
                vel: h.vel,
                bright: h.bright,
                dur: h.dur.min(4.0 * sixteenth_s),
                slot,
            });
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOL: f64 = 1e-9;

    /// An uneven grid (the tempo drifts after the ninth 16th), as the Python reference used.
    fn grid() -> Vec<f64> {
        (0..60)
            .map(|i| 10.0 + 12.0 * f64::from(i) + if i > 8 { 0.5 * f64::from(i) } else { 0.0 })
            .collect()
    }

    /// The time of 16th `slot` plus `off` 16ths, in seconds.
    fn at(slot: u32, off: f64) -> f64 {
        let g = grid();
        interp(
            f64::from(slot) + off,
            &(0..60).map(f64::from).collect::<Vec<_>>(),
            &g,
        ) / FRAME_HZ
    }

    fn hit(t: f64, vel: f64, role: Role, sample: u64) -> Hit {
        Hit {
            sample,
            t,
            dur: 0.1,
            peak_db: -10.0,
            bright_hz: 1000.0,
            role,
            low_rise: 0.0,
            vel,
            bright: 0.5,
        }
    }

    fn slotted(slot: usize, dev: f64, hit: usize) -> Slotted {
        Slotted { slot, dev, hit }
    }

    fn summary(p: &[Slotted]) -> Vec<(usize, f64, usize)> {
        p.iter().map(|s| (s.slot, s.dev, s.hit)).collect()
    }

    #[test]
    fn score_counts_downbeat_kicks_and_backbeat_snares() {
        let hits = [
            hit(at(0, 0.0), 0.8, Role::Kick, 0),
            hit(at(16, 0.0), 0.6, Role::Kick, 0),
            hit(at(4, 0.0), 0.7, Role::Snare, 0),
            hit(at(12, 0.0), 0.9, Role::Snare, 0),
            hit(at(2, 0.1), 0.5, Role::Hat, 0),
        ];
        assert!((window_score(&hits, &grid(), 0) - 7.126_071_894_483_107).abs() < TOL);
        assert!((window_score(&hits, &grid(), 1) - 2.2).abs() < TOL);
    }

    #[test]
    fn one_role_counts_a_third() {
        let hits = [
            hit(at(0, 0.0), 0.8, Role::Kick, 0),
            hit(at(16, 0.0), 0.6, Role::Kick, 0),
            hit(at(5, 0.2), 0.4, Role::Kick, 0),
        ];
        assert!((window_score(&hits, &grid(), 0) - 1.113_275_090_885_165_6).abs() < TOL);
        assert!((window_score(&hits, &grid(), 1) - 0.243_275_090_885_165_66).abs() < TOL);
    }

    #[test]
    fn halfway_hits_round_to_even_and_the_pattern_drops_them() {
        let hits = [
            hit(at(3, 0.5), 0.5, Role::Hat, 0),
            hit(at(6, 0.5), 0.5, Role::Hat, 0),
            hit(at(8, 0.0), 0.5, Role::Kick, 0),
        ];
        assert!((window_score(&hits, &grid(), 0) - 0.518_315_638_888_716_6).abs() < TOL);
        let p = take_pattern(&hits, &grid(), 0);
        assert_eq!(summary(&p), vec![(8, 0.0, 2)]);
    }

    #[test]
    fn window_bounds_are_two_frames_early_and_half_open() {
        let g = grid();
        let (lo, hi) = (g[0], g[32]);
        let mk = |f: f64, role, sample| hit(f / FRAME_HZ, 1.0, role, sample);
        let hits = [
            mk(lo - 2.0, Role::Kick, 0),
            mk(lo - 2.0 - 1e-6, Role::Snare, 0),
            mk(hi - 2.0, Role::Hat, 0),
            hit((hi - 2.0 - 1e-6) / FRAME_HZ, 0.5, Role::Hat, 1),
        ];
        assert!((window_score(&hits, &g, 0) - 2.831_957_745_697_745_6).abs() < TOL);
        let p = take_pattern(&hits, &g, 0);
        assert_eq!(p.len(), 2);
        assert_eq!(
            (p[0].slot, hits[p[0].hit].role, p[0].hit),
            (0, Role::Hat, 3)
        );
        assert!((p[0].dev + 0.160_000_079_999_999_66).abs() < TOL);
        assert_eq!((p[1].slot, p[1].hit, p[1].dev), (0, 0, 0.0));
    }

    #[test]
    fn large_deviations_score_but_stay_out_of_the_pattern() {
        let hits = [
            hit(at(5, 0.46), 0.8, Role::Snare, 0),
            hit(at(7, 0.44), 0.5, Role::Hat, 0),
            hit(at(9, -0.46), 0.5, Role::Hat, 0),
        ];
        assert!((window_score(&hits, &grid(), 0) - 0.066_593_243_276_560_2).abs() < TOL);
        let p = take_pattern(&hits, &grid(), 0);
        assert_eq!(summary(&p).len(), 1);
        assert_eq!((p[0].slot, p[0].hit), (7, 1));
        assert!((p[0].dev - 0.44).abs() < 1e-6);
    }

    #[test]
    fn pattern_keeps_the_loudest_then_the_first_and_sorts_by_slot_then_role() {
        let hits = [
            hit(at(4, 0.1), 0.5, Role::Snare, 1),
            hit(at(4, -0.1), 0.5, Role::Snare, 2),
            hit(at(4, 0.05), 0.6, Role::Snare, 3),
            hit(at(4, 0.0), 0.6, Role::Snare, 4),
            hit(at(4, 0.02), 0.9, Role::Kick, 5),
            hit(at(4, 0.03), 0.3, Role::Hat, 6),
            hit(at(0, 0.0), 0.3, Role::Snare, 7),
        ];
        let p = take_pattern(&hits, &grid(), 0);
        let key: Vec<_> = p
            .iter()
            .map(|s| (s.slot, hits[s.hit].role, s.hit))
            .collect();
        // Hat < kick < snare; the 0.6 snare seen first wins over its equal.
        assert_eq!(
            key,
            [
                (0, Role::Snare, 6),
                (4, Role::Hat, 5),
                (4, Role::Kick, 4),
                (4, Role::Snare, 2)
            ]
        );
        assert!((p[3].dev - 0.05).abs() < 1e-6);
    }

    #[test]
    fn slot_32_wraps_in_the_pattern_and_counts_as_a_downbeat_in_the_score() {
        let hits = [
            hit(at(31, 0.6), 0.5, Role::Kick, 1),
            hit(at(32, -0.1), 0.5, Role::Kick, 2),
        ];
        assert!((window_score(&hits, &grid(), 0) - 0.236_595_711_067_460_16).abs() < 1e-8);
        let p = take_pattern(&hits, &grid(), 0);
        assert_eq!((p.len(), p[0].slot, p[0].hit), (1, 0, 0));
        assert!((p[0].dev + 0.4).abs() < 1e-6);
    }

    #[test]
    fn backbeat_and_offbeats_pick_by_slot() {
        // Hit indices differ from pattern positions: the split indexes hits.
        let p = [
            slotted(0, 0.0, 10),
            slotted(2, 0.0, 11),
            slotted(4, 0.0, 12),
            slotted(6, 0.0, 13),
            slotted(12, 0.0, 14),
            slotted(13, 0.0, 15),
        ];
        assert_eq!(backbeat_and_offbeats(&p), (vec![12, 14], vec![11, 13]));
    }

    /// 20 beats of 12-frame 16ths from frame 10: windows 0 to 10.
    fn long_grid() -> Vec<f64> {
        (0..77).map(|i| 10.0 + 12.0 * f64::from(i)).collect()
    }

    fn at_16th(k: u32) -> f64 {
        (10.0 + 12.0 * f64::from(k)) / 200.0
    }

    #[test]
    fn the_window_count_matches_both_of_the_sketchs_searches() {
        assert_eq!(window_count(&long_grid()), 11);
        assert_eq!(window_count(&grid()), 6);
        // Fewer than ten beats offer no window.
        assert_eq!(window_count(&long_grid()[..33]), 0);
    }

    #[test]
    fn the_fill_can_be_the_last_window() {
        // A kick, snare and hat open the pattern's window; 16 hats over 16ths
        // 56 to 71 fill the last window (10) completely and window 9 only up
        // to 16th 67. Reference: the sketch's fill expression on these hits
        // and this grid chooses 10, scoring 20.5 against 14.0 for window 9
        // and 11.0 for window 8.
        let mut hits = vec![
            hit(at_16th(0), 1.0, Role::Kick, 0),
            hit(at_16th(4), 1.0, Role::Snare, 1),
            hit(at_16th(8), 1.0, Role::Hat, 2),
            hit(at_16th(40), 1.0, Role::Kick, 3),
            hit(at_16th(44), 1.0, Role::Snare, 4),
        ];
        hits.extend((56..72).map(|k| hit(at_16th(k), 1.0, Role::Hat, u64::from(k))));
        let g = long_grid();
        assert_eq!(fill_window(&hits, &g, 0), 10);
        assert!((window_score(&hits, &g, 10) - 20.5).abs() < TOL);
        assert!((window_score(&hits, &g, 9) - 14.0).abs() < TOL);
    }

    #[test]
    fn a_tied_fill_goes_to_the_later_window_and_none_far_enough_keeps_the_pattern() {
        // Windows 8 to 10 hold no hits and tie at 0: the sketch's max over
        // (score, start) takes 10.
        let hits = [
            hit(at_16th(0), 1.0, Role::Kick, 0),
            hit(at_16th(4), 1.0, Role::Snare, 1),
        ];
        assert_eq!(fill_window(&hits, &long_grid(), 0), 10);
        // Window 5 has no window 8 beats away in a 15-beat grid.
        assert_eq!(fill_window(&hits, &grid(), 5), 5);
    }

    #[test]
    fn bpm_uses_the_mean_gap_of_the_window() {
        let g = grid();
        assert!((window_bpm(&g, 1) - 238.805_970_149_253_97).abs() < TOL);
        assert!((window_bpm(&g, 0) - 240.0).abs() < TOL);
        assert!((window_bpm(&g, 2) - 237.623_762_376_237_6).abs() < TOL);
    }

    /// Hits at `(16th, deviation)` on [`long_grid`].
    fn on_long_grid(v: &[(u32, f64)]) -> Vec<Hit> {
        let g = long_grid();
        let idx: Vec<f64> = (0..g.len()).map(|i| i as f64).collect();
        v.iter()
            .map(|&(k, d)| {
                let f = interp(f64::from(k) + d, &idx, &g);
                hit(f / FRAME_HZ, 0.5, Role::Hat, u64::from(k))
            })
            .collect()
    }

    #[test]
    fn region_swing_is_odd_minus_even_over_every_hit() {
        // Three bars' worth of hits from the second beat (a hit before the
        // grid's first 16th would be read at it): the first 16th of each
        // beat 0.05 early, the third straight, the odd ones 0.15 late.
        let mut v = Vec::new();
        for k in 4..52 {
            let d = match k % 4 {
                0 => -0.05,
                2 => 0.0,
                _ => 0.15,
            };
            v.push((k, d));
        }
        // median(odd) = 0.15; median(even) = -0.025 (24 values, half each).
        let s = region_swing(&on_long_grid(&v), &long_grid());
        assert!((s - 0.175).abs() < 1e-9, "{s}");
    }

    #[test]
    fn region_swing_ignores_a_few_misplaced_hits() {
        // Nine odd hits at 0.2 and two flams that land 0.4 early on odd 16ths.
        let mut v: Vec<(u32, f64)> = (0..9).map(|i| (4 * i + 1, 0.2)).collect();
        v.extend([(4 * 9 + 1, -0.4), (4 * 10 + 3, -0.4)]);
        v.extend((0..12).map(|i| (2 * i, 0.0)));
        let s = region_swing(&on_long_grid(&v), &long_grid());
        assert!((s - 0.2).abs() < 1e-9, "{s}");
    }

    #[test]
    fn region_swing_without_odd_hits_is_zero_and_is_clipped() {
        let even: Vec<(u32, f64)> = (0..12).map(|i| (2 * i, 0.1)).collect();
        assert!(region_swing(&on_long_grid(&even), &long_grid()).abs() < TOL);
        assert!(region_swing(&[], &long_grid()).abs() < TOL);
        let mut late = even.clone();
        late.extend((0..6).map(|i| (2 * i + 1, 0.44)));
        // 0.44 - 0.1 = 0.34 is inside the range; with the even side early it
        // would pass 0.4 and is clipped.
        let s = region_swing(&on_long_grid(&late), &long_grid());
        assert!((s - 0.34).abs() < 1e-9, "{s}");
        let mut early: Vec<(u32, f64)> = (0..12).map(|i| (2 * i, -0.1)).collect();
        early.extend((0..6).map(|i| (2 * i + 1, 0.44)));
        let s = region_swing(&on_long_grid(&early), &long_grid());
        assert!((s - SWING_RANGE.1).abs() < TOL, "{s}");
    }

    #[test]
    fn region_swing_skips_hits_off_the_grid_or_far_from_a_sixteenth() {
        let g = long_grid();
        let mut hits = on_long_grid(&[(0, 0.0), (2, 0.0), (1, 0.2), (3, 0.2)]);
        // Before the grid (read at its first 16th, it would count as an even
        // hit with no deviation), after its end, and halfway between 16ths.
        hits.extend(on_long_grid(&[(1, 0.2)]));
        for f in [g[0] - 1.0, g[0] - 0.5, g[0] - 0.1] {
            hits.push(hit(f / FRAME_HZ, 1.0, Role::Hat, 90));
        }
        hits.push(hit((g[g.len() - 1] + 1.0) / FRAME_HZ, 1.0, Role::Hat, 91));
        hits.extend(on_long_grid(&[(5, 0.47), (7, -0.47)]));
        let s = region_swing(&hits, &g);
        assert!((s - 0.2).abs() < 1e-9, "{s}");
    }

    fn placed(bars: u32) -> Vec<(u64, u64, u32, f64)> {
        let mk = |sample, dur| Hit {
            dur,
            ..hit(0.0, 0.5, Role::Kick, sample)
        };
        let hits = [mk(100, 0.05), mk(200, 0.5), mk(300, 0.01)];
        let pattern = [
            slotted(0, -0.4, 0),
            slotted(1, 0.3, 1),
            slotted(3, -0.2, 2),
            slotted(16, 0.2, 0),
        ];
        let fill = [slotted(2, 0.1, 2), slotted(5, 0.25, 1)];
        place(&pattern, &fill, &hits, bars, 0.2, 0.125, 44100)
            .iter()
            .map(|h| (h.sample, h.src, h.slot, h.dur))
            .collect()
    }

    #[test]
    fn place_repeats_the_pattern_and_ends_on_the_fill() {
        let four = placed(4);
        assert_eq!(
            four.iter().map(|h| (h.0, h.1, h.2)).collect::<Vec<_>>(),
            [
                (0, 100, 0),
                (6891, 200, 1),
                (16538, 300, 3),
                (88751, 100, 16),
                (187_701, 300, 34),
                (205_203, 200, 37)
            ]
        );
        // A hit pulled before 0 is clamped; a long hit is cut to four 16ths.
        assert!((four[1].3 - 0.5).abs() < TOL && (four[0].3 - 0.05).abs() < TOL);
        let eight = placed(8);
        assert_eq!(eight.len(), 14);
        assert_eq!((eight[4].0, eight[4].2), (175_298, 32));
        assert_eq!((eight[13].0, eight[13].1, eight[13].2), (558_003, 200, 101));
        let sixteen = placed(16);
        assert_eq!(sixteen.len(), 30);
        assert_eq!((sixteen[29].0, sixteen[29].2), (1_263_603, 229));
        assert_eq!((sixteen[24].0, sixteen[24].2), (1_057_298, 192));
    }

    #[test]
    fn place_cuts_duration_to_four_sixteenths() {
        let h = Hit {
            dur: 0.5,
            ..hit(0.0, 0.5, Role::Hat, 7)
        };
        let out = place(
            &[slotted(0, 0.0, 0)],
            &[slotted(0, 0.0, 0)],
            &[h],
            2,
            0.0,
            0.05,
            1000,
        );
        assert!((out[0].dur - 0.2).abs() < TOL);
    }

    #[test]
    fn place_rounds_halves_to_even() {
        let h = hit(0.0, 0.5, Role::Hat, 7);
        // Slot 2 at 2.25 sixteenths of 0.2 s and 10 Hz is 4.5 samples; slot 3 is 6.5.
        let p = [slotted(2, 0.5, 0), slotted(3, 0.5, 0)];
        let out = place(&p, &[], &[h], 4, 0.0, 0.2, 10);
        assert_eq!((out[0].sample, out[1].sample), (4, 6));
    }
}
