//! Tempo and beats: where the take is beatboxed, how fast, and where each
//! beat falls.
//!
//! Ported from `research/sketches/loop.py` (`beat_regions`, `pulse`,
//! `beat_period`, `track_beats`, `sixteenths`); see `docs/DECISIONS.md` ("A
//! loop takes the performance as material, not a score").
//!
//! Hits become a velocity-weighted pulse train on the 200 Hz grid over the
//! beatboxed stretches (where hits are dense and pitch is rare). Its
//! autocorrelation, scored at the beat, half-beat, quarter-beat and two-beat
//! lags with a broad prior around 100 BPM, gives the beat period; Ellis's
//! (2007) dynamic-programming beat tracker follows drift; each beat splits
//! into four 16ths.
//!
//! Frame `k` of a hit is `round(t * 200)` (round half to even) where a frame
//! index is needed, and `t * 200` where a position is.

use crate::FRAME_HZ;
use crate::roles::Hit;
use crate::stats::{argmax, interp, mean};

/// Hits per second, over [`DENSE_WINDOW_FRAMES`], for a stretch to be dense.
pub const DENSE_PER_S: f64 = 2.0;
pub const DENSE_WINDOW_FRAMES: usize = 400;
/// A stretch is pitched when more than this fraction of the surrounding
/// [`PITCHED_WINDOW_FRAMES`] is tonal.
pub const PITCHED_FRACTION: f64 = 0.4;
pub const PITCHED_WINDOW_FRAMES: usize = 200;
/// A beat region lasts at least 4 s.
pub const MIN_REGION_FRAMES: usize = 800;
/// How strongly the tracker holds the beat period (Ellis's tightness).
pub const TIGHTNESS: f64 = 100.0;

/// Frames `[start, end)` where hits are dense (2 or more per second over 2 s)
/// and pitch is rare, lasting 4 s or more. `n` is the take's frame count and
/// `tonal` its tonal mask (length `n`).
///
/// Python (`loop.beat_regions`):
/// ```text
/// rate = zeros(n); for h in hits: rate[min(n - 1, round(h.t * 200))] += 1
/// dense   = convolve(rate, ones(400) / 2.0, "same") >= 2.0
/// pitched = convolve(tonal as float, ones(200) / 200, "same") > 0.4
/// return [(s, e) for s, e in runs_of(dense & ~pitched) if e - s >= 800]
/// ```
/// numpy's `convolve(a, v, "same")` with an even kernel length `m` is centred
/// so that output `i` sums `a[i - m/2 .. i + m/2 - 1]` (inclusive, clipped to
/// the array): for 400, `a[i-200 ..= i+199]`; for 200, `a[i-100 ..= i+99]`.
pub fn beat_regions(n: usize, hits: &[Hit], tonal: &[bool]) -> Vec<(usize, usize)> {
    if n == 0 {
        return Vec::new();
    }
    // Prefix sums turn each centred window into a difference. Counts are
    // integers, so the sums are exact.
    let mut rate = vec![0usize; n];
    for h in hits {
        let k = (h.t * FRAME_HZ)
            .round_ties_even()
            .clamp(0.0, (n - 1) as f64);
        rate[k as usize] += 1;
    }
    let rate_sum = prefix_sums(rate.iter().copied());
    let tonal_sum = prefix_sums(tonal.iter().take(n).map(|&t| usize::from(t)));
    let window = |sums: &[usize], i: usize, back: usize, fwd: usize| {
        sums[(i + fwd + 1).min(n)] - sums[i.saturating_sub(back)]
    };
    let mut keep = Vec::with_capacity(n);
    for i in 0..n {
        let dense = window(&rate_sum, i, 200, 199) as f64 / 2.0 >= DENSE_PER_S;
        // Compared as a count (more than 80 of 200) because 0.4 * 200 is
        // exact there while a float sum of 0.005s is not.
        let pitched = window(&tonal_sum, i, 100, 99) as f64 > PITCHED_FRACTION * 200.0;
        keep.push(dense && !pitched);
    }
    runs(&keep)
        .into_iter()
        .filter(|&(s, e)| e - s >= MIN_REGION_FRAMES)
        .collect()
}

/// A steady stretch's hits sit a mean of less than this, in 16ths, off its
/// grid. Steady beatboxing on both founder takes and the synthetic take sits
/// 0.05 to 0.07 off; hits at random would sit 0.25 off.
pub const STEADY_DEV: f64 = 0.1;
/// A stretch whose hits sit a mean of more than this off the grid has stopped
/// fitting it.
pub const LOOSE_DEV: f64 = 0.15;

/// A change lasts two beats of 16ths or more: the change point has at least
/// this many hits on each side, and fewer loose hits are a stumble.
pub const CHANGE_HITS: usize = 8;

/// A beat region cut where its hits stop fitting its beat: a tempo change, a
/// roll, an abstract passage. `hits` are the take's, `n` its frame count.
///
/// The region is tracked as [`crate::find_loop`] tracks it, and each hit's
/// distance from the nearest 16th of the grid is taken in time order. The
/// change point is where the mean distance before and after differs most
/// (`|after - before| * sqrt(k (m - k) / m)` over `m` hits, at least
/// [`CHANGE_HITS`] a side). The region is cut there, halfway between the two
/// hits, when one side is steady (under [`STEADY_DEV`]), the other loose
/// (over [`LOOSE_DEV`]) and the steady side lasts [`MIN_REGION_FRAMES`]; the
/// loose side stays a region if it lasts as long, since it may hold a beat at
/// another tempo. Each part is read again the same way.
///
/// Python (`loop.steady_parts`) is the same steps; ties keep the first change
/// point and rounding is half to even.
pub fn steady_parts(region: (usize, usize), hits: &[Hit], n: usize) -> Vec<(usize, usize)> {
    let (s, e) = region;
    let rh: Vec<Hit> = hits
        .iter()
        .filter(|h| {
            let f = h.t * FRAME_HZ;
            s as f64 <= f && f < e as f64
        })
        .copied()
        .collect();
    let env = pulse(&rh, n);
    let env = &env[s..e];
    let beats: Vec<f64> = track_beats(env, beat_period(env))
        .iter()
        .map(|b| b + s as f64)
        .collect();
    let grid = sixteenths(&beats);
    let (Some(&first), Some(&last)) = (grid.first(), grid.last()) else {
        return vec![region];
    };
    let slots: Vec<f64> = (0..grid.len()).map(|i| i as f64).collect();
    let (mut fs, mut ds) = (Vec::new(), Vec::new());
    for h in &rh {
        let f = h.t * FRAME_HZ;
        if first - 2.0 <= f && f <= last + 2.0 {
            let pos = interp(f, &grid, &slots);
            fs.push(f);
            ds.push((pos - pos.round_ties_even()).abs());
        }
    }
    let m = ds.len();
    let mut best: Option<(f64, usize, f64, f64)> = None;
    for k in CHANGE_HITS..=m.saturating_sub(CHANGE_HITS) {
        let (before, after) = (mean(&ds[..k]), mean(&ds[k..]));
        let stat = (after - before).abs() * ((k * (m - k)) as f64 / m as f64).sqrt();
        if best.is_none_or(|(b, ..)| stat > b) {
            best = Some((stat, k, before, after));
        }
    }
    let Some((_, k, before, after)) = best else {
        return vec![region];
    };
    let c = f64::midpoint(fs[k - 1], fs[k]).round_ties_even() as usize;
    let steady = if before < after { (s, c) } else { (c, e) };
    let fits = before.min(after) < STEADY_DEV
        && before.max(after) > LOOSE_DEV
        && steady.1 - steady.0 >= MIN_REGION_FRAMES;
    if !fits {
        return vec![region];
    }
    [(s, c), (c, e)]
        .into_iter()
        .filter(|&p| p == steady || p.1 - p.0 >= MIN_REGION_FRAMES)
        .flat_map(|p| steady_parts(p, hits, n))
        .collect()
}

/// `[0, c0, c0 + c1, ...]`, one longer than the input.
fn prefix_sums(counts: impl Iterator<Item = usize>) -> Vec<usize> {
    let mut sums = vec![0];
    let mut acc = 0;
    for c in counts {
        acc += c;
        sums.push(acc);
    }
    sums
}

/// Half-open `[start, end)` runs of `true`.
fn runs(mask: &[bool]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let mut start = None;
    for (i, &m) in mask.iter().enumerate() {
        match (m, start) {
            (true, None) => start = Some(i),
            (false, Some(s)) => {
                out.push((s, i));
                start = None;
            }
            _ => {}
        }
    }
    if let Some(s) = start {
        out.push((s, mask.len()));
    }
    out
}

/// A velocity-weighted pulse train of `n` frames: each hit adds its velocity
/// at its frame (hits outside `0..n` are skipped), smoothed by a normalised
/// 13-point Gaussian of standard deviation 2 frames.
///
/// Python (`loop.pulse`):
/// ```text
/// env = zeros(n); for h in hits: k = round(h.t * 200); if 0 <= k < n: env[k] += h.vel
/// g = scipy.signal.windows.gaussian(13, 2.0)          # exp(-0.5 * ((i - 6) / 2)^2), i = 0..12
/// return convolve(env, g / g.sum(), "same")           # odd kernel: output i sums env[i-6 ..= i+6] * g
/// ```
pub fn pulse(hits: &[Hit], n: usize) -> Vec<f64> {
    const HALF: usize = 6;
    let mut env = vec![0.0; n];
    for h in hits {
        let k = (h.t * FRAME_HZ).round_ties_even();
        if k >= 0.0 && k < n as f64 {
            env[k as usize] += h.vel;
        }
    }
    let g: Vec<f64> = (0..=2 * HALF)
        .map(|i| (-0.5 * ((i as f64 - HALF as f64) / 2.0).powi(2)).exp())
        .collect();
    let norm: f64 = g.iter().sum();
    (0..n)
        .map(|i| {
            let lo = i.saturating_sub(HALF);
            let hi = (i + HALF).min(n - 1);
            // Kernel index of env[j] is j - i + HALF.
            (lo..=hi).map(|j| env[j] * (g[j + HALF - i] / norm)).sum()
        })
        .collect()
}

/// The beat period in frames, from the pulse train's autocorrelation scored at
/// the beat, half-beat, quarter-beat and two-beat lags, with a log-Gaussian
/// prior around 100 BPM. Candidates run from 70 to 160 BPM in 0.25 steps;
/// the first best wins.
///
/// Python (`loop.beat_period`):
/// ```text
/// e = env - mean(env)
/// ac = full autocorrelation of e at lags 0 .. len(e) - 1; ac /= ac[0] + 1e-12
/// val(lag) = interp(lag, arange(len(ac)), ac)          # linear, held at the ends
/// best, best_p = -inf, 120.0
/// for bpm in 70.0, 70.25, ..., 159.75:
///     p = 60 * 200 / bpm
///     score = val(p) + 0.5 val(p / 2) + 0.25 val(p / 4) + 0.25 val(2 p)
///     score *= exp(-0.5 * (log2(bpm / 100) / 0.5)^2)
///     if score > best: best, best_p = score, p
/// return best_p
/// ```
pub fn beat_period(env: &[f64]) -> f64 {
    if env.is_empty() {
        return 120.0;
    }
    let m = mean(env);
    let e: Vec<f64> = env.iter().map(|v| v - m).collect();
    // The longest lag scored is twice the slowest period, 343 frames, so
    // later lags never change the result; interp holds the last value past
    // the end exactly as it does for the full array.
    let max_lag = (e.len() - 1).min(400);
    let mut ac: Vec<f64> = (0..=max_lag)
        .map(|lag| e.iter().zip(&e[lag..]).map(|(a, b)| a * b).sum())
        .collect();
    let norm = ac[0] + 1e-12;
    for v in &mut ac {
        *v /= norm;
    }
    let lags: Vec<f64> = (0..ac.len()).map(|i| i as f64).collect();
    let val = |lag: f64| interp(lag, &lags, &ac);
    let (mut best, mut best_p) = (f64::NEG_INFINITY, 120.0);
    for i in 0..360 {
        let bpm = 70.0 + 0.25 * f64::from(i);
        let p = 60.0 * FRAME_HZ / bpm;
        let mut score = val(p) + 0.5 * val(p / 2.0) + 0.25 * val(p / 4.0) + 0.25 * val(2.0 * p);
        score *= (-0.5 * ((bpm / 100.0).log2() / 0.5).powi(2)).exp();
        if score > best {
            (best, best_p) = (score, p);
        }
    }
    best_p
}

/// Beat positions in frames (relative to `env`'s start, increasing) by
/// Ellis's dynamic programming with [`TIGHTNESS`].
///
/// Python (`loop.track_beats`):
/// ```text
/// n = len(env); e = env / (std(env) + 1e-12)          # population std
/// score = e.copy(); back = [-1] * n
/// lo, hi = round_half_even(period / 2), round_half_even(2 * period)
/// for t in lo .. n - 1:
///     prev = max(0, t - hi) ..= t - lo                 # skip t when empty
///     cand[p] = score[p] - 100 * ln((t - p) / period)^2
///     k = first argmax of cand
///     score[t] = e[t] + cand[k]; back[t] = prev[k]     # in place: later t see updated scores
/// tail = max(0, n - int(period)) .. n                  # int truncates
/// t = tail.start + first argmax of score[tail]
/// beats = [t]; while back[beats[-1]] >= 0: beats.append(back[beats[-1]])
/// return reversed(beats) as floats
/// ```
pub fn track_beats(env: &[f64], period: f64) -> Vec<f64> {
    let n = env.len();
    if n == 0 {
        return Vec::new();
    }
    let m = mean(env);
    let std = (env.iter().map(|v| (v - m).powi(2)).sum::<f64>() / n as f64).sqrt();
    let e: Vec<f64> = env.iter().map(|v| v / (std + 1e-12)).collect();
    let mut score = e.clone();
    let mut back: Vec<Option<usize>> = vec![None; n];
    let lo = (period / 2.0).round_ties_even() as usize;
    let hi = (2.0 * period).round_ties_even() as usize;
    for t in lo..n {
        let first = t.saturating_sub(hi);
        let Some(last) = t.checked_sub(lo).filter(|&l| l >= first) else {
            continue;
        };
        // Strict `>` keeps the first maximum, as numpy's argmax does.
        let mut best: Option<(usize, f64)> = None;
        for (p, &s) in score.iter().enumerate().take(last + 1).skip(first) {
            let cand = s - TIGHTNESS * ((t - p) as f64 / period).ln().powi(2);
            if best.is_none_or(|(_, b)| cand > b) {
                best = Some((p, cand));
            }
        }
        if let Some((p, c)) = best {
            score[t] = e[t] + c;
            back[t] = Some(p);
        }
    }
    let tail = n.saturating_sub(period as usize);
    let mut t = tail + argmax(&score[tail..]);
    let mut beats = vec![t as f64];
    while let Some(p) = back[t] {
        beats.push(p as f64);
        t = p;
    }
    beats.reverse();
    beats
}

/// The 16th grid in frames: each beat interval split in four, then the last
/// beat. `4 * (len - 1) + 1` points for `len` beats.
///
/// Python (`loop.sixteenths`):
/// ```text
/// [beats[i] + (beats[i + 1] - beats[i]) * q / 4 for i in 0 .. len - 2 for q in 0..3] + [beats[-1]]
/// ```
pub fn sixteenths(beats: &[f64]) -> Vec<f64> {
    let Some(&last) = beats.last() else {
        return Vec::new();
    };
    let mut out = Vec::with_capacity(4 * (beats.len() - 1) + 1);
    for w in beats.windows(2) {
        for q in 0..4 {
            out.push(w[0] + (w[1] - w[0]) * f64::from(q) / 4.0);
        }
    }
    out.push(last);
    out
}

#[cfg(test)]
#[allow(clippy::unreadable_literal)] // reference values pasted from Python
mod tests {
    use super::*;
    use crate::roles::Role;

    fn hit(t: f64, vel: f64) -> Hit {
        Hit {
            sample: 0,
            t,
            dur: 0.0,
            peak_db: 0.0,
            bright_hz: f64::NAN,
            role: Role::Hat,
            low_rise: 0.0,
            vel,
            bright: 0.5,
        }
    }

    fn close(a: f64, b: f64) {
        assert!((a - b).abs() < 1e-9, "{a} vs {b}");
    }

    /// A train at `bpm` with deterministic jitter, as in the Python references.
    fn train(bpm: f64, count: u32, jit: f64) -> Vec<Hit> {
        (0..count)
            .map(|k| {
                let t = f64::from(k) * 60.0 / bpm + (f64::from((k * 7) % 5) - 2.0) * jit;
                hit(t, 0.5 + 0.1 * f64::from((k * 3) % 5))
            })
            .collect()
    }

    fn frames(v: &[f64]) -> Vec<usize> {
        v.iter().map(|&x| x as usize).collect()
    }

    #[test]
    fn pulse_matches_python() {
        let hits = [
            hit(0.0, 0.5),
            hit(0.0, 0.25),
            hit(0.01, 0.75),
            hit(0.011, 0.125),
            hit(0.5, 1.0),
            hit(0.99, 0.5),
            hit(1.2, 0.9),
            hit(-0.5, 0.7),
        ];
        let p = pulse(&hits, 200);
        assert_eq!(p.len(), 200);
        for (i, want) in [
            (0, 0.2557274369389329),
            (1, 0.2863463245313951),
            (2, 0.26554821661681705),
            (8, 0.0019409213728150449),
            (94, 0.0022181958546457657),
            (100, 0.1996756274979211),
            (106, 0.0022181958546457657),
            (192, 0.0011090979273228828),
            (198, 0.09983781374896054),
            (199, 0.08810656139427542),
        ] {
            close(p[i], want);
        }
        close(p.iter().sum(), 2.62291911436629);
    }

    fn region_hits() -> Vec<Hit> {
        let mut ts: Vec<f64> = (0..20).map(|i| 1.0 + 0.25 * f64::from(i)).collect();
        ts.extend((0..12).map(|i| 20.0 + 0.25 * f64::from(i)));
        ts.extend((0..40).map(|i| 30.0 + 0.25 * f64::from(i)));
        ts.extend([59.9, 59.95, 60.5]);
        ts.into_iter().map(|t| hit(t, 1.0)).collect()
    }

    #[test]
    fn beat_regions_match_python() {
        let n = 12100;
        let mut tonal = vec![false; n];
        tonal[6800..7200].fill(true);
        // The 3 s stretch is too short; the long one is cut by the pitch.
        assert_eq!(
            beat_regions(n, &region_hits(), &tonal),
            [(151, 1201), (5951, 6781)]
        );
        // Exactly 80 tonal frames in a window is not more than 0.4.
        let mut tonal = vec![false; n];
        tonal[6800..6880].fill(true);
        assert_eq!(
            beat_regions(n, &region_hits(), &tonal),
            [(151, 1201), (5951, 8001)]
        );
    }

    #[test]
    fn steady_train_at_104_bpm() {
        let env = pulse(&train(104.0, 60, 0.004), 4000);
        let period = beat_period(&env);
        close(period, 115.38461538461539);
        let want = [
            0, 115, 232, 345, 462, 575, 692, 809, 922, 1039, 1152, 1269, 1386, 1499, 1616, 1729,
            1846, 1963, 2076, 2193, 2306, 2423, 2540, 2653, 2770, 2883, 3000, 3117, 3230, 3347,
            3460, 3577, 3694, 3807, 3924,
        ];
        assert_eq!(frames(&track_beats(&env, period)), want);
    }

    #[test]
    fn exact_train_at_128_bpm() {
        let env = pulse(&train(128.0, 50, 0.0), 3000);
        let period = beat_period(&env);
        close(period, 93.9334637964775);
        let want = [
            0, 94, 188, 281, 375, 469, 562, 656, 750, 844, 938, 1031, 1125, 1219, 1312, 1406, 1500,
            1594, 1688, 1781, 1875, 1969, 2062, 2156, 2250, 2344, 2438, 2531, 2625, 2719, 2812,
            2906, 2999,
        ];
        assert_eq!(frames(&track_beats(&env, period)), want);
    }

    #[test]
    fn irregular_train_falls_to_the_prior() {
        let mut x: u64 = 12345;
        let mut t = 0.0;
        let hits: Vec<Hit> = (0..60)
            .map(|k| {
                x = (x * 1_103_515_245 + 12345) % 2_147_483_648;
                t += 0.25 + (x % 1000) as f64 / 1000.0 * 0.9;
                hit(t, 0.5 + 0.1 * f64::from(k % 4))
            })
            .collect();
        let n = (t * 200.0) as usize + 100;
        assert_eq!(n, 8369);
        let env = pulse(&hits, n);
        let period = beat_period(&env);
        close(period, 171.428_571_428_571_42);
        let beats = frames(&track_beats(&env, period));
        assert_eq!(beats.len(), 48);
        assert_eq!(beats[..6], [0, 159, 349, 565, 718, 867]);
        assert_eq!(
            beats[40..],
            [7111, 7297, 7489, 7659, 7836, 7995, 8155, 8326]
        );
    }

    #[test]
    fn silence_gives_the_default_period() {
        close(beat_period(&[0.0; 500]), 171.428_571_428_571_42);
        assert_eq!(beat_period(&[]), 120.0);
    }

    /// 16ths at 88 BPM from 1 s, accented on the beat with a little jitter,
    /// then a roll about 115 ms apart (`ref_split.py` in the sketches'
    /// terms: the same hits, the same expressions).
    fn steady_then_roll(steady: u32, roll: u32) -> (Vec<Hit>, (usize, usize), usize) {
        let six = 60.0 / 88.0 / 4.0;
        let mut hits: Vec<Hit> = (0..steady)
            .map(|k| {
                let t = 1.0 + f64::from(k) * six + (f64::from((k * 7) % 5) - 2.0) * 0.004;
                let accent = if k % 4 == 0 { 0.9 } else { 0.4 };
                hit(t, accent + 0.05 * f64::from((k * 3) % 5))
            })
            .collect();
        let mut t = hits.last().map_or(0.0, |h| h.t);
        for k in 0..roll {
            t += 0.115 + (f64::from((k * 11) % 7) - 3.0) * 0.012;
            hits.push(hit(t, 0.4 + 0.1 * f64::from(k % 4)));
        }
        let s = (hits[0].t * FRAME_HZ) as usize - 10;
        let e = (hits.last().map_or(0.0, |h| h.t) * FRAME_HZ) as usize + 10;
        (hits, (s, e), e + 100)
    }

    #[test]
    fn a_region_ends_where_a_roll_starts() {
        let (hits, region, n) = steady_then_roll(60, 50);
        assert_eq!((region, n), ((188, 3364), 3464));
        assert_eq!(steady_parts(region, &hits, n), [(188, 2194), (2194, 3364)]);
    }

    /// Four hits well off the 16ths, then 56 steady ones (`ref_stumble.py`).
    #[test]
    fn a_stumble_does_not_cut_a_region() {
        let six = 60.0 / 88.0 / 4.0;
        let offs = [0.45, -0.3, 0.35, -0.4];
        let mut hits: Vec<Hit> = (0..4)
            .map(|k| hit(1.0 + f64::from(k) * six + offs[k as usize] * six, 0.6))
            .collect();
        hits.extend((4..60).map(|k| {
            let t = 1.0 + f64::from(k) * six + (f64::from((k * 7) % 5) - 2.0) * 0.004;
            let accent = if k % 4 == 0 { 0.9 } else { 0.4 };
            hit(t, accent + 0.05 * f64::from((k * 3) % 5))
        }));
        // With 4 hits a side allowed, the sketch cuts at frame 313.
        assert_eq!(steady_parts((205, 2222), &hits, 2322), [(205, 2222)]);
    }

    #[test]
    fn a_steady_region_stays_whole() {
        let (hits, region, n) = steady_then_roll(90, 0);
        assert_eq!(steady_parts(region, &hits, n), [(188, 3244)]);
    }

    #[test]
    fn a_region_whose_steady_part_is_short_stays_whole() {
        let (hits, region, n) = steady_then_roll(20, 50);
        assert_eq!(steady_parts(region, &hits, n), [(188, 2001)]);
    }

    #[test]
    fn sixteenths_split_each_beat_in_four() {
        let got = sixteenths(&[10.0, 125.5, 240.0]);
        let want = [
            10.0, 38.875, 67.75, 96.625, 125.5, 154.125, 182.75, 211.375, 240.0,
        ];
        assert_eq!(got.len(), want.len());
        for (g, w) in got.iter().zip(want) {
            close(*g, w);
        }
        assert_eq!(sixteenths(&[3.0]), [3.0]);
    }
}
