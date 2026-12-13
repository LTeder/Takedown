//! core-types §3.7, the parts this crate can state without the renderer:
//! what a ControlTrack becomes in a `.mid` and what the file reads back as.

#[path = "../../core/tests/common/mod.rs"]
mod common;

use common::{ROLE_POOL, rate, std_rate, track};
use proptest::collection::{btree_set, vec};
use proptest::prelude::*;
use proptest::sample::subsequence;
use takedown_core::canonical::{MidiBinding, MpeProfile, RoleMap};
use takedown_core::control::{ControlTrack, Lane, TrackParts};
use takedown_core::hit::RoleName;
use takedown_core::musical::{TempoMap, TempoSegment, TimeMap};
use takedown_core::time::{SampleRate, TimelinePos};
use takedown_midi::{decode, encode, quantise};

/// A valid profile: a bend range, two disjoint lanes (the phrase lane at least
/// three wide, either first), four distinct expression CCs and a role map that
/// leaves some of the track's roles unmapped.
fn profile() -> impl Strategy<Value = MpeProfile> {
    (
        1u8..=96,
        (3u8..=6, 1u8..=9, any::<bool>(), 0u8..=3),
        Just(vec![1u8, 3, 4, 5, 7, 10, 11, 16, 17, 18, 19, 74, 2, 71, 72]).prop_shuffle(),
        (1usize..=8).prop_flat_map(|n| {
            (
                subsequence(ROLE_POOL.to_vec(), n),
                btree_set(0u8..=127, n)
                    .prop_map(|s| s.into_iter().collect::<Vec<_>>())
                    .prop_shuffle(),
            )
        }),
        any::<bool>(),
    )
        .prop_map(
            |(bend, (pw, hw, phrase_first, gap), ccs, (names, keys), unassigned_phrase)| {
                let gap = gap.min(15 - pw - hw);
                let (first, second) = if phrase_first { (pw, hw) } else { (hw, pw) };
                let a = (1, first);
                let b = (first + 1 + gap, first + gap + second);
                let (phrase_channels, hit_channels) = if phrase_first { (a, b) } else { (b, a) };
                let keys = names
                    .iter()
                    .map(|n| RoleName::new(n).expect("pool names"))
                    .zip(keys)
                    .collect::<std::collections::BTreeMap<_, _>>();
                let fallback = keys.keys().next().expect("one role").clone();
                MpeProfile {
                    bend_range_st: bend,
                    phrase_channels,
                    hit_channels,
                    cc_bright: ccs[0],
                    cc_breath: ccs[1],
                    cc_vowel: (ccs[2], ccs[3]),
                    roles: RoleMap { keys, fallback },
                    unassigned: if unassigned_phrase {
                        Lane::Phrase
                    } else {
                        Lane::Hits
                    },
                    ..MpeProfile::default()
                }
            },
        )
}

/// A time map one to three tempo segments long at a PPQ from 24 to 1920,
/// refined until a tick is at most 5 ms; `None` when no refinement works at
/// this rate.
fn time_map(rate: SampleRate) -> impl Strategy<Value = Option<TimeMap>> {
    (
        24u16..=1920,
        vec((1u64..=20_000, 150_000u32..=2_000_000), 3),
        1usize..=3,
        0u64..=40,
    )
        .prop_map(move |(ppq, tail, n, origin)| {
            let mut tick = 0;
            let segments = tail
                .into_iter()
                .take(n)
                .enumerate()
                .map(|(i, (step, us))| {
                    tick += if i == 0 { 0 } else { step };
                    TempoSegment {
                        tick,
                        us_per_quarter: us,
                    }
                })
                .collect::<Vec<_>>();
            let map = TimeMap::new(ppq, TempoMap::try_from(segments).ok()?, origin).ok()?;
            map.exportable_for(rate)
        })
}

fn binding(rate: SampleRate) -> impl Strategy<Value = MidiBinding> {
    (profile(), time_map(rate)).prop_filter_map("no exportable refinement", |(profile, time)| {
        Some(MidiBinding {
            profile,
            time: time?,
        })
    })
}

fn case() -> impl Strategy<Value = (ControlTrack, MidiBinding)> {
    std_rate().prop_flat_map(|r| (track(r), binding(r)))
}

/// Every field compared exactly: curves by bit pattern.
fn bits(p: &TrackParts) -> (Vec<Vec<u32>>, TrackParts) {
    let c = &p.curves;
    let curves = [
        &c.pitch_st,
        &c.amp_db,
        &c.bright,
        &c.breath,
        &c.vowel_x,
        &c.vowel_y,
    ]
    .iter()
    .map(|v| v.iter().map(|x| x.to_bits()).collect())
    .collect();
    let mut rest = p.clone();
    rest.curves = takedown_core::control::Curves {
        pitch_st: vec![],
        amp_db: vec![],
        bright: vec![],
        breath: vec![],
        vowel_x: vec![],
        vowel_y: vec![],
    };
    (curves, rest)
}

/// What a file cannot carry: anchors become `at` and the take is dropped.
fn as_imported(t: ControlTrack) -> TrackParts {
    let mut p = t.into_parts();
    p.take = None;
    for s in &mut p.spans {
        s.anchor = s.on;
    }
    for h in &mut p.hits {
        h.anchor = h.at;
    }
    ControlTrack::new(p).expect("still valid").into_parts()
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(1500))]

    #[test]
    fn decode_of_encode_is_quantise((t, b) in case()) {
        let (q, _) = quantise(&t, &b).expect("quantise");
        let bytes = encode(&t, &b).expect("encode").bytes;
        let got = decode(&bytes, t.rate(), Some(&b)).expect("decode");
        prop_assert_eq!(bits(&got.track.into_parts()), bits(&as_imported(q)));
        prop_assert_eq!(got.binding.profile.bend_range_st, b.profile.bend_range_st);
        prop_assert_eq!(got.binding.time, b.time);
    }

    #[test]
    fn encode_is_a_fixed_point((t, b) in case()) {
        let first = encode(&t, &b).expect("encode").bytes;
        let imported = decode(&first, t.rate(), Some(&b)).expect("decode");
        let second = encode(&imported.track, &imported.binding).expect("re-encode").bytes;
        prop_assert!(first == second);
    }

    #[test]
    fn quantise_is_idempotent((t, b) in case()) {
        let (q, _) = quantise(&t, &b).expect("quantise");
        let (again, report) = quantise(&q, &b).expect("quantise again");
        prop_assert_eq!(bits(&again.into_parts()), bits(&q.into_parts()));
        prop_assert_eq!(report, takedown_core::canonical::QuantiseReport::default());
    }
}

#[test]
fn quantised_positions_sit_on_ticks() {
    // A fixed case for the lattice itself: every boundary is the sample
    // nearest some tick.
    let r = rate(44_100);
    let b = MidiBinding {
        profile: MpeProfile::default(),
        time: TimeMap::new(960, TempoMap::from_bpm(97.0).expect("bpm"), 0).expect("map"),
    };
    let mut runner = proptest::test_runner::TestRunner::default();
    runner
        .run(&track(r), |t| {
            let (q, _) = quantise(&t, &b).expect("quantise");
            for s in q.spans() {
                for p in [s.on, s.off] {
                    let tick = b.time.tick_of_sample(p, r);
                    prop_assert_eq!(b.time.sample_of_tick(tick, r), p);
                }
            }
            for h in q.hits() {
                for p in [h.at.0, h.at.0 + h.dur] {
                    let tick = b.time.tick_of_sample(TimelinePos(p), r);
                    prop_assert!(b.time.sample_of_tick(tick, r).0 == p || p == q.len());
                }
            }
            Ok(())
        })
        .expect("lattice");
}
