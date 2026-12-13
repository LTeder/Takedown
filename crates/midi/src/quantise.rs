//! `quantise`: exactly what an MPE file under a binding can carry, and
//! nothing else (core-types §2.9's six conditions).
//!
//! Everything is decided on the tick lattice: a position is snapped to the
//! nearest tick and then read back as that tick's nearest sample, so the
//! result is a fixed point (a tick is longer than a sample, so a sample that
//! is some tick's nearest sample has that tick as its nearest tick).

use std::collections::BTreeSet;

use takedown_core::canonical::{MidiBinding, QuantiseReport};
use takedown_core::control::{
    ControlTrack, Curves, GateSpan, HitEvent, Link, MAX_HIT_MS, TrackParts,
};
use takedown_core::hit::RoleName;
use takedown_core::musical::TimeMap;
use takedown_core::time::{SampleRate, TimelinePos, control_index};
use takedown_core::views::{covered_frames, derive_key};

use crate::error::MidiError;
use crate::lattice::{REST, Vals, lattice};

/// Below this rate a tick (at most 5 ms) can be under three samples while
/// two control frames still map to adjacent ticks, and a note's first two
/// frames could share the tick its initial values go out at.
pub(crate) const MIN_RATE_HZ: u32 = 1_200;

/// The binding and rate checks shared by `quantise`, `encode` and `decode`.
pub(crate) fn check(b: &MidiBinding, rate: SampleRate) -> Result<(), MidiError> {
    b.validate()?;
    b.time.check_exportable(rate)?;
    if rate.hz() < MIN_RATE_HZ {
        return Err(MidiError::Rate(rate.hz()));
    }
    Ok(())
}

/// Samples and ticks under one binding.
pub(crate) struct Grid<'a> {
    pub time: &'a TimeMap,
    pub rate: SampleRate,
}

impl Grid<'_> {
    pub(crate) fn tick(&self, sample: u64) -> u64 {
        self.time.tick_of_sample(TimelinePos(sample), self.rate)
    }

    pub(crate) fn sample(&self, tick: u64) -> u64 {
        self.time.sample_of_tick(tick, self.rate).0
    }

    /// The last tick whose sample is at or before `limit`.
    pub(crate) fn last_tick_at_or_before(&self, limit: u64) -> u64 {
        let t = self.tick(limit);
        if self.sample(t) > limit {
            t.saturating_sub(1)
        } else {
            t
        }
    }
}

/// See the module comment. Errors only on a binding that cannot be written.
pub fn quantise(
    track: &ControlTrack,
    b: &MidiBinding,
) -> Result<(ControlTrack, QuantiseReport), MidiError> {
    let rate = track.rate();
    check(b, rate)?;
    let grid = Grid {
        time: &b.time,
        rate,
    };
    // The last tick that still has its sample inside the track.
    let t_max = grid.last_tick_at_or_before(track.len());
    let mut report = QuantiseReport::default();
    let spans = snap_spans(track, &grid, t_max, &mut report);
    let (roles, hits) = snap_hits(track, b, &grid, t_max, &mut report);
    let curves = snap_curves(track, &spans, b.profile.bend_range_st, &mut report);
    let parts = TrackParts {
        rate,
        len: track.len(),
        take: track.take(),
        roles,
        curves,
        spans,
        hits,
    };
    Ok((ControlTrack::new(parts)?, report))
}

/// Conditions 1 and 4 for spans: boundaries on ticks, spans under a tick
/// dropped, links from tick adjacency. A boundary that would fall past the
/// track's end moves back to the last tick inside it.
fn snap_spans(
    track: &ControlTrack,
    g: &Grid,
    t_max: u64,
    report: &mut QuantiseReport,
) -> Vec<GateSpan> {
    let mut out: Vec<GateSpan> = Vec::new();
    let mut prev_off = None;
    for s in track.spans() {
        let a = g.tick(s.on.0);
        let b = g.tick(s.off.0).min(t_max);
        if b <= a {
            report.dropped_spans += 1;
            continue;
        }
        let link = match prev_off {
            Some(p) if p == a && s.link == Link::Legato => Link::Legato,
            Some(p) if p == a => Link::Retrigger,
            _ => Link::Detached,
        };
        out.push(GateSpan {
            on: TimelinePos(g.sample(a)),
            off: TimelinePos(g.sample(b)),
            anchor: s.anchor,
            vel: s.vel,
            link,
        });
        prev_off = Some(b);
    }
    out
}

/// A hit on the lattice, before roles are renumbered.
struct Slot<'a> {
    a: u64,
    b: u64,
    hit: &'a HitEvent,
    live: bool,
}

/// Conditions 1, 5 and 6 for hits. Returns the roles in use (sorted) and the
/// hits.
///
/// - A hit lasts at least one tick, at most `MAX_HIT_MS` and ends inside the
///   track; one that cannot fit is dropped.
/// - At most as many hits as the lane has channels overlap, counting a hit's
///   end tick as busy. When a hit starts with every channel busy, the busy
///   hit that ends soonest is choked: cut one tick before the new start, or
///   dropped if that leaves under a tick. The new hit always plays.
fn snap_hits(
    track: &ControlTrack,
    b: &MidiBinding,
    g: &Grid,
    t_max: u64,
    report: &mut QuantiseReport,
) -> (Vec<RoleName>, Vec<HitEvent>) {
    let map = &b.profile.roles;
    let (lo, hi) = b.profile.hit_channels;
    let channels = usize::from(hi - lo) + 1;
    let cap = g.rate.samples_for_ms(MAX_HIT_MS);
    let mut slots: Vec<Slot> = Vec::new();
    for hit in track.hits() {
        let a = g.tick(hit.at.0);
        let end = g.tick(hit.at.0 + hit.dur).max(a + 1);
        let end = end
            .min(t_max)
            .min(g.last_tick_at_or_before(g.sample(a) + cap));
        if end <= a {
            report.choked_hits += 1;
            continue;
        }
        slots.push(Slot {
            a,
            b: end,
            hit,
            live: true,
        });
    }
    // Start order; equal starts keep the track's canonical order.
    slots.sort_by_key(|s| s.a);
    let mut busy: Vec<usize> = Vec::new();
    for i in 0..slots.len() {
        let a = slots[i].a;
        busy.retain(|&j| slots[j].b >= a);
        if busy.len() == channels {
            let (pos, &victim) = busy
                .iter()
                .enumerate()
                .min_by_key(|&(_, &j)| (slots[j].b, j))
                .expect("a full lane has a busy hit");
            busy.swap_remove(pos);
            report.choked_hits += 1;
            if a > slots[victim].a + 1 {
                slots[victim].b = a - 1;
            } else {
                slots[victim].live = false;
            }
        }
        busy.push(i);
    }
    let name = |h: &HitEvent| {
        let role = &track.roles()[usize::from(h.role)];
        if map.keys.contains_key(role) {
            role
        } else {
            &map.fallback
        }
    };
    report.remapped_roles = track
        .hits()
        .iter()
        .map(|h| &track.roles()[usize::from(h.role)])
        .filter(|r| !map.keys.contains_key(*r))
        .collect::<BTreeSet<_>>()
        .len() as u32;
    let roles: Vec<RoleName> = slots
        .iter()
        .filter(|s| s.live)
        .map(|s| name(s.hit).clone())
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect();
    let hits = slots
        .iter()
        .filter(|s| s.live)
        .map(|s| {
            let at = g.sample(s.a);
            HitEvent {
                at: TimelinePos(at),
                dur: g.sample(s.b) - at,
                role: roles
                    .binary_search(name(s.hit))
                    .expect("the role list holds every live hit's role")
                    as u8,
                ..*s.hit
            }
        })
        .collect();
    (roles, hits)
}

fn read(c: &Curves, k: usize) -> Vals {
    [
        c.pitch_st[k],
        c.amp_db[k],
        c.bright[k],
        c.breath[k],
        c.vowel_x[k],
        c.vowel_y[k],
    ]
}

pub(crate) fn write(c: &mut Curves, k: usize, v: &Vals) {
    c.pitch_st[k] = v[0];
    c.amp_db[k] = v[1];
    c.bright[k] = v[2];
    c.breath[k] = v[3];
    c.vowel_x[k] = v[4];
    c.vowel_y[k] = v[5];
}

/// A curve set holding `v` at every frame.
pub(crate) fn flat(frames: usize, v: &Vals) -> Curves {
    Curves {
        pitch_st: vec![v[0]; frames],
        amp_db: vec![v[1]; frames],
        bright: vec![v[2]; frames],
        breath: vec![v[3]; frames],
        vowel_x: vec![v[4]; frames],
        vowel_y: vec![v[5]; frames],
    }
}

/// Conditions 2 and 3. Frames a span covers go to the lattice relative to the
/// span's key (the lower median over the frames the *snapped* span covers, so
/// the quantised track derives the same key). The rest is canonical fill:
/// after a span its last value holds, the frame before a span holds its first
/// value, and before the first span (or with none) everything rests. A span
/// under 5 ms covers no frame and takes no part in the fill.
fn snap_curves(
    track: &ControlTrack,
    spans: &[GateSpan],
    range: u8,
    report: &mut QuantiseReport,
) -> Curves {
    let rate = track.rate();
    let src = track.curves();
    let frames = track.frames() as usize;
    let mut out = flat(frames, &REST);
    let mut covers: Vec<(usize, usize, Vals, Vals)> = Vec::new();
    for s in spans {
        let fr = covered_frames(s.on, s.off, rate);
        let (k0, k1) = (fr.start as usize, fr.end as usize);
        if k0 >= k1 {
            continue;
        }
        let key = derive_key(&src.pitch_st, fr, control_index(s.on.0, rate).0 as usize);
        for k in k0..k1 {
            let (v, clamped) = lattice(&read(src, k), key, range);
            report.clamped_frames += u32::from(clamped);
            write(&mut out, k, &v);
        }
        covers.push((k0, k1, read(&out, k0), read(&out, k1 - 1)));
    }
    let (mut cursor, mut held) = (0, REST);
    for (k0, k1, first, last) in covers {
        for k in cursor..k0 {
            write(&mut out, k, &held);
        }
        if k0 > cursor {
            write(&mut out, k0 - 1, &first);
        }
        (cursor, held) = (k1, last);
    }
    for k in cursor..frames {
        write(&mut out, k, &held);
    }
    out
}
