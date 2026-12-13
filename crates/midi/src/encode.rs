//! `encode`: the quantised track as a Standard MIDI File.
//!
//! Rules that survive a DAW edit (core-types §2.16):
//! - MCM and RPN 0 go out at tick 0.
//! - The lane is the channel range. A channel is reused only after its
//!   previous note ended strictly earlier, so a new note never lands on a
//!   channel still carrying expression for the old one.
//! - Legato is a one-tick overlap, Retrigger abuts, Detached leaves a gap.
//! - A note's initial expression goes before its note-on; after that a
//!   frame's value goes out at that frame's tick only if it changed.
//! - Within a tick, order is: expression changes, note-offs, initial
//!   expression, note-ons (so an abutting note retriggers cleanly).

use takedown_core::canonical::{MidiBinding, MpeProfile, QuantiseReport};
use takedown_core::control::{ControlTrack, Link};
use takedown_core::time::control_index;
use takedown_core::views::{hit_view, note_view};

use crate::error::MidiError;
use crate::lattice::{Vals, Wire, wire_of_vals};
use crate::quantise::{Grid, quantise};
use crate::smf::{TrackWriter, header, takedown_meta};

/// A file and what quantising it changed.
#[derive(Clone, Debug)]
pub struct Encoded {
    pub bytes: Vec<u8>,
    pub report: QuantiseReport,
}

const PH_SETUP: u8 = 0;
const PH_CHANGE: u8 = 1;
const PH_OFF: u8 = 2;
const PH_INIT: u8 = 3;
const PH_ON: u8 = 4;

struct Ev {
    tick: u64,
    phase: u8,
    data: [u8; 3],
    len: usize,
}

fn ev(tick: u64, phase: u8, bytes: &[u8]) -> Ev {
    let mut data = [0; 3];
    data[..bytes.len()].copy_from_slice(bytes);
    Ev {
        tick,
        phase,
        data,
        len: bytes.len(),
    }
}

/// Controller `cc` on `ch`.
fn cc(tick: u64, phase: u8, ch: u8, cc: u8, v: u8) -> Ev {
    ev(tick, phase, &[0xB0 | ch, cc, v])
}

/// One of the six per-frame quantities, by index into [`Wire`].
fn expression(tick: u64, phase: u8, ch: u8, idx: usize, v: u16, p: &MpeProfile) -> Ev {
    match idx {
        0 => ev(tick, phase, &[0xE0 | ch, (v & 0x7F) as u8, (v >> 7) as u8]),
        1 => ev(tick, phase, &[0xD0 | ch, v as u8]),
        2 => cc(tick, phase, ch, p.cc_bright, v as u8),
        3 => cc(tick, phase, ch, p.cc_breath, v as u8),
        4 => cc(tick, phase, ch, p.cc_vowel.0, v as u8),
        _ => cc(tick, phase, ch, p.cc_vowel.1, v as u8),
    }
}

/// The MPE Configuration Message on the master channel and RPN 0 (bend range)
/// on every member channel, all at tick 0.
fn setup(evs: &mut Vec<Ev>, p: &MpeProfile) {
    let members = p.phrase_channels.1.max(p.hit_channels.1);
    let mut rpn = |ch: u8, lsb: u8, data: u8| {
        for (num, v) in [(101, 0), (100, lsb), (6, data), (38, 0)] {
            evs.push(cc(0, PH_SETUP, ch, num, v));
        }
    };
    rpn(0, 6, members);
    for ch in 1..=members {
        rpn(ch, 0, p.bend_range_st);
    }
}

/// The lowest channel in `range` whose last note ended before `tick`; it is
/// then busy through `until`.
fn take_channel(
    busy: &mut [Option<u64>; 16],
    range: (u8, u8),
    tick: u64,
    until: u64,
) -> Result<u8, MidiError> {
    let ch = (range.0..=range.1)
        .find(|&c| busy[usize::from(c)].is_none_or(|t| t < tick))
        .ok_or(MidiError::NoFreeChannel)?;
    busy[usize::from(ch)] = Some(until);
    Ok(ch)
}

fn wire_at(q: &ControlTrack, k: u64, key: u8, range: u8) -> Wire {
    let c = q.curves();
    let k = k as usize;
    let v: Vals = [
        c.pitch_st[k],
        c.amp_db[k],
        c.bright[k],
        c.breath[k],
        c.vowel_x[k],
        c.vowel_y[k],
    ];
    wire_of_vals(&v, key, range).0
}

/// Quantises, then writes. See the module comment for what goes out.
pub fn encode(track: &ControlTrack, b: &MidiBinding) -> Result<Encoded, MidiError> {
    let (q, report) = quantise(track, b)?;
    let g = Grid {
        time: &b.time,
        rate: q.rate(),
    };
    let p = &b.profile;
    let mut evs = Vec::new();
    setup(&mut evs, p);
    let mut busy = [None; 16];
    let notes = note_view(&q);
    for (i, n) in notes.iter().enumerate() {
        let (a, end) = (g.tick(n.on.0), g.tick(n.off.0));
        // A legato note sounds one tick into its successor.
        let legato = notes.get(i + 1).is_some_and(|m| m.link == Link::Legato);
        let off = end + u64::from(legato);
        let ch = take_channel(&mut busy, p.phrase_channels, a, off)?;
        let wire = |k| wire_at(&q, k, n.key, p.bend_range_st);
        // A note under 5 ms covers no frame; its expression is the frame it starts in.
        let first = if n.frames.is_empty() {
            control_index(n.on.0, q.rate()).0.min(q.frames() - 1)
        } else {
            n.frames.start
        };
        let mut prev = wire(first);
        for (idx, &v) in prev.iter().enumerate() {
            evs.push(expression(a, PH_INIT, ch, idx, v, p));
        }
        evs.push(ev(a, PH_ON, &[0x90 | ch, n.key, n.vel.get()]));
        for k in n.frames.clone().skip(1) {
            let w = wire(k);
            // A frame's tick, held inside its note.
            let t = b.time.tick_of_frame(k).clamp(a, end);
            for idx in (0..6).filter(|&idx| w[idx] != prev[idx]) {
                evs.push(expression(t, PH_CHANGE, ch, idx, w[idx], p));
            }
            prev = w;
        }
        evs.push(ev(off, PH_OFF, &[0x80 | ch, n.key, 64]));
    }
    let fallback_key = p.roles.keys[&p.roles.fallback];
    // Anchors are not in the file, so they must not order its hits: the
    // same performance with other anchors has to give the same bytes.
    let mut hits: Vec<_> = hit_view(&q, &p.roles)
        .into_iter()
        .map(|h| (h.key.unwrap_or(fallback_key), h))
        .collect();
    hits.sort_by_key(|(key, h)| (h.at, *key, h.vel, h.bright, h.breath, h.mouth, h.dur));
    for (key, h) in hits {
        let (a, end) = (g.tick(h.at.0), g.tick(h.at.0 + h.dur));
        let ch = take_channel(&mut busy, p.hit_channels, a, end)?;
        evs.push(cc(a, PH_INIT, ch, p.cc_bright, h.bright.get()));
        evs.push(cc(a, PH_INIT, ch, p.cc_breath, h.breath.get()));
        evs.push(ev(a, PH_INIT, &[0xD0 | ch, h.mouth.get()]));
        evs.push(ev(a, PH_ON, &[0x90 | ch, key, h.vel.get()]));
        evs.push(ev(end, PH_OFF, &[0x80 | ch, key, 64]));
    }
    // Stable: equal (tick, phase) keep the order they were pushed in.
    evs.sort_by_key(|e| (e.tick, e.phase));

    let mut conductor = vec![
        (0, vec![0xFF, 0x58, 4, 4, 2, 24, 8]),
        (0, takedown_meta(q.len(), b.time.origin_tick())),
    ];
    for s in b.time.tempo().segments() {
        let us = s.us_per_quarter.to_be_bytes();
        conductor.push((s.tick, vec![0xFF, 0x51, 3, us[1], us[2], us[3]]));
    }
    conductor.sort_by_key(|c| c.0);
    let end = evs
        .last()
        .map_or(0, |e| e.tick)
        .max(g.tick(q.len()))
        .max(conductor.last().map_or(0, |c| c.0));

    let mut bytes = header(b.time.ppq(), 2);
    let mut track_zero = TrackWriter::new();
    for (tick, data) in &conductor {
        track_zero.event(*tick, data)?;
    }
    track_zero.event(end, &[0xFF, 0x2F, 0])?;
    track_zero.finish(&mut bytes)?;
    let mut perf = TrackWriter::new();
    for e in &evs {
        perf.event(e.tick, &e.data[..e.len])?;
    }
    perf.event(end, &[0xFF, 0x2F, 0])?;
    perf.finish(&mut bytes)?;
    Ok(Encoded { bytes, report })
}
