//! The lens's half of the formula voice: a loop found by the Rust lens
//! ([`takedown_lens::Loop`]) to the [`Export`] the voice is built from. Ported
//! from `research/sketches/formula_export.py` (`quantised`, `q7`, `events`,
//! `export`) and the table logic of `research/sketches/palettes/formula.py`
//! (`loop_slots`, `slots_for`, `source`, `tables`).
//!
//! Three steps. Velocity and brightness go to the 7 bits the `ControlTrack`
//! carries, before anything compares them. The roll's relationship to the
//! performance (as played, half-time, double-time, built on the fill) moves
//! each performed 16th to the slots it plays in. Then hits and bass plucks are
//! read back per slot, as the voice's own circular tables would start them.
//!
//! Rounding is half to even throughout, as Python's `round`.

use takedown_lens::{Loop, LoopHit};

use super::{Export, ExportHit, ExportPluck, FORMAT, FormulaParams, SCHEMA_VERSION, STEP};

/// A relationship between the loop and the performance, with the machine
/// settings designed for it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Variant {
    /// The performance as it was.
    AsPlayed,
    /// One bar of the loop becomes two: half the performance, stretched.
    HalfTime,
    /// The performance squeezed into half the loop, played twice.
    DoubleTime,
    /// The performance's last two bars, repeated to fill the loop.
    Fill,
}

/// The relationship part of a [`Variant`] alone (the sketch's `rel` and `off`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rel {
    AsIs,
    /// `off` is the first performed 16th of the half that is kept, for an
    /// 8-bar loop (0 or 64); a shorter loop scales it by `slots / 128`.
    Half {
        off: u32,
    },
    Double,
    Fill,
}

/// The sketch's `BASE`: roll 1, the performance as played.
const BASE: FormulaParams = FormulaParams {
    kick: 0,
    kratio: [3, 2],
    sratio: [3, 2],
    mods: [5, 3],
    kd: 11,
    hatbits: [5, 2],
    bassx: 3,
    mut_: 2,
    bv: 0,
    bl: 6500,
    stut: 1024,
    steps: [8, 6, 4, 3, 2],
    seg: 420,
    reset: 96,
    hold: 1,
    outbits: 0,
    tight: 1.0,
};

impl Variant {
    pub fn rel(self) -> Rel {
        match self {
            Self::AsPlayed => Rel::AsIs,
            Self::HalfTime => Rel::Half { off: 0 },
            Self::DoubleTime => Rel::Double,
            Self::Fill => Rel::Fill,
        }
    }

    /// The machine settings. `DoubleTime` is the double-time roll that was
    /// heard. The sketch draws `HalfTime` and `Fill` from a random generator
    /// (`palettes/formula.py: params`); these are fixed choices, the first
    /// option of each pick and the middle of each integer range, never heard.
    pub fn params(self) -> FormulaParams {
        match self {
            Self::AsPlayed => BASE,
            Self::HalfTime => FormulaParams {
                kick: 2,
                kratio: [5, 4],
                sratio: [6, 5],
                mods: [7, 3],
                hatbits: [4, 3],
                bv: 1,
                bl: 3500,
                stut: 512,
                hold: 2,
                outbits: 2,
                reset: 100,
                ..BASE
            },
            Self::DoubleTime => FormulaParams {
                kick: 1,
                kratio: [5, 3],
                sratio: [8, 5],
                mods: [3, 7],
                kd: 13,
                hatbits: [6, 1],
                bv: 2,
                bl: 4500,
                stut: 341,
                hold: 2,
                outbits: 2,
                tight: 0.55,
                ..BASE
            },
            Self::Fill => FormulaParams {
                kick: 0,
                kratio: [5, 4],
                sratio: [6, 5],
                mods: [7, 5],
                hatbits: [6, 1],
                bv: 1,
                bl: 5000,
                stut: 512,
                steps: [10, 6, 4, 3, 2],
                seg: 430,
                hold: 3,
                outbits: 2,
                ..BASE
            },
        }
    }
}

/// A bass pluck in the loop.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BassIn {
    /// Samples, at the loop's rate.
    pub start: u64,
    pub midi: i64,
    /// 0 to 1.
    pub vel: f64,
}

/// The sketch's `q7`: `max(lo, min(127, round(x * 127)))`.
pub fn q7(x: f64, lo: i64) -> i64 {
    ((x * 127.0).round_ties_even() as i64).clamp(lo, 127)
}

/// A velocity or brightness on the 7-bit grid, as a fraction.
fn on_grid(x: f64, lo: i64) -> f64 {
    q7(x, lo) as f64 / 127.0
}

/// 16ths in the loop: even bar counts of 4 or more; 8 bars is 128.
pub fn loop_slots(loop_samples: u64, sixteenth: f64, sr: u32) -> u32 {
    ((loop_samples as f64 / (sixteenth * f64::from(sr)) / 32.0).round_ties_even() as u32) * 32
}

/// Where a performed hit at 16th `k` plays: the sketch's `slots_for`. `off`
/// is already scaled to `slots`.
fn slots_for(rel: Rel, off: i64, k: i64, slots: i64) -> Vec<i64> {
    match rel {
        Rel::AsIs => vec![k],
        Rel::Half { .. } => {
            if (off..off + slots / 2).contains(&k) {
                vec![2 * (k - off)]
            } else {
                Vec::new()
            }
        }
        Rel::Double => vec![k / 2, k / 2 + slots / 2],
        Rel::Fill => {
            if k >= slots - 32 {
                (0..slots / 32)
                    .map(|j| (k - (slots - 32)) + 32 * j)
                    .collect()
            } else {
                Vec::new()
            }
        }
    }
}

/// For a new 16th `s`: the performed 16th that sounds there, and the age
/// scale (new 16ths per performed 16th) as a fraction: the sketch's `source`.
fn source(rel: Rel, off: i64, s: i64, slots: i64) -> (i64, i64, i64) {
    match rel {
        Rel::AsIs => (s, 1, 1),
        Rel::Half { .. } => (s.div_euclid(2) + off, 2, 1),
        Rel::Double => ((2 * s).rem_euclid(slots), 1, 2),
        Rel::Fill => ((slots - 32) + s.rem_euclid(32), 1, 1),
    }
}

/// "No pluck yet", the sketch's `NONE`.
const NONE: i64 = -100_000;

/// Hits and bass plucks per 16th slot after the roll's remapping, as the
/// sketch's `events` reads them back from the voice's tables. The inputs are
/// already on the 7-bit grid; the louder of two hits that land on one slot
/// wins (the first, on a tie), compared on those values.
///
/// ```text
/// for role in kick, snare, hat:
///     for h in hits of role with 0 <= slot < S:
///         for ns in slots_for(rel, off, h.slot): keep the louder hit at ns
/// ```
///
/// A pluck is where the voice's tables start a note. Where a remapped roll
/// changes the note without one, or moves a note's start, the voice can only
/// re-pluck there: `exact` is false.
pub fn remap(
    hits: &[LoopHit],
    bass: &[BassIn],
    loop_samples: u64,
    sixteenth: f64,
    sr: u32,
    rel: Rel,
) -> (Vec<ExportHit>, Vec<ExportPluck>) {
    let slots = i64::from(loop_slots(loop_samples, sixteenth, sr));
    // The half-time window of the 8-bar loop's second half is the second half
    // of a shorter loop.
    let off = match rel {
        Rel::Half { off } => i64::from(off) * slots / 128,
        _ => 0,
    };
    (
        hit_events(hits, rel, off, slots),
        pluck_events(bass, loop_samples, sixteenth, sr, rel, off, slots),
    )
}

fn hit_events(hits: &[LoopHit], rel: Rel, off: i64, slots: i64) -> Vec<ExportHit> {
    let mut out = Vec::new();
    // Roles in the sketch's string order, which is `Role`'s.
    for role in [
        takedown_lens::Role::Kick,
        takedown_lens::Role::Snare,
        takedown_lens::Role::Hat,
    ] {
        let mut at: Vec<Option<&LoopHit>> = vec![None; slots as usize];
        for h in hits
            .iter()
            .filter(|h| h.role == role && i64::from(h.slot) < slots)
        {
            for ns in slots_for(rel, off, i64::from(h.slot), slots) {
                let cell = &mut at[ns as usize];
                if cell.is_none_or(|c| h.vel > c.vel) {
                    *cell = Some(h);
                }
            }
        }
        for (slot, h) in at.iter().enumerate() {
            if let Some(h) = h {
                out.push(ExportHit {
                    slot: slot as i64,
                    role: role.name().to_owned(),
                    vel: q7(h.vel, 1) as u8,
                    bright: q7(h.bright, 0) as u8,
                });
            }
        }
    }
    out.sort_by(|a, b| (a.slot, &a.role).cmp(&(b.slot, &b.role)));
    out
}

/// Per 16th: the note sounding, where it was plucked and how hard, then read
/// through the roll's remapping.
fn pluck_events(
    bass: &[BassIn],
    loop_samples: u64,
    sixteenth: f64,
    sr: u32,
    rel: Rel,
    off: i64,
    slots: i64,
) -> Vec<ExportPluck> {
    let sx = sixteenth * f64::from(sr);
    let n = slots as usize;
    let mut notes: Vec<BassIn> = bass.to_vec();
    notes.sort_by_key(|b| b.start);
    let again: Vec<BassIn> = notes
        .iter()
        .map(|b| BassIn {
            start: b.start + loop_samples,
            ..*b
        })
        .collect();
    notes.extend(again);

    let mut midi0 = vec![0_i64; n];
    let mut pluck0 = vec![NONE; n];
    let mut vel0 = vec![0.0_f64; n];
    let (mut midi_now, mut cur, mut vel_now) = (45, NONE, 0.7);
    let mut j = 0;
    // The first pass only primes the state: a pluck near the end of the loop
    // still sounds at the start of the repeat.
    for s in 0..2 * slots {
        while j < notes.len() && notes[j].start as f64 <= (s as f64 + 0.5) * sx {
            let b = notes[j];
            (midi_now, cur, vel_now) = (
                b.midi,
                (b.start as f64 / sx).round_ties_even() as i64,
                b.vel,
            );
            j += 1;
        }
        if s >= slots {
            let i = (s - slots) as usize;
            midi0[i] = midi_now;
            pluck0[i] = if cur == NONE { NONE } else { cur - slots };
            vel0[i] = vel_now;
        }
    }

    let mut midi = vec![0_i64; n];
    let mut pluck = vec![NONE; n];
    let mut vel = vec![0.0_f64; n];
    for ns in 0..slots {
        let (src, num, den) = source(rel, off, ns, slots);
        let src = src as usize;
        let i = ns as usize;
        midi[i] = midi0[src];
        vel[i] = vel0[src];
        if pluck0[src] > NONE / 2 {
            let extra = if matches!(rel, Rel::Half { .. }) {
                ns % 2
            } else {
                0
            };
            let age = ((src as i64 - pluck0[src]) * num).div_euclid(den) + extra;
            pluck[i] = ns - age;
        }
    }

    let mut out = Vec::new();
    for s in 0..n {
        let prev = (s + n - 1) % n;
        if pluck[s] == s as i64 || midi[s] != midi[prev] || pluck[s] != pluck[prev] {
            out.push(ExportPluck {
                slot: s as i64,
                midi: midi[s],
                vel: q7(vel[s], 1) as u8,
                exact: pluck[s] == s as i64,
            });
        }
    }
    out
}

/// The whole export for a loop: velocity and brightness to 7 bits, the remap
/// for `variant`, and the header the voice needs. `bass` is the loop's bass
/// plucks (`takedown_lens::bassline`).
pub fn arrange(l: &Loop, bass: &[BassIn], variant: Variant) -> Export {
    let sixteenth = l.sixteenth();
    let hits: Vec<LoopHit> = l
        .hits
        .iter()
        .map(|h| LoopHit {
            vel: on_grid(h.vel, 1),
            bright: on_grid(h.bright, 0),
            ..*h
        })
        .collect();
    let (hits, plucks) = remap(&hits, bass, l.n, sixteenth, l.sample_rate, variant.rel());
    Export {
        format: FORMAT.to_owned(),
        schema_version: SCHEMA_VERSION,
        sr: l.sample_rate,
        bpm: l.bpm,
        sixteenth,
        r: STEP as f64 / sixteenth,
        swing: l.swing.clamp(0.0, 0.5),
        slots: loop_slots(l.n, sixteenth, l.sample_rate),
        loop_samples: l.n,
        params: variant.params(),
        hits,
        plucks,
    }
}

#[cfg(test)]
mod tests {
    use takedown_lens::Role;

    use super::*;

    // Expected values are from the sketch, run in `research/`:
    // `uv run python` with `import formula_export as fe`, `F = fe.load_formula()`.

    #[test]
    fn q7_rounds_half_to_even_and_clamps() {
        // [fe.q7(x, 1) for x in (0.0, 0.25, 0.5, 1.5, -0.2)] == [1, 32, 64, 127, 1]
        let xs = [0.0, 0.25, 0.5, 1.5, -0.2];
        assert_eq!(xs.map(|x| q7(x, 1)), [1, 32, 64, 127, 1]);
        // [fe.q7(x) for x in (0.0, 0.25, 0.5, 1.5, -0.2)] == [0, 32, 64, 127, 0]
        assert_eq!(xs.map(|x| q7(x, 0)), [0, 32, 64, 127, 0]);
        // 0.5 * 127 = 63.5 and 2.5 are ties: to the even neighbour.
        assert_eq!(q7(0.5, 0), 64);
        assert_eq!(q7(2.5 / 127.0, 0), 2);
    }

    #[test]
    fn quantising_a_quantised_value_changes_nothing() {
        for i in 0..=127 {
            let x = i as f64 / 127.0;
            assert_eq!(q7(x, 0), i);
            assert_eq!(on_grid(on_grid(x, 0), 0), on_grid(x, 0));
            assert_eq!(on_grid(on_grid(x, 1), 1), on_grid(x, 1));
        }
        for x in [0.003, 0.2, 0.333, 0.5, 0.987] {
            let once = on_grid(x, 1);
            assert_eq!(on_grid(once, 1), once);
        }
    }

    #[test]
    fn slots_follow_the_loop_length() {
        // fe.F.loop_slots(loop) for 8 bars at 150 BPM, 48 kHz (4,800 samples a 16th)
        assert_eq!(loop_slots(614_400, 0.1, 48_000), 128);
        // and for 4 bars, and for a length between two bar counts (to even)
        assert_eq!(loop_slots(307_200, 0.1, 48_000), 64);
        assert_eq!(loop_slots(4800 * 80, 0.1, 48_000), 64); // 2.5 units: ties to 2
    }

    #[test]
    fn relationships_place_a_hit() {
        // F.slots_for(rel, off, k, S)
        assert_eq!(slots_for(Rel::Double, 0, 101, 128), [50, 114]); // ('double', 0, 101, 128)
        assert_eq!(slots_for(Rel::Half { off: 64 }, 64, 70, 128), [12]); // ('half', 64, 70, 128)
        assert_eq!(slots_for(Rel::Half { off: 64 }, 64, 63, 128).len(), 0);
        assert_eq!(slots_for(Rel::Fill, 0, 100, 128), [4, 36, 68, 100]); // ('fill', 0, 100, 128)
        assert_eq!(slots_for(Rel::Fill, 0, 95, 128).len(), 0);
        assert_eq!(slots_for(Rel::Half { off: 64 }, 32, 40, 64), [16]); // ('half', 32, 40, 64)
        assert_eq!(slots_for(Rel::Fill, 0, 40, 64), [8, 40]); // ('fill', 0, 40, 64)
        assert_eq!(slots_for(Rel::AsIs, 0, 9, 128), [9]);
    }

    #[test]
    fn relationships_say_where_a_16th_comes_from() {
        // F.source(rel, off, s, S)
        assert_eq!(source(Rel::Half { off: 64 }, 64, 5, 128), (66, 2, 1)); // ('half', 64, 5, 128)
        assert_eq!(source(Rel::Double, 0, 70, 128), (12, 1, 2)); // ('double', 0, 70, 128)
        assert_eq!(source(Rel::Fill, 0, 40, 128), (104, 1, 1)); // ('fill', 0, 40, 128)
        assert_eq!(source(Rel::AsIs, 0, 9, 128), (9, 1, 1));
    }

    const SX: f64 = 4800.0; // a 16th at 150 BPM and 48 kHz
    const N: u64 = 614_400; // 128 of them

    /// The sketch's hand-built loop: a hit's velocity and brightness on the
    /// 7-bit grid, as the loop reaches `remap`.
    fn hit(slot: u32, role: Role, vel: f64, bright: f64) -> LoopHit {
        LoopHit {
            sample: (f64::from(slot) * SX) as u64,
            src: 0,
            role,
            vel: on_grid(vel, 1),
            bright: on_grid(bright, 0),
            dur: 0.1,
            slot,
        }
    }

    fn pluck(slot: f64, midi: i64, vel: f64) -> BassIn {
        BassIn {
            start: (slot * SX) as u64,
            midi,
            vel,
        }
    }

    type Summary = (Vec<(i64, char, u8, u8)>, Vec<(i64, i64, u8, bool)>);

    /// `fe.events(F, loop, dict(rel=rel, off=off))` on the same hand-built
    /// loop (`research/sketches/formula_export.py`), as tuples.
    fn run(rel: Rel) -> Summary {
        use Role::{Hat, Kick, Snare};
        let hits = [
            hit(100, Kick, 0.5, 0.3),
            hit(101, Kick, 64.0 / 127.0, 0.9),
            hit(70, Snare, 0.6, 0.3),
            hit(127, Hat, 0.9, 0.0),
            hit(20, Snare, 0.3, 0.2),
            hit(21, Snare, 0.9, 0.6),
            hit(6, Hat, 0.4, 0.2),
            hit(7, Hat, 0.4, 0.7),
            hit(7, Hat, 0.4, 0.1),
        ];
        let bass = [
            pluck(0.0, 40, 0.8),
            pluck(17.2, 43, 0.5),
            pluck(100.0, 36, 0.9),
        ];
        let (h, p) = remap(&hits, &bass, N, 0.1, 48_000, rel);
        (
            h.iter()
                .map(|x| (x.slot, x.role.chars().next().unwrap(), x.vel, x.bright))
                .collect(),
            p.iter().map(|x| (x.slot, x.midi, x.vel, x.exact)).collect(),
        )
    }

    #[test]
    fn as_played_keeps_every_event_where_it_was() {
        let (h, p) = run(Rel::AsIs);
        assert_eq!(
            h,
            [
                (6, 'h', 51, 25),
                (7, 'h', 51, 89), // a tie keeps the first
                (20, 's', 38, 25),
                (21, 's', 114, 76),
                (70, 's', 76, 38),
                (100, 'k', 64, 38),
                (101, 'k', 64, 114),
                (127, 'h', 114, 0),
            ]
        );
        // The pluck at 17.2 16ths belongs to slot 17.
        assert_eq!(
            p,
            [(0, 40, 102, true), (17, 43, 64, true), (100, 36, 114, true)]
        );
    }

    #[test]
    fn half_time_stretches_one_half() {
        let (h, p) = run(Rel::Half { off: 0 });
        assert_eq!(
            h,
            [
                (12, 'h', 51, 25),
                (14, 'h', 51, 89),
                (40, 's', 38, 25),
                (42, 's', 114, 76)
            ]
        );
        assert_eq!(p, [(0, 40, 102, true), (34, 43, 64, true)]);
        let (h, p) = run(Rel::Half { off: 64 });
        assert_eq!(
            h,
            [
                (12, 's', 76, 38),
                (72, 'k', 64, 38),
                (74, 'k', 64, 114),
                (126, 'h', 114, 0)
            ]
        );
        // The note sounding at the window's start was plucked before it: a
        // note change with no pluck, so approximate.
        assert_eq!(p, [(0, 43, 64, false), (72, 36, 114, true)]);
    }

    #[test]
    fn double_time_plays_twice_and_the_louder_hit_wins() {
        let (h, p) = run(Rel::Double);
        assert_eq!(
            h,
            [
                (3, 'h', 51, 25),   // hats at 6 and 7 tie: the first
                (10, 's', 114, 76), // snares at 20 (38) and 21 (114): the louder
                (35, 's', 76, 38),
                (50, 'k', 64, 38),
                (63, 'h', 114, 0),
                (67, 'h', 51, 25),
                (74, 's', 114, 76),
                (99, 's', 76, 38),
                (114, 'k', 64, 38),
                (127, 'h', 114, 0),
            ]
        );
        assert_eq!(
            p,
            [
                (0, 40, 102, true),
                (9, 43, 64, true),
                (50, 36, 114, true),
                (64, 40, 102, true),
                (73, 43, 64, true),
                (114, 36, 114, true),
            ]
        );
    }

    #[test]
    fn fill_repeats_the_last_two_bars() {
        let (h, p) = run(Rel::Fill);
        let kick_hat = |base: i64| {
            [
                (base + 4, 'k', 64, 38),
                (base + 5, 'k', 64, 114),
                (base + 31, 'h', 114, 0),
            ]
        };
        let want: Vec<_> = (0..4).flat_map(|j| kick_hat(32 * j)).collect();
        assert_eq!(h, want);
        assert_eq!(
            p,
            [
                (0, 43, 64, false),
                (4, 36, 114, true),
                (32, 43, 64, false),
                (36, 36, 114, true),
                (64, 43, 64, false),
                (68, 36, 114, true),
                (96, 43, 64, false),
                (100, 36, 114, true),
            ]
        );
    }

    #[test]
    fn no_bass_means_no_plucks() {
        let hits = [hit(3, Role::Kick, 0.5, 0.5)];
        let (h, p) = remap(&hits, &[], N, 0.1, 48_000, Rel::AsIs);
        assert_eq!(h.len(), 1);
        assert_eq!(p.len(), 0);
    }
}
