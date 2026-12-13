//! `decode`: a Standard MIDI File as a ControlTrack, then `quantise`.
//!
//! The file is first read into a raw track, with notes paired first-in
//! first-out per (channel, key) and expression looked up by tick (the value
//! at the latest tick at or before it on the note's channel; among writes at
//! one tick, the largest), never by event order. The raw track then goes
//! through `quantise` under the file's own binding. That makes the import
//! canonical by construction: `decode(encode(x))` is `quantise(x)`, and
//! decoding, encoding and decoding again changes nothing.

use std::collections::{BTreeMap, VecDeque};

use takedown_core::canonical::{MidiBinding, MpeProfile};
use takedown_core::control::{
    ControlTrack, Curves, GateSpan, HitEvent, Lane, Link, MAX_HIT_MS, MAX_LEN, TrackParts, U7,
    Velocity,
};
use takedown_core::hit::RoleName;
use takedown_core::musical::{TempoMap, TempoSegment, TimeMap, TimeMapError};
use takedown_core::time::{SampleRate, TimelinePos, frames_covering};
use takedown_core::views::covered_frames;

use crate::error::MidiError;
use crate::lattice::{REST, WIRE_DEFAULT, Wire, vals_of_wire};
use crate::quantise::{Grid, check, flat, quantise, write};
use crate::smf::{Msg, Parsed, parse};

/// A track and the binding its file was read under.
#[derive(Clone, Debug)]
pub struct Imported {
    pub track: ControlTrack,
    pub binding: MidiBinding,
}

/// The longest track `decode` builds: an hour, longer than any take or
/// piece. A larger length in a file is more likely corruption than music: a
/// day of curves at 200 Hz, read from a hundred-byte file, would hold close
/// to a gigabyte.
const MAX_SECONDS: u64 = 3600;

/// The pseudo-controller codes for bend and pressure in the state tables
/// (real controllers are at most 127).
const BEND: u8 = 255;
const PRESSURE: u8 = 254;

struct Note {
    ch: u8,
    key: u8,
    vel: u8,
    a: u64,
    b: u64,
}

/// Controller state by (channel, controller): writes sorted by tick, then value.
struct States(BTreeMap<(u8, u8), Vec<(u64, u16)>>);

impl States {
    fn at(&self, ch: u8, code: u8, tick: u64, default: u16) -> u16 {
        let Some(v) = self.0.get(&(ch, code)) else {
            return default;
        };
        match v.partition_point(|e| e.0 <= tick) {
            0 => default,
            i => v[i - 1].1,
        }
    }
}

/// What the file's expression says at a tick, plus the binding it is read
/// under.
struct Reading<'a> {
    p: &'a MpeProfile,
    g: Grid<'a>,
    states: States,
}

impl Reading<'_> {
    fn lane(&self, ch: u8) -> Lane {
        let p = self.p;
        if (p.phrase_channels.0..=p.phrase_channels.1).contains(&ch) {
            Lane::Phrase
        } else if (p.hit_channels.0..=p.hit_channels.1).contains(&ch) {
            Lane::Hits
        } else {
            p.unassigned
        }
    }

    /// A note on a hit channel, expression as it stood at its note-on.
    fn hit(&self, n: &Note) -> (RoleName, HitEvent) {
        let p = self.p;
        let role = p
            .roles
            .keys
            .iter()
            .find(|(_, k)| **k == n.key)
            .map_or(&p.roles.fallback, |(r, _)| r);
        let (at, end) = (self.g.sample(n.a), self.g.sample(n.b.max(n.a + 1)));
        let at_a = |code, default| self.states.at(n.ch, code, n.a, default) as u8;
        let cap = self.g.rate.samples_for_ms(MAX_HIT_MS);
        let hit = HitEvent {
            at: TimelinePos(at),
            anchor: TimelinePos(at),
            dur: (end - at).clamp(1, cap),
            role: 0,
            vel: Velocity::new(n.vel).expect("note-on velocity is 1..=127"),
            bright: U7::new(at_a(p.cc_bright, 0)).expect("7-bit"),
            breath: U7::new(at_a(p.cc_breath, 0)).expect("7-bit"),
            mouth: U7::new(at_a(PRESSURE, 0)).expect("7-bit"),
        };
        (role.clone(), hit)
    }

    /// The phrase lane read monophonically: the last note to start wins, and
    /// an overlap is legato.
    fn runs<'n>(&self, notes: &'n [Note]) -> Vec<Run<'n>> {
        let mut phrase: Vec<&Note> = notes
            .iter()
            .filter(|n| self.lane(n.ch) == Lane::Phrase)
            .collect();
        phrase.sort_by_key(|n| (n.a, n.ch, n.key));
        let file_end = |n: &Note| n.b.max(n.a + 1);
        let mut runs: Vec<Run> = Vec::new();
        for (i, &n) in phrase.iter().enumerate() {
            let end = phrase
                .get(i + 1)
                .map_or(file_end(n), |m| file_end(n).min(m.a));
            let legato = i > 0 && n.a < file_end(phrase[i - 1]);
            if end > n.a {
                runs.push(Run {
                    note: n,
                    a: n.a,
                    end,
                    legato,
                });
            }
        }
        runs
    }

    /// The span a run makes, linked to the one before it by adjacency.
    fn span(&self, run: &Run, prev: Option<&GateSpan>) -> Option<GateSpan> {
        let (on, off) = (self.g.sample(run.a), self.g.sample(run.end));
        if on >= off {
            return None;
        }
        let link = match prev {
            Some(p) if p.off.0 >= on && run.legato => Link::Legato,
            Some(p) if p.off.0 >= on => Link::Retrigger,
            _ => Link::Detached,
        };
        Some(GateSpan {
            on: TimelinePos(on),
            off: TimelinePos(off),
            anchor: TimelinePos(on),
            vel: Velocity::new(run.note.vel).expect("note-on velocity is 1..=127"),
            link,
        })
    }

    /// The frames a span covers, from the expression on its note's channel.
    fn fill(&self, curves: &mut Curves, s: &GateSpan, run: &Run) {
        let (p, range) = (self.p, self.p.bend_range_st);
        for k in covered_frames(s.on, s.off, self.g.rate) {
            // A frame's tick, held inside its note.
            let t = self.g.time.tick_of_frame(k).clamp(run.a, run.end);
            let at = |code, i: usize| self.states.at(run.note.ch, code, t, WIRE_DEFAULT[i]);
            let w: Wire = [
                at(BEND, 0),
                at(PRESSURE, 1),
                at(p.cc_bright, 2),
                at(p.cc_breath, 3),
                at(p.cc_vowel.0, 4),
                at(p.cc_vowel.1, 5),
            ];
            write(curves, k as usize, &vals_of_wire(&w, run.note.key, range));
        }
    }
}

/// A phrase note after monophonic resolution, in ticks.
struct Run<'a> {
    note: &'a Note,
    a: u64,
    end: u64,
    legato: bool,
}

/// The tables of expression writes by (channel, controller).
fn expression_states(file: &Parsed, p: &MpeProfile, factor: u64) -> States {
    let mut states = BTreeMap::<(u8, u8), Vec<(u64, u16)>>::new();
    let ccs = [p.cc_bright, p.cc_breath, p.cc_vowel.0, p.cc_vowel.1];
    for m in &file.msgs {
        let (key, val) = match m.msg {
            Msg::Controller { ch, cc, val } if ccs.contains(&cc) => ((ch, cc), u16::from(val)),
            Msg::Bend { ch, val } => ((ch, BEND), val),
            Msg::Pressure { ch, val } => ((ch, PRESSURE), u16::from(val)),
            _ => continue,
        };
        states
            .entry(key)
            .or_default()
            .push((m.tick.saturating_mul(factor), val));
    }
    for v in states.values_mut() {
        v.sort_unstable();
    }
    States(states)
}

/// Reads `bytes` at timeline rate `rate`. `hint` supplies the MPE profile's
/// lanes, CCs and role map (a plain file is read under the default profile
/// with GM drum keys); the bend range and time map come from the file, the
/// latter refined by `exportable_for` so every tick is at most 5 ms. Anchors
/// equal `at` and the take is `None`.
pub fn decode(
    bytes: &[u8],
    rate: SampleRate,
    hint: Option<&MidiBinding>,
) -> Result<Imported, MidiError> {
    let file = parse(bytes)?;
    let mut profile = match hint {
        Some(h) => {
            h.validate()?;
            h.profile.clone()
        }
        None => MpeProfile::default(),
    };
    let time = refined_map(&file, rate)?;
    profile.bend_range_st = bend_range(&file);
    let binding = MidiBinding { profile, time };
    check(&binding, rate)?;
    let factor = u64::from(binding.time.ppq() / file.ppq);
    let rd = Reading {
        p: &binding.profile,
        g: Grid {
            time: &binding.time,
            rate,
        },
        states: expression_states(&file, &binding.profile, factor),
    };

    let notes = pair_notes(&file, |t| t.saturating_mul(factor));
    let raw_hits: Vec<_> = notes
        .iter()
        .filter(|n| rd.lane(n.ch) == Lane::Hits)
        .map(|n| rd.hit(n))
        .collect();
    let runs = rd.runs(&notes);
    let mut spans: Vec<(GateSpan, &Run)> = Vec::new();
    for run in &runs {
        if let Some(s) = rd.span(run, spans.last().map(|(s, _)| s)) {
            spans.push((s, run));
        }
    }

    // The track's length: the file's own word, grown to hold everything; a
    // foreign file's is where it ends.
    let mut len = file
        .takedown
        .as_ref()
        .map_or_else(|| rd.g.sample(file.end.saturating_mul(factor)), |t| t.len);
    len = spans.iter().map(|(s, _)| s.off.0).fold(len, u64::max);
    len = raw_hits
        .iter()
        .map(|(_, h)| h.at.0 + h.dur)
        .fold(len, u64::max);
    len = len.max(1);
    if len > MAX_LEN || len > u64::from(rate.hz()) * MAX_SECONDS {
        return Err(MidiError::TooLong);
    }

    let mut curves = flat(frames_covering(len, rate) as usize, &REST);
    for (s, run) in &spans {
        rd.fill(&mut curves, s, run);
    }
    let mut roles: Vec<RoleName> = raw_hits.iter().map(|(r, _)| r.clone()).collect();
    roles.sort();
    roles.dedup();
    let hits = raw_hits
        .into_iter()
        .map(|(role, h)| HitEvent {
            role: roles.binary_search(&role).expect("collected above") as u8,
            ..h
        })
        .collect();
    let raw = ControlTrack::new(TrackParts {
        rate,
        len,
        take: None,
        roles,
        curves,
        spans: spans.into_iter().map(|(s, _)| s).collect(),
        hits,
    })?;
    let (track, _) = quantise(&raw, &binding)?;
    Ok(Imported { track, binding })
}

/// The file's own time map, refined so a tick is at most 5 ms.
fn refined_map(file: &Parsed, rate: SampleRate) -> Result<TimeMap, MidiError> {
    let mut tempos = file.tempos.clone();
    tempos.sort_by_key(|t| t.0);
    let mut segments: Vec<TempoSegment> = Vec::new();
    for (tick, us) in tempos {
        match segments.last_mut() {
            Some(last) if last.tick == tick => last.us_per_quarter = us,
            _ => segments.push(TempoSegment {
                tick,
                us_per_quarter: us,
            }),
        }
    }
    // A tempo of zero is no tempo; before the first event it is 120 BPM.
    segments.retain(|s| s.us_per_quarter > 0);
    if segments.first().is_none_or(|s| s.tick != 0) {
        segments.insert(
            0,
            TempoSegment {
                tick: 0,
                us_per_quarter: 500_000,
            },
        );
    }
    let origin = file.takedown.as_ref().map_or(0, |t| t.origin_tick);
    TimeMap::new(file.ppq, TempoMap::try_from(segments)?, origin)?
        .exportable_for(rate)
        .ok_or(MidiError::Time(TimeMapError::NotExportable))
}

/// RPN 0's first coarse value on a member channel, else on the master
/// channel; with neither, plain MIDI's ±2, or an MPE zone's ±48 when the file
/// has a configuration message.
fn bend_range(file: &Parsed) -> u8 {
    let mut selected = [(0xFFu8, 0xFFu8); 16];
    let (mut member, mut master, mut mcm) = (None, None, false);
    for m in &file.msgs {
        let Msg::Controller { ch, cc, val } = m.msg else {
            continue;
        };
        let sel = &mut selected[usize::from(ch)];
        match cc {
            101 => sel.0 = val,
            100 => sel.1 = val,
            6 => match *sel {
                (0, 0) if val >= 1 => {
                    let slot = if ch == 0 { &mut master } else { &mut member };
                    slot.get_or_insert(val);
                }
                (0, 6) if ch == 0 => mcm = true,
                _ => {}
            },
            _ => {}
        }
    }
    member.or(master).unwrap_or(if mcm { 48 } else { 2 })
}

/// Pairs note-ons with note-offs first in first out per (channel, key). At
/// one tick note-ons go first, so a zero-length note pairs and an off ahead of
/// a same-tick on of the same key still closes the earlier note. Offs with
/// no on are ignored; an on never closed lasts to the end of the file.
fn pair_notes(file: &Parsed, tick: impl Fn(u64) -> u64) -> Vec<Note> {
    let mut edges: Vec<(u64, bool, u8, u8, u8)> = file
        .msgs
        .iter()
        .filter_map(|m| match m.msg {
            Msg::NoteOn { ch, key, vel } => Some((tick(m.tick), false, ch, key, vel)),
            Msg::NoteOff { ch, key } => Some((tick(m.tick), true, ch, key, 0)),
            _ => None,
        })
        .collect();
    edges.sort_by_key(|e| (e.0, e.1));
    let mut pending: BTreeMap<(u8, u8), VecDeque<(u64, u8)>> = BTreeMap::new();
    let mut notes = Vec::new();
    for (t, off, ch, key, vel) in edges {
        if !off {
            pending.entry((ch, key)).or_default().push_back((t, vel));
        } else if let Some((a, vel)) = pending.get_mut(&(ch, key)).and_then(VecDeque::pop_front) {
            notes.push(Note {
                ch,
                key,
                vel,
                a,
                b: t,
            });
        }
    }
    let end = tick(file.end);
    for ((ch, key), open) in pending {
        notes.extend(open.into_iter().map(|(a, vel)| Note {
            ch,
            key,
            vel,
            a,
            b: end.max(a + 1),
        }));
    }
    notes
}
