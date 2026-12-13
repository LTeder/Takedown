//! Hit roles: kick, snare, hat.
//!
//! Ported from `research/sketches/render.py` (`low_rise`, `two_means`,
//! `assign_roles`) and `loop.py` (`hf_ratio`, `split_snare_hat`); measurements
//! in `docs/DECISIONS.md` ("Hit roles", "The snare is the sound on beats 2
//! and 4").
//!
//! Over the whole take, a hit is a kick when it lifts the 60 to 200 Hz band
//! well above that band's floor (the upper of two clusters, if they sit 6 dB
//! apart): low punch, however breathy the rest of the sound. The others split
//! into snare and hat by two clusters of log centroid. Velocity is peak
//! loudness over a 40 dB range below the loudest hit; brightness is the hit's
//! rank within its role.
//!
//! Once a bar exists, the non-kick hits of the loop's region split again by
//! how much of their 1 to 16 kHz energy sits above 8 kHz, at the midpoint
//! between the pattern's backbeat hits and its off-beat 8ths: the snare is
//! whatever lands on beats 2 and 4. Brightness ranks are not recomputed after
//! that split, as in the sketch.

use std::f64::consts::PI;

use realfft::RealFftPlanner;

use crate::events::{Event, Kind};
use crate::stats::{mean, median, percentile};

/// STFT segment length of [`low_rise`], samples.
const STFT_LEN: usize = 2048;
/// The upper cluster of low-band rise is the kicks only if its centre is this
/// far above the lower one's, dB.
const KICK_GAP_DB: f64 = 6.0;
/// Velocity spans this many dB below the loudest hit.
const VELOCITY_RANGE_DB: f64 = 40.0;

/// A hit's role. The order is the sketch's string order ("hat" < "kick" <
/// "snare"), which sorts a pattern's entries.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Role {
    Hat,
    Kick,
    Snare,
}

impl Role {
    pub fn name(self) -> &'static str {
        match self {
            Self::Hat => "hat",
            Self::Kick => "kick",
            Self::Snare => "snare",
        }
    }
}

/// A hit with its role and the features that placed it.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Hit {
    pub sample: u64,
    /// Seconds.
    pub t: f64,
    /// Seconds, as performed ([`Event::dur`]).
    pub dur: f64,
    pub peak_db: f64,
    /// NaN when the attack had no defined centroid.
    pub bright_hz: f64,
    pub role: Role,
    /// How far the hit lifts 60 to 200 Hz above that band's floor, dB.
    pub low_rise: f64,
    /// 0.05 to 1.
    pub vel: f64,
    /// 0 to 1, the hit's rank by centroid within its role (0.5 when alone).
    pub bright: f64,
}

/// How the region's snares and hats were told apart.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Split {
    /// Fewer than two non-kick hits.
    TooFew,
    /// The backbeat and the off-beat 8ths differ by 3 dB or more in high-band
    /// ratio; the boundary is their midpoint.
    Backbeat {
        backbeat_db: f64,
        offbeat_db: f64,
        boundary_db: f64,
    },
    /// Too alike: two clusters of high-band ratio, the darker one the snare.
    Clusters,
}

/// How far each hit lifts the 60 to 200 Hz band above that band's own floor
/// in the take, in dB: the largest band level from the hit to 50 ms after it,
/// minus the band's 10th percentile over the whole take.
///
/// Python (`render.low_rise`), `x` the take at rate `sr`:
/// ```text
/// f, t, s = scipy.signal.stft(x, sr, nperseg=2048, noverlap=2048 - sr // 100, boundary=None, padded=False)
///     # periodic Hann window w[k] = 0.5 - 0.5 cos(2 pi k / 2048); hop = sr // 100;
///     # segment m covers x[m*hop : m*hop + 2048] for every m with m*hop + 2048 <= len(x);
///     # t[m] = (1024 + m*hop) / sr; f[k] = k * sr / 2048; s = rfft(segment * w) / sum(w)
/// level = 10 log10(sum over k with 60 <= f[k] < 200 of |s[k, m]|^2 + 1e-14)   # per segment m
/// floor = numpy.percentile(level, 10)                                         # linear interpolation
/// for each hit sample n:
///     k0 = first m with t[m] >= n / sr          (searchsorted left)
///     k1 = max(k0 + 1, first m with t[m] >= n / sr + 0.05)
///     out = max(level[k0:k1]) - floor if k0 < len(level) else 0
/// ```
/// A take shorter than one segment gives 0 for every hit.
pub fn low_rise(x: &[f32], sample_rate: u32, samples: &[u64]) -> Vec<f64> {
    let sr = f64::from(sample_rate);
    let hop = (sample_rate / 100) as usize;
    if x.len() < STFT_LEN || hop == 0 {
        return vec![0.0; samples.len()];
    }
    let window: Vec<f64> = (0..STFT_LEN)
        .map(|k| 0.5 - 0.5 * (2.0 * PI * k as f64 / STFT_LEN as f64).cos())
        .collect();
    let scale = window.iter().sum::<f64>();
    let band: Vec<usize> = (0..=STFT_LEN / 2)
        .filter(|&k| (60.0..200.0).contains(&bin_hz(k, STFT_LEN, sr)))
        .collect();
    let fft = RealFftPlanner::<f64>::new().plan_fft_forward(STFT_LEN);
    let mut frame = fft.make_input_vec();
    let mut spectrum = fft.make_output_vec();
    let level: Vec<f64> = (0..=(x.len() - STFT_LEN) / hop)
        .map(|m| {
            for ((v, &s), &w) in frame.iter_mut().zip(&x[m * hop..]).zip(&window) {
                *v = f64::from(s) * w;
            }
            fft.process(&mut frame, &mut spectrum)
                .expect("buffers are the planned length");
            let power: f64 = band.iter().map(|&k| (spectrum[k] / scale).norm_sqr()).sum();
            10.0 * (power + 1e-14).log10()
        })
        .collect();
    let floor = percentile(&level, 10.0);
    // Segment m is centred at (1024 + m * hop) / sr; find the first not before `t`.
    let centres: Vec<f64> = (0..level.len())
        .map(|m| (STFT_LEN / 2 + m * hop) as f64 / sr)
        .collect();
    let first_at = |t: f64| centres.partition_point(|&c| c < t);
    samples
        .iter()
        .map(|&n| {
            let t = n as f64 / sr;
            let k0 = first_at(t);
            let k1 = (k0 + 1).max(first_at(t + 0.05)).min(level.len());
            level[k0.min(k1)..k1]
                .iter()
                .copied()
                .reduce(f64::max)
                .map_or(0.0, |peak| peak - floor)
        })
        .collect()
}

/// Two clusters of `v` by 1-D k-means: labels (`true` for the upper centre's
/// cluster) and the two centres, low first.
///
/// Python (`render.two_means`):
/// ```text
/// c = [percentile(v, 25), percentile(v, 75)]                  # linear interpolation
/// repeat up to 100 times:
///     label = index of the nearer centre (ties go to the lower one, index 0)
///     new = [mean of v[label == j] if any, else c[j]  for j in 0, 1]
///     if allclose(new, c): break      # |new - c| <= 1e-8 + 1e-5 * |c| elementwise
///     c = new
/// return label, c
/// ```
/// Note the labels returned are the ones computed against the centres of the
/// last iteration, before `c` would have been replaced. `v` must be non-empty.
pub fn two_means(v: &[f64]) -> (Vec<bool>, [f64; 2]) {
    let mut c = [percentile(v, 25.0), percentile(v, 75.0)];
    let mut label = vec![false; v.len()];
    for _ in 0..100 {
        for (l, &x) in label.iter_mut().zip(v) {
            *l = (x - c[1]).abs() < (x - c[0]).abs();
        }
        let new = [false, true].map(|up| {
            let members: Vec<f64> = v
                .iter()
                .zip(&label)
                .filter(|&(_, &l)| l == up)
                .map(|(&x, _)| x)
                .collect();
            if members.is_empty() {
                c[usize::from(up)]
            } else {
                mean(&members)
            }
        });
        let settled = new
            .iter()
            .zip(&c)
            .all(|(n, o)| (n - o).abs() <= 1e-8 + 1e-5 * o.abs());
        if settled {
            break;
        }
        c = new;
    }
    (label, c)
}

/// Roles, velocity and brightness rank for the events of kind
/// [`crate::Kind::Hit`], in their order. `x` is the take at `sample_rate`.
///
/// Python (`render.assign_roles`), over the hits only:
/// ```text
/// low = low_rise(x, sr, [h.sample for h in hits])
/// label, c = two_means(low)
/// kick = label == upper & (c[1] - c[0] >= 6.0)
/// cent = log2(bright_hz) where bright_hz > 0 (NaN bright_hz is not > 0), else NaN
/// cent = where finite(cent), cent, nanmedian(cent) if any finite else 0.0
/// rest = indices not kick
/// bright = all false; if len(rest) >= 2: bright[rest] = two_means(cent[rest]) upper
/// peak_max = max peak_db over hits
/// role = Kick if kick else (Hat if bright else Snare)
/// vel = clip(1 - (peak_max - peak_db) / 40, 0.05, 1.0)
/// for each role: rank its hits by cent (argsort); bright = rank / (count - 1), or 0.5 if alone
/// ```
/// numpy's default argsort is not stable, so hits with equal `cent` (those
/// given the median for a missing centroid) may rank in another order than
/// the stable sort used here. No hits gives an empty list.
pub fn assign_roles(events: &[Event], x: &[f32], sample_rate: u32) -> Vec<Hit> {
    let hits: Vec<&Event> = events.iter().filter(|e| e.kind == Kind::Hit).collect();
    if hits.is_empty() {
        return Vec::new();
    }
    let samples: Vec<u64> = hits.iter().map(|h| h.sample).collect();
    let low = low_rise(x, sample_rate, &samples);
    let (label, c) = two_means(&low);
    // A cluster of punchy hits only counts as kicks if it stands clear of the rest.
    let separate = c[1] - c[0] >= KICK_GAP_DB;
    let mut cent: Vec<f64> = hits
        .iter()
        .map(|h| {
            if h.bright_hz > 0.0 {
                h.bright_hz.log2()
            } else {
                f64::NAN
            }
        })
        .collect();
    let finite: Vec<f64> = cent.iter().copied().filter(|v| v.is_finite()).collect();
    let fill = if finite.is_empty() {
        0.0
    } else {
        median(&finite)
    };
    for v in &mut cent {
        if !v.is_finite() {
            *v = fill;
        }
    }
    let rest: Vec<usize> = (0..hits.len())
        .filter(|&i| !(separate && label[i]))
        .collect();
    let mut bright = vec![false; hits.len()];
    if rest.len() >= 2 {
        let (up, _) = two_means(&rest.iter().map(|&i| cent[i]).collect::<Vec<_>>());
        for (&i, &u) in rest.iter().zip(&up) {
            bright[i] = u;
        }
    }
    let peak_max = hits
        .iter()
        .map(|h| h.peak_db)
        .fold(f64::NEG_INFINITY, f64::max);
    let mut out: Vec<Hit> = hits
        .iter()
        .enumerate()
        .map(|(i, h)| Hit {
            sample: h.sample,
            t: h.t,
            dur: h.dur,
            peak_db: h.peak_db,
            bright_hz: h.bright_hz,
            role: if separate && label[i] {
                Role::Kick
            } else if bright[i] {
                Role::Hat
            } else {
                Role::Snare
            },
            low_rise: low[i],
            vel: (1.0 - (peak_max - h.peak_db) / VELOCITY_RANGE_DB).clamp(0.05, 1.0),
            bright: 0.5,
        })
        .collect();
    for role in [Role::Hat, Role::Kick, Role::Snare] {
        let mut group: Vec<usize> = (0..out.len()).filter(|&i| out[i].role == role).collect();
        group.sort_by(|&a, &b| cent[a].total_cmp(&cent[b]));
        for (rank, &i) in group.iter().enumerate() {
            if group.len() > 1 {
                out[i].bright = rank as f64 / (group.len() - 1) as f64;
            }
        }
    }
    out
}

/// dB of 8 to 16 kHz energy over 1 to 8 kHz energy in the 80 ms after a hit.
///
/// Python (`loop.hf_ratio`):
/// ```text
/// seg = x[sample : sample + int(0.08 * sr)]          # clipped at the take's end
/// if len(seg) < 64: return 0.0
/// sp = |rfft(seg * hanning(len(seg)))|^2             # symmetric Hann: 0.5 - 0.5 cos(2 pi k / (L - 1))
/// fq = k * sr / L
/// hi = sum sp[8000 <= fq < 16000]; mid = sum sp[1000 <= fq < 8000]
/// return 10 log10((hi + 1e-12) / (mid + 1e-12))
/// ```
pub fn hf_ratio(x: &[f32], sample_rate: u32, sample: u64) -> f64 {
    let sr = f64::from(sample_rate);
    let start = usize::try_from(sample).map_or(x.len(), |s| s.min(x.len()));
    let end = x.len().min(start + (0.08 * sr) as usize);
    let seg = &x[start..end];
    let len = seg.len();
    if len < 64 {
        return 0.0;
    }
    let mut frame: Vec<f64> = seg
        .iter()
        .enumerate()
        .map(|(k, &s)| f64::from(s) * (0.5 - 0.5 * (2.0 * PI * k as f64 / (len - 1) as f64).cos()))
        .collect();
    let fft = RealFftPlanner::<f64>::new().plan_fft_forward(len);
    let mut spectrum = fft.make_output_vec();
    fft.process(&mut frame, &mut spectrum)
        .expect("buffers are the planned length");
    let (mut hi, mut mid) = (0.0, 0.0);
    for (k, s) in spectrum.iter().enumerate() {
        let hz = bin_hz(k, len, sr);
        if (8000.0..16000.0).contains(&hz) {
            hi += s.norm_sqr();
        } else if (1000.0..8000.0).contains(&hz) {
            mid += s.norm_sqr();
        }
    }
    10.0 * ((hi + 1e-12) / (mid + 1e-12)).log10()
}

/// Re-splits the non-kick `hits` into snare and hat by high-band ratio
/// ([`hf_ratio`]). `backbeat` and `offbeat` index `hits`: the pattern's hits
/// on beats 2 and 4 (slot % 8 == 4) and on the off-beat 8ths (slot % 4 == 2),
/// of any role; kicks among them are ignored.
///
/// Python (`loop.split_snare_hat`):
/// ```text
/// rest = hits that are not kicks
/// if len(rest) < 2: return TooFew
/// ratio = hf_ratio of each hit in rest
/// back = [ratio of backbeat hits in rest]; off = [ratio of offbeat hits in rest]
/// if back and off and |median(back) - median(off)| >= 3:
///     mb, mo = median(back), median(off); mid = (mb + mo) / 2
///     for h in rest: h.role = Snare if (ratio[h] < mid) == (mb < mid) else Hat
///     return Backbeat { mb, mo, mid }
/// label, _ = two_means(ratios of rest, in hit order)
/// for h in rest: h.role = Hat if upper else Snare
/// return Clusters
/// ```
pub fn split_snare_hat(
    hits: &mut [Hit],
    backbeat: &[usize],
    offbeat: &[usize],
    x: &[f32],
    sample_rate: u32,
) -> Split {
    let rest: Vec<usize> = (0..hits.len())
        .filter(|&i| hits[i].role != Role::Kick)
        .collect();
    if rest.len() < 2 {
        return Split::TooFew;
    }
    let mut ratio = vec![f64::NAN; hits.len()];
    for &i in &rest {
        ratio[i] = hf_ratio(x, sample_rate, hits[i].sample);
    }
    // Kicks have no ratio, which is how they drop out of both lists.
    let of = |idx: &[usize]| -> Vec<f64> {
        idx.iter()
            .map(|&i| ratio[i])
            .filter(|r| !r.is_nan())
            .collect()
    };
    let (back, off) = (of(backbeat), of(offbeat));
    if !back.is_empty() && !off.is_empty() {
        let (mb, mo) = (median(&back), median(&off));
        if (mb - mo).abs() >= 3.0 {
            let boundary_db = f64::midpoint(mb, mo);
            for &i in &rest {
                let snare = (ratio[i] < boundary_db) == (mb < boundary_db);
                hits[i].role = if snare { Role::Snare } else { Role::Hat };
            }
            return Split::Backbeat {
                backbeat_db: mb,
                offbeat_db: mo,
                boundary_db,
            };
        }
    }
    let (upper, _) = two_means(&rest.iter().map(|&i| ratio[i]).collect::<Vec<_>>());
    for (&i, &u) in rest.iter().zip(&upper) {
        hits[i].role = if u { Role::Hat } else { Role::Snare };
    }
    Split::Clusters
}

/// Frequency of bin `k` of an `n`-point real FFT at `sr`, computed as numpy's
/// `rfftfreq` does so a bin on a band edge falls on the same side.
fn bin_hz(k: usize, n: usize, sr: f64) -> f64 {
    k as f64 * (1.0 / (n as f64 * (1.0 / sr)))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A deterministic stand-in for noise, repeated exactly in the numpy
    /// script the reference values come from.
    fn noise(i: usize) -> f64 {
        let i = i as f64;
        0.01 * (12.9898 * i + 0.37 * i * i / 1000.0).sin()
            + 0.01 * (0.0123 * i + 0.37 * i * i / 1e6).sin()
    }

    /// 1 s at 8 kHz: a 100 Hz burst over samples 2000 to 4000, over noise.
    fn burst() -> Vec<f32> {
        (0..8000)
            .map(|i| {
                let tone = if (2000..4000).contains(&i) {
                    0.5 * (2.0 * PI * 100.0 * i as f64 / 8000.0).sin()
                } else {
                    0.0
                };
                (tone + noise(i)) as f32
            })
            .collect()
    }

    fn near(a: f64, b: f64) {
        assert!((a - b).abs() < 1e-6, "{a} vs {b}");
    }

    #[test]
    fn low_rise_matches_scipy() {
        // scipy.signal.stft on the float64 copy of `burst()`.
        let want = [
            35.026_501_554_608_174,
            98.334_958_054_090_96,
            103.966_063_249_981_24,
            101.850_485_691_634_97,
            -0.114_823_719_505_935_66,
            0.0,
            0.0,
        ];
        let got = low_rise(&burst(), 8000, &[0, 1500, 2500, 3900, 5000, 7000, 7990]);
        for (g, w) in got.iter().zip(want) {
            near(*g, w);
        }
    }

    #[test]
    fn low_rise_of_a_take_shorter_than_a_segment_is_zero() {
        assert_eq!(low_rise(&burst()[..2047], 8000, &[0, 100]), vec![0.0, 0.0]);
        assert_eq!(low_rise(&burst(), 8000, &[]), Vec::<f64>::new());
    }

    /// 1 s at 48 kHz: 3 kHz and 10 kHz tones over noise.
    fn tones() -> Vec<f32> {
        (0..48000)
            .map(|i| {
                let t = i as f64 / 48000.0;
                (0.3 * (2.0 * PI * 3000.0 * t).sin()
                    + 0.1 * (2.0 * PI * 10000.0 * t).sin()
                    + noise(i)) as f32
            })
            .collect()
    }

    #[test]
    fn hf_ratio_matches_numpy() {
        let x = tones();
        let want = [
            -9.505_431_068_059_305,
            -9.537_291_131_646_038,
            -9.525_484_885_714_36,
        ];
        for (&s, w) in [0, 1000, 47000].iter().zip(want) {
            near(hf_ratio(&x, 48000, s), w);
        }
        // Fewer than 64 samples left, or none, or past the end.
        for s in [47990, 48000, 60000] {
            assert_eq!(hf_ratio(&x, 48000, s), 0.0);
        }
    }

    #[test]
    fn two_means_separates_clear_clusters() {
        let (label, c) = two_means(&[1.0, 1.1, 0.9, 10.0, 10.2, 9.8]);
        assert_eq!(label, [false, false, false, true, true, true]);
        near(c[0], 1.0);
        near(c[1], 10.0);
    }

    #[test]
    fn two_means_of_equal_values_is_one_cluster() {
        let (label, c) = two_means(&[5.0; 4]);
        assert_eq!(label, [false; 4]);
        assert_eq!(c, [5.0, 5.0]);
    }

    #[test]
    fn two_means_of_two_values_splits_them() {
        let (label, c) = two_means(&[9.0, 1.0]);
        assert_eq!(label, [true, false]);
        assert_eq!(c, [1.0, 9.0]);
    }

    #[test]
    fn two_means_starts_from_the_quartiles() {
        // Both quartiles are 0, so both centres start there and the tie sends
        // every hit low. The upper centre then keeps its 0 while the lower one
        // moves to 1.25, so the zeros are nearer the "upper" centre and the
        // outlier takes the other: the centres come out reversed, as in numpy.
        let (label, c) = two_means(&[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0]);
        assert_eq!(label, [true, true, true, true, true, true, true, false]);
        assert_eq!(c, [10.0, 0.0]);
        // Quartiles 1 and 3; the 2 is a tie and goes low.
        let (label, c) = two_means(&[0.0, 1.0, 2.0, 3.0, 100.0]);
        assert_eq!(label, [false, false, false, false, true]);
        near(c[0], 1.5);
        near(c[1], 100.0);
    }

    fn event(sample: u64, peak_db: f64, bright_hz: f64, kind: Kind) -> Event {
        Event {
            sample,
            t: sample as f64 / 8000.0,
            dur: 0.1,
            peak_db,
            bright_hz,
            tilt: f64::NAN,
            strength: 2.0,
            rise_db: 30.0,
            kind,
        }
    }

    fn hit(sample: u64, role: Role) -> Hit {
        Hit {
            sample,
            t: sample as f64 / 48000.0,
            dur: 0.1,
            peak_db: 0.0,
            bright_hz: 1000.0,
            role,
            low_rise: 0.0,
            vel: 1.0,
            bright: 0.5,
        }
    }

    #[test]
    fn assign_roles_finds_kicks_only_when_the_clusters_are_6_db_apart() {
        let x = burst();
        // Low rise 104, 102 and 0 (x3): two clusters 100 dB apart.
        let events = [
            event(2500, 0.0, 300.0, Kind::Hit),
            event(3900, 0.0, 300.0, Kind::Hit),
            event(7000, 0.0, 300.0, Kind::Hit),
            event(7000, 0.0, 6000.0, Kind::Hit),
            event(7000, 0.0, 300.0, Kind::Accent),
        ];
        let hits = assign_roles(&events, &x, 8000);
        assert_eq!(hits.len(), 4, "only the hits");
        let roles: Vec<Role> = hits.iter().map(|h| h.role).collect();
        assert_eq!(roles, [Role::Kick, Role::Kick, Role::Snare, Role::Hat]);
        assert!(hits[0].low_rise > 100.0);
        // The same take, but only hits whose low rise is -0.11 or 0: no kicks.
        let events = [
            event(5000, 0.0, 300.0, Kind::Hit),
            event(7000, 0.0, 6000.0, Kind::Hit),
            event(7000, 0.0, 300.0, Kind::Hit),
            event(5000, 0.0, 6000.0, Kind::Hit),
        ];
        let hits = assign_roles(&events, &x, 8000);
        assert!(hits.iter().all(|h| h.role != Role::Kick));
        assert_eq!(hits[1].role, Role::Hat);
        assert_eq!(hits[2].role, Role::Snare);
    }

    #[test]
    fn assign_roles_fills_a_missing_centroid_with_the_median() {
        // Three kicks-free hits at 300 Hz, two at 6 kHz, one with no centroid:
        // it takes the median, 300 Hz, and so lands with the snares.
        let events: Vec<Event> = [300.0, 300.0, 300.0, 6000.0, 6000.0, f64::NAN]
            .iter()
            .map(|&hz| event(7000, 0.0, hz, Kind::Hit))
            .collect();
        let hits = assign_roles(&events, &burst(), 8000);
        let roles: Vec<Role> = hits.iter().map(|h| h.role).collect();
        assert_eq!(
            roles,
            [
                Role::Snare,
                Role::Snare,
                Role::Snare,
                Role::Hat,
                Role::Hat,
                Role::Snare
            ]
        );
    }

    #[test]
    fn assign_roles_scales_velocity_and_ranks_brightness_within_a_role() {
        let events = [
            event(7000, 0.0, 6000.0, Kind::Hit),
            event(7000, -20.0, 300.0, Kind::Hit),
            event(7000, -100.0, 400.0, Kind::Hit),
            event(7000, -10.0, 8000.0, Kind::Hit),
            event(7000, -10.0, 350.0, Kind::Hit),
        ];
        let hits = assign_roles(&events, &burst(), 8000);
        let vel: Vec<f64> = hits.iter().map(|h| h.vel).collect();
        for (v, w) in vel.iter().zip([1.0, 0.5, 0.05, 0.75, 0.75]) {
            near(*v, w);
        }
        // Snares 300, 400, 350 Hz rank 0, 1, 0.5; hats 6000 and 8000 Hz rank 0 and 1.
        let roles: Vec<Role> = hits.iter().map(|h| h.role).collect();
        assert_eq!(
            roles,
            [Role::Hat, Role::Snare, Role::Snare, Role::Hat, Role::Snare]
        );
        let bright: Vec<f64> = hits.iter().map(|h| h.bright).collect();
        assert_eq!(bright, [0.0, 0.0, 1.0, 1.0, 0.5]);
        // A lone hit of a role sits in the middle.
        let hits = assign_roles(&events[..1], &burst(), 8000);
        assert_eq!(hits[0].bright, 0.5);
        assert_eq!(assign_roles(&[], &burst(), 8000), Vec::<Hit>::new());
    }

    /// Six 0.1 s stretches at 48 kHz alternating a dark 3 kHz tone and a
    /// bright 10 kHz one, a hit at the start of each, and a kick in the first.
    fn stretches() -> (Vec<f32>, Vec<Hit>) {
        let x = (0..6 * 4800)
            .map(|i| {
                let hz = if (i / 4800) % 2 == 0 { 3000.0 } else { 10000.0 };
                (0.3 * (2.0 * PI * hz * i as f64 / 48000.0).sin()) as f32
            })
            .collect();
        let mut hits: Vec<Hit> = (0..6).map(|j| hit(j * 4800, Role::Hat)).collect();
        hits.push(hit(0, Role::Kick));
        (x, hits)
    }

    fn roles_of(hits: &[Hit]) -> Vec<Role> {
        hits.iter().map(|h| h.role).collect()
    }

    use Role::{Hat, Kick, Snare};

    #[test]
    fn split_by_backbeat_when_the_backbeat_is_darker() {
        let (x, mut hits) = stretches();
        let split = split_snare_hat(&mut hits, &[0, 2, 6], &[1, 3], &x, 48000);
        assert_eq!(roles_of(&hits), [Snare, Hat, Snare, Hat, Snare, Hat, Kick]);
        let Split::Backbeat {
            backbeat_db,
            offbeat_db,
            boundary_db,
        } = split
        else {
            panic!("{split:?}");
        };
        near(backbeat_db, hf_ratio(&x, 48000, 0));
        near(offbeat_db, hf_ratio(&x, 48000, 4800));
        near(boundary_db, f64::midpoint(backbeat_db, offbeat_db));
        assert!(backbeat_db < boundary_db);
    }

    #[test]
    fn split_by_backbeat_when_the_backbeat_is_brighter() {
        let (x, mut hits) = stretches();
        let split = split_snare_hat(&mut hits, &[1, 3], &[0, 2], &x, 48000);
        assert!(matches!(split, Split::Backbeat { .. }));
        assert_eq!(roles_of(&hits), [Hat, Snare, Hat, Snare, Hat, Snare, Kick]);
    }

    #[test]
    fn split_falls_back_to_clusters_when_backbeat_and_offbeats_are_alike() {
        let (x, mut hits) = stretches();
        // Both lists are dark hits: the same ratio, well under 3 dB apart.
        let split = split_snare_hat(&mut hits, &[0, 2], &[4], &x, 48000);
        assert_eq!(split, Split::Clusters);
        assert_eq!(roles_of(&hits), [Snare, Hat, Snare, Hat, Snare, Hat, Kick]);
        // An empty list does the same.
        let (x, mut hits) = stretches();
        assert_eq!(
            split_snare_hat(&mut hits, &[1], &[], &x, 48000),
            Split::Clusters
        );
    }

    #[test]
    fn split_leaves_kicks_and_needs_two_other_hits() {
        let (x, mut hits) = stretches();
        hits.truncate(1);
        hits.push(hit(0, Kick));
        hits.push(hit(0, Kick));
        let before = hits.clone();
        assert_eq!(
            split_snare_hat(&mut hits, &[0], &[1], &x, 48000),
            Split::TooFew
        );
        assert_eq!(hits, before);
        assert_eq!(split_snare_hat(&mut [], &[], &[], &x, 48000), Split::TooFew);
    }
}
