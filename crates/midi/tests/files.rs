//! Hand-checked files: the bytes of a tiny export, the pipeline's own case
//! (a bass pluck and three drums), and files other software writes.

use std::collections::BTreeMap;

use takedown_core::canonical::{MidiBinding, MpeProfile, QuantiseReport, RoleMap};
use takedown_core::control::{
    ControlTrack, Curves, GateSpan, HitEvent, Link, TrackParts, U7, Velocity,
};
use takedown_core::hit::RoleName;
use takedown_core::musical::{TempoMap, TimeMap};
use takedown_core::time::{SampleRate, TimelinePos, frames_covering};
use takedown_midi::{MidiError, decode, encode};

fn rate(hz: u32) -> SampleRate {
    SampleRate::new(hz).expect("rate")
}

fn role(s: &str) -> RoleName {
    RoleName::new(s).expect("role")
}

fn flat_curves(frames: u64) -> Curves {
    let n = frames as usize;
    Curves {
        pitch_st: vec![60.0; n],
        amp_db: vec![-120.0; n],
        bright: vec![0.0; n],
        breath: vec![0.0; n],
        vowel_x: vec![0.0; n],
        vowel_y: vec![0.0; n],
    }
}

fn vel(v: u8) -> Velocity {
    Velocity::new(v).expect("velocity")
}

fn u7(v: u8) -> U7 {
    U7::new(v).expect("7-bit")
}

fn hit(at: u64, dur: u64, role: u8, v: u8) -> HitEvent {
    HitEvent {
        at: TimelinePos(at),
        anchor: TimelinePos(at),
        dur,
        role,
        vel: vel(v),
        bright: u7(64),
        breath: u7(32),
        mouth: u7(16),
    }
}

/// An SMF from raw track bodies (each already ending in its own end-of-track).
fn smf(format: u16, ppq: u16, tracks: &[&[u8]]) -> Vec<u8> {
    let mut out = b"MThd".to_vec();
    out.extend_from_slice(&6u32.to_be_bytes());
    out.extend_from_slice(&format.to_be_bytes());
    out.extend_from_slice(&(tracks.len() as u16).to_be_bytes());
    out.extend_from_slice(&ppq.to_be_bytes());
    for t in tracks {
        out.extend_from_slice(b"MTrk");
        out.extend_from_slice(&(t.len() as u32).to_be_bytes());
        out.extend_from_slice(t);
    }
    out
}

#[test]
fn a_tiny_file_checked_byte_for_byte() {
    let r = rate(48_000);
    let track = ControlTrack::new(TrackParts {
        rate: r,
        len: 4_800,
        take: None,
        roles: vec![role("kick")],
        curves: flat_curves(frames_covering(4_800, r)),
        spans: vec![],
        hits: vec![hit(2_400, 1_200, 0, 100)],
    })
    .expect("track");
    // Phrase on channels 1-3, one hit channel: four member channels.
    let profile = MpeProfile {
        hit_channels: (4, 4),
        ..MpeProfile::default()
    };
    let b = MidiBinding {
        profile,
        time: TimeMap::new(960, TempoMap::constant(500_000).expect("tempo"), 0).expect("map"),
    };
    // 48 kHz at 960 PPQ and 120 BPM is 25 samples a tick: the hit is ticks 96..144, the end 192.
    let mut expected = b"MThd\0\0\0\x06\0\x01\0\x02\x03\xC0".to_vec();
    let mut conductor = vec![0x00, 0xFF, 0x58, 0x04, 0x04, 0x02, 0x18, 0x08];
    conductor.extend([0x00, 0xFF, 0x7F, 22, 0x7D, b'T', b'K', b'D', b'N', 1]);
    conductor.extend(4_800u64.to_be_bytes());
    conductor.extend(0u64.to_be_bytes());
    conductor.extend([0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20]);
    conductor.extend([0x81, 0x40, 0xFF, 0x2F, 0x00]); // tick 192
    expected.extend(b"MTrk");
    expected.extend((conductor.len() as u32).to_be_bytes());
    expected.extend(conductor);
    let mut perf = Vec::new();
    // The MCM (RPN 6: four member channels), then RPN 0 = 48 semitones on each.
    perf.extend([
        0x00, 0xB0, 101, 0, 0x00, 0xB0, 100, 6, 0x00, 0xB0, 6, 4, 0x00, 0xB0, 38, 0,
    ]);
    for ch in 1..=4u8 {
        let status = 0xB0 | ch;
        perf.extend([0x00, status, 101, 0, 0x00, status, 100, 0]);
        perf.extend([0x00, status, 6, 48, 0x00, status, 38, 0]);
    }
    // Tick 96: brightness, breath, pressure (mouth), then the kick on channel 5.
    perf.extend([
        0x60, 0xB4, 74, 64, 0x00, 0xB4, 2, 32, 0x00, 0xD4, 16, 0x00, 0x94, 36, 100,
    ]);
    perf.extend([0x30, 0x84, 36, 64]); // tick 144
    perf.extend([0x30, 0xFF, 0x2F, 0x00]); // tick 192
    expected.extend(b"MTrk");
    expected.extend((perf.len() as u32).to_be_bytes());
    expected.extend(perf);

    let got = encode(&track, &b).expect("encode");
    assert_eq!(got.bytes, expected);
    assert_eq!(got.report, QuantiseReport::default());
}

/// The pipeline's case: roles hat, kick, snare with kick 36, snare 38, hat 42
/// and perc 56 as the fallback; a flat curve set but for pitch, which is flat
/// over each bass pluck; spans Detached then Retrigger.
fn pipeline(hz: u32) -> (ControlTrack, MidiBinding) {
    let r = rate(hz);
    let len = 4 * u64::from(hz);
    let frames = frames_covering(len, r);
    let s = |sec: f64| (sec * f64::from(hz)).round() as u64;
    let spans = vec![
        GateSpan {
            on: TimelinePos(s(0.5)),
            off: TimelinePos(s(1.0)),
            anchor: TimelinePos(s(0.5)),
            vel: vel(90),
            link: Link::Detached,
        },
        GateSpan {
            on: TimelinePos(s(1.0)),
            off: TimelinePos(s(1.5)),
            anchor: TimelinePos(s(1.0)),
            vel: vel(80),
            link: Link::Retrigger,
        },
        GateSpan {
            on: TimelinePos(s(2.0)),
            off: TimelinePos(s(2.75)),
            anchor: TimelinePos(s(2.0)),
            vel: vel(100),
            link: Link::Detached,
        },
    ];
    let mut curves = flat_curves(frames);
    for (sp, p) in spans.iter().zip([36.0, 41.0, 45.0]) {
        let f = |t: TimelinePos| (t.0 * 200 / u64::from(hz)) as usize;
        for k in f(sp.on)..f(sp.off) {
            curves.pitch_st[k] = p;
            curves.amp_db[k] = -12.0;
        }
    }
    let track = ControlTrack::new(TrackParts {
        rate: r,
        len,
        take: None,
        roles: vec![role("hat"), role("kick"), role("snare")],
        curves,
        spans,
        hits: vec![
            hit(s(0.0), s(0.1), 1, 120),
            hit(s(0.5), s(0.1), 0, 70),
            hit(s(1.0), s(0.2), 2, 110),
            hit(s(1.0), s(0.1), 1, 127),
        ],
    })
    .expect("track");
    let keys: BTreeMap<_, _> = [("kick", 36), ("snare", 38), ("hat", 42), ("perc", 56)]
        .into_iter()
        .map(|(n, k)| (role(n), k))
        .collect();
    let profile = MpeProfile {
        roles: RoleMap {
            keys,
            fallback: role("perc"),
        },
        ..MpeProfile::default()
    };
    let time = TimeMap::new(960, TempoMap::from_bpm(100.0).expect("bpm"), 0).expect("map");
    (track, MidiBinding { profile, time })
}

/// (tick, status, data bytes) of every channel message, by scanning the
/// performance track of a file this crate wrote (no running status).
fn messages(bytes: &[u8]) -> Vec<(u64, u8, Vec<u8>)> {
    let mut at = 14;
    let mut tracks = Vec::new();
    while at + 8 <= bytes.len() {
        let len = u32::from_be_bytes(bytes[at + 4..at + 8].try_into().unwrap()) as usize;
        tracks.push(&bytes[at + 8..at + 8 + len]);
        at += 8 + len;
    }
    let (body, mut out, mut i, mut tick) = (tracks[1], Vec::new(), 0, 0u64);
    while i < body.len() {
        let mut delta = 0u64;
        loop {
            let b = body[i];
            i += 1;
            delta = delta << 7 | u64::from(b & 0x7F);
            if b & 0x80 == 0 {
                break;
            }
        }
        tick += delta;
        let status = body[i];
        if status == 0xFF {
            break;
        }
        let n = if matches!(status & 0xF0, 0xC0 | 0xD0) {
            1
        } else {
            2
        };
        out.push((tick, status, body[i + 1..=i + n].to_vec()));
        i += n + 1;
    }
    out
}

#[test]
fn the_pipeline_case_exports_drums_on_keys_and_plucks_on_phrase_channels() {
    for hz in [48_000, 44_100] {
        let (track, b) = pipeline(hz);
        let got = encode(&track, &b).expect("encode");
        assert_eq!(
            got.report,
            QuantiseReport::default(),
            "nothing to quantise away at {hz}"
        );
        let msgs = messages(&got.bytes);
        let ons: Vec<_> = msgs.iter().filter(|m| m.1 & 0xF0 == 0x90).collect();
        let hit_keys: Vec<u8> = ons
            .iter()
            .filter(|m| (4..=15).contains(&(m.1 & 15)))
            .map(|m| m.2[0])
            .collect();
        assert_eq!(
            hit_keys,
            [36, 42, 36, 38],
            "kick, hat, kick and snare by start, on hit channels"
        );
        let plucks: Vec<_> = ons
            .iter()
            .filter(|m| (1..=3).contains(&(m.1 & 15)))
            .collect();
        assert_eq!(plucks.len(), 3, "one MPE note per span");
        assert_eq!(
            plucks.iter().map(|m| m.2[0]).collect::<Vec<_>>(),
            [36, 41, 45]
        );
        assert_eq!(
            plucks.iter().map(|m| m.2[1]).collect::<Vec<_>>(),
            [90, 80, 100]
        );
        // Flat pitches sit on their keys: every bend on a phrase channel is centred.
        let bends: Vec<_> = msgs.iter().filter(|m| m.1 & 0xF0 == 0xE0).collect();
        assert!(!bends.is_empty() && bends.iter().all(|m| m.2 == [0x00, 0x40]));
        // The retriggered pluck abuts the one before it on another channel.
        let first_off = msgs
            .iter()
            .find(|m| m.1 & 0xF0 == 0x80 && m.2[0] == 36 && (1..=3).contains(&(m.1 & 15)))
            .unwrap();
        assert_eq!(first_off.0, plucks[1].0, "retrigger abuts");
        assert_ne!(first_off.1 & 15, plucks[1].1 & 15);

        let back = decode(&got.bytes, track.rate(), Some(&b)).expect("decode");
        assert_eq!(back.track.roles(), track.roles());
        assert_eq!(back.track.spans().len(), 3);
        assert_eq!(back.track.spans()[1].link, Link::Retrigger);
        assert_eq!(back.track.hits().len(), 4);
        assert_eq!(back.track.curves().pitch_st[250], 41.0); // 1.25 s, inside the second pluck
    }
}

/// A non-integer pitch rides on the bend and reads back within a step.
#[test]
fn a_bent_pluck_reads_back_within_one_bend_step() {
    let (track, b) = pipeline(48_000);
    let mut parts = track.into_parts();
    for p in &mut parts.curves.pitch_st[100..200] {
        *p = 36.3;
    }
    let track = ControlTrack::new(parts).unwrap();
    let back = decode(&encode(&track, &b).unwrap().bytes, track.rate(), Some(&b)).unwrap();
    let got = back.track.curves().pitch_st[150];
    assert!((got - 36.3).abs() <= 48.0 / 8192.0, "{got}");
}

fn perf_file(events: &[u8]) -> Vec<u8> {
    let mut body = events.to_vec();
    body.extend([0x00, 0xFF, 0x2F, 0x00]);
    smf(0, 960, &[&body])
}

#[test]
fn a_plain_file_without_an_mcm_bends_two_semitones() {
    // Channel 2 (phrase lane): pressure and full bend up, then middle C for 960 ticks.
    let file = perf_file(&[
        0x00, 0xE1, 0x7F, 0x7F, 0x00, 0xD1, 0x7F, 0x00, 0x91, 60, 100, 0x87, 0x40, 0x81, 60, 0,
    ]);
    let got = decode(&file, rate(48_000), None).expect("plain file");
    assert_eq!(got.binding.profile.bend_range_st, 2);
    let want = 60.0 + 2.0 * 8191.0 / 8192.0;
    // Plain MIDI at 120 BPM: 960 ticks is half a second; frame 50 is inside it.
    let pitch = got.track.curves().pitch_st[50];
    assert!((pitch - want).abs() < 0.01, "{pitch} vs {want}");
    assert_eq!(got.track.spans().len(), 1);
    assert_eq!(got.track.spans()[0].vel, vel(100));
}

#[test]
fn running_status_meta_and_sysex_are_read() {
    let file = perf_file(&[
        0x00, 0xFF, 0x01, 0x03, b'a', b'b', b'c', // text meta
        0x00, 0xF0, 0x03, 0x01, 0x02, 0xF7, // sysex
        0x00, 0x99, 36, 100, // note on, channel 10: sets running status
        0x81, 0x40, 36, 0, // running status: a note-on with velocity 0 ends it
        0x00, 38, 90, // running status: snare on
        0x81, 0x40, 38, 0,
    ]);
    let got = decode(&file, rate(48_000), None).expect("file");
    let t = got.track;
    assert_eq!(t.roles(), [role("kick"), role("snare")]);
    assert_eq!(t.hits().len(), 2);
    // 192 ticks at 120 BPM and 960 PPQ: 25 samples a tick.
    assert_eq!((t.hits()[0].at.0, t.hits()[0].dur), (0, 4_800));
    assert_eq!((t.hits()[1].at.0, t.hits()[1].dur), (4_800, 4_800));
    assert_eq!(t.hits()[1].vel, vel(90));
}

#[test]
fn orphan_note_offs_are_ignored() {
    let file = perf_file(&[
        0x00, 0x89, 36, 64, // an off with no on
        0x00, 0x99, 38, 100, 0x60, 0x89, 38, 64, //  a note
        0x00, 0x89, 38, 64, // and a second off for it
    ]);
    let got = decode(&file, rate(48_000), None).expect("file");
    assert_eq!(got.track.hits().len(), 1);
    assert_eq!(got.track.roles(), [role("snare")]);
    assert_eq!(got.track.hits()[0].dur, 96 * 25);
}

#[test]
fn bad_files_say_what_is_wrong() {
    let r = rate(48_000);
    assert_eq!(
        decode(b"RIFF0000", r, None).unwrap_err(),
        MidiError::NotMidi
    );
    assert_eq!(decode(b"", r, None).unwrap_err(), MidiError::NotMidi);
    let mut f = perf_file(&[0x00, 0x99, 36, 100]);
    f.truncate(f.len() - 6);
    assert_eq!(decode(&f, r, None).unwrap_err(), MidiError::Truncated);
    let mut f = perf_file(&[]);
    f[9] = 2;
    assert!(matches!(
        decode(&f, r, None).unwrap_err(),
        MidiError::Unsupported(_)
    ));
    let mut f = perf_file(&[]);
    f[12] = 0xE7;
    assert!(matches!(
        decode(&f, r, None).unwrap_err(),
        MidiError::Unsupported(_)
    ));
    assert!(matches!(
        decode(&perf_file(&[0x00, 0x40, 0x40]), r, None).unwrap_err(),
        MidiError::Malformed(_)
    ));
}

fn vlq(mut n: u32) -> Vec<u8> {
    let mut out = vec![(n & 0x7F) as u8];
    n >>= 7;
    while n > 0 {
        out.insert(0, (n & 0x7F) as u8 | 0x80);
        n >>= 7;
    }
    out
}

#[test]
fn a_file_longer_than_an_hour_is_refused() {
    // One kick, then the end of the track `seconds` in: 1920 ticks a second at
    // 120 BPM and 960 PPQ.
    let ending = |seconds: u32| {
        let mut body = vec![0x00, 0x99, 36, 100, 0x60, 0x89, 36, 64];
        body.extend(vlq(seconds * 1920));
        body.extend([0xFF, 0x2F, 0x00]);
        smf(0, 960, &[&body])
    };
    let r = rate(48_000);
    let got = decode(&ending(3599), r, None).expect("just under an hour");
    assert!(got.track.len() >= 3599 * 48_000, "{}", got.track.len());
    assert_eq!(
        decode(&ending(3601), r, None).unwrap_err(),
        MidiError::TooLong
    );
}

#[test]
fn a_binding_that_cannot_be_written_is_refused() {
    let (track, mut b) = pipeline(48_000);
    b.profile.bend_range_st = 0;
    let e = encode(&track, &b).unwrap_err();
    assert!(matches!(e, MidiError::Profile(_)), "{e}");
    // 960 PPQ at 10 BPM is a 6.25 ms tick.
    let (track, mut b) = pipeline(48_000);
    b.time = TimeMap::new(960, TempoMap::from_bpm(10.0).unwrap(), 0).unwrap();
    let e = encode(&track, &b).unwrap_err();
    assert!(matches!(e, MidiError::Time(_)), "{e}");
    assert!(e.to_string().contains("exportable_for"));
}
