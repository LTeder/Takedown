//! The voice's track and its `.mid` describe one performance: the loop's
//! track written as MPE MIDI and read back renders exactly as the track
//! quantised to the file's ticks, and its hits are the rendered loop's hits.
//! Checked on the four arrangements of the drums fixture.

use serde::Deserialize;
use takedown_core::control::ControlTrack;
use takedown_drums::formula::{self, Export, build, loop_track, midi_binding};

#[derive(Deserialize)]
struct Fixture {
    cases: Vec<Case>,
}

#[derive(Deserialize)]
struct Case {
    name: String,
    export: Export,
}

fn cases() -> Vec<Case> {
    let f: Fixture = serde_json::from_str(include_str!("fixtures/formula.json")).unwrap();
    f.cases
}

/// Hits as `(at, role name, velocity, brightness)`.
fn hits(t: &ControlTrack, shift: u64) -> Vec<(u64, String, u8, u8)> {
    t.hits()
        .iter()
        .map(|h| {
            (
                h.at.0 - shift,
                t.roles()[usize::from(h.role)].as_str().to_owned(),
                h.vel.get(),
                h.bright.get(),
            )
        })
        .collect()
}

#[test]
fn a_loop_read_back_from_its_mid_renders_as_its_quantised_track() {
    for case in cases() {
        let ex = &case.export;
        let binding = midi_binding(ex).unwrap();
        let track = loop_track(ex).unwrap();
        let (quantised, report) = takedown_midi::quantise(&track, &binding).unwrap();
        let file = takedown_midi::encode(&track, &binding).unwrap();
        assert_eq!(file.report, report, "{}", case.name);
        let read = takedown_midi::decode(&file.bytes, track.rate(), Some(&binding))
            .unwrap()
            .track;
        let one = build(ex, 1, true).unwrap();
        let from_file = one.with_track(read).render();
        let from_quantised = one.with_track(quantised).render();
        assert_eq!(from_file.len(), from_quantised.len(), "{}", case.name);
        assert!(
            from_file
                .iter()
                .zip(&from_quantised)
                .all(|(a, b)| a.to_bits() == b.to_bits()),
            "{}: the file renders differently from its quantised track",
            case.name
        );
    }
}

#[test]
fn the_mid_holds_the_hits_the_rendered_loop_plays() {
    for case in cases() {
        let ex = &case.export;
        let two = build(ex, 2, true).unwrap();
        let origin = two.origin();
        let played: Vec<_> = hits(two.track(), 0)
            .into_iter()
            .filter(|h| (origin..origin + ex.loop_samples).contains(&h.0))
            .map(|(at, r, v, b)| (at - origin, r, v, b))
            .collect();
        let track = loop_track(ex).unwrap();
        assert_eq!(hits(&track, 0), played, "{}", case.name);
        assert!(track.len() == ex.loop_samples, "{}", case.name);
        // Through the file, every hit stays within half a tick.
        let binding = midi_binding(ex).unwrap();
        let file = takedown_midi::encode(&track, &binding).unwrap();
        let read = takedown_midi::decode(&file.bytes, track.rate(), Some(&binding))
            .unwrap()
            .track;
        let half_tick = f64::from(ex.sr) * 60.0 / ex.bpm / f64::from(formula::MIDI_PPQ) / 2.0;
        let back = hits(&read, 0);
        assert_eq!(back.len(), played.len(), "{}", case.name);
        for (b, p) in back.iter().zip(&played) {
            assert_eq!((&b.1, b.2, b.3), (&p.1, p.2, p.3), "{}", case.name);
            assert!(
                (b.0 as f64 - p.0 as f64).abs() <= half_tick + 1.0,
                "{}: hit at {} read back at {}",
                case.name,
                p.0,
                b.0
            );
        }
    }
}

#[test]
fn an_export_with_a_hit_past_the_loop_is_refused_not_wrapped() {
    let mut ex = cases().remove(0).export;
    let mut late = ex.hits[0].clone();
    late.slot = i64::from(ex.slots) + 3;
    ex.hits.push(late);
    assert!(loop_track(&ex).is_err());
}
