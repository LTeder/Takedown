//! Standard MIDI File bytes: variable-length quantities, chunk framing and
//! the handful of events Takedown writes and reads. Hand-written; no crate.

use crate::error::MidiError;

/// The largest value a four-byte variable-length quantity holds.
pub(crate) const MAX_VLQ: u32 = 0x0FFF_FFFF;

/// The Takedown meta event: manufacturer 0x7D (educational use), "TKDN",
/// a version, then the track length in samples and the tick of sample 0, each
/// eight bytes big-endian. Ticks alone cannot say where a track ends or
/// where its sample 0 sits.
const META_ID: [u8; 6] = [0x7D, b'T', b'K', b'D', b'N', 1];

pub(crate) fn put_vlq(out: &mut Vec<u8>, v: u32) {
    debug_assert!(v <= MAX_VLQ);
    let mut groups = [0u8; 4];
    let mut n = 0;
    let mut rest = v;
    loop {
        groups[n] = (rest & 0x7F) as u8;
        n += 1;
        rest >>= 7;
        if rest == 0 {
            break;
        }
    }
    for i in (0..n).rev() {
        out.push(groups[i] | if i > 0 { 0x80 } else { 0 });
    }
}

pub(crate) fn takedown_meta(len: u64, origin_tick: u64) -> Vec<u8> {
    let mut m = vec![0xFF, 0x7F, 22];
    m.extend_from_slice(&META_ID);
    m.extend_from_slice(&len.to_be_bytes());
    m.extend_from_slice(&origin_tick.to_be_bytes());
    m
}

/// A track chunk under construction: events at absolute ticks, in order.
pub(crate) struct TrackWriter {
    body: Vec<u8>,
    tick: u64,
}

impl TrackWriter {
    pub(crate) fn new() -> Self {
        Self {
            body: Vec::new(),
            tick: 0,
        }
    }

    pub(crate) fn event(&mut self, tick: u64, data: &[u8]) -> Result<(), MidiError> {
        let delta = tick
            .checked_sub(self.tick)
            .and_then(|d| u32::try_from(d).ok())
            .filter(|d| *d <= MAX_VLQ)
            .ok_or(MidiError::TooLong)?;
        put_vlq(&mut self.body, delta);
        self.body.extend_from_slice(data);
        self.tick = tick;
        Ok(())
    }

    pub(crate) fn finish(self, out: &mut Vec<u8>) -> Result<(), MidiError> {
        let len = u32::try_from(self.body.len()).map_err(|_| MidiError::TooLong)?;
        out.extend_from_slice(b"MTrk");
        out.extend_from_slice(&len.to_be_bytes());
        out.extend_from_slice(&self.body);
        Ok(())
    }
}

pub(crate) fn header(ppq: u16, tracks: u16) -> Vec<u8> {
    let mut h = b"MThd".to_vec();
    h.extend_from_slice(&6u32.to_be_bytes());
    h.extend_from_slice(&1u16.to_be_bytes());
    h.extend_from_slice(&tracks.to_be_bytes());
    h.extend_from_slice(&ppq.to_be_bytes());
    h
}

/// The channel messages the importer uses; everything else is skipped.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Msg {
    NoteOn { ch: u8, key: u8, vel: u8 },
    NoteOff { ch: u8, key: u8 },
    Controller { ch: u8, cc: u8, val: u8 },
    Bend { ch: u8, val: u16 },
    Pressure { ch: u8, val: u8 },
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct Timed {
    pub tick: u64,
    pub msg: Msg,
}

pub(crate) struct Takedown {
    pub len: u64,
    pub origin_tick: u64,
}

/// A file read down to what the importer needs. `msgs` are all tracks
/// merged, by tick and then file order.
pub(crate) struct Parsed {
    pub ppq: u16,
    pub tempos: Vec<(u64, u32)>,
    pub msgs: Vec<Timed>,
    /// The latest end-of-track (or last event) tick.
    pub end: u64,
    pub takedown: Option<Takedown>,
}

struct Reader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Reader<'a> {
    fn left(&self) -> usize {
        self.data.len() - self.pos
    }

    fn peek(&self) -> Result<u8, MidiError> {
        self.data.get(self.pos).copied().ok_or(MidiError::Truncated)
    }

    fn u8(&mut self) -> Result<u8, MidiError> {
        let b = self.peek()?;
        self.pos += 1;
        Ok(b)
    }

    fn take(&mut self, n: usize) -> Result<&'a [u8], MidiError> {
        if self.left() < n {
            return Err(MidiError::Truncated);
        }
        let s = &self.data[self.pos..self.pos + n];
        self.pos += n;
        Ok(s)
    }

    fn u32(&mut self) -> Result<u32, MidiError> {
        let b = self.take(4)?;
        Ok(u32::from_be_bytes([b[0], b[1], b[2], b[3]]))
    }

    fn vlq(&mut self) -> Result<u32, MidiError> {
        let mut v = 0u32;
        for _ in 0..4 {
            let b = self.u8()?;
            v = v << 7 | u32::from(b & 0x7F);
            if b & 0x80 == 0 {
                return Ok(v);
            }
        }
        Err(MidiError::Malformed(
            "variable-length quantity over four bytes",
        ))
    }

    fn data(&mut self) -> Result<u8, MidiError> {
        let b = self.u8()?;
        if b >= 0x80 {
            return Err(MidiError::Malformed("status byte where data belongs"));
        }
        Ok(b)
    }
}

/// Reads format 0 or 1, any PPQ, running status; meta and system-exclusive
/// events are skipped unless used.
pub(crate) fn parse(bytes: &[u8]) -> Result<Parsed, MidiError> {
    let mut r = Reader {
        data: bytes,
        pos: 0,
    };
    if r.take(4).map_err(|_| MidiError::NotMidi)? != b"MThd" {
        return Err(MidiError::NotMidi);
    }
    let hlen = r.u32()? as usize;
    if hlen < 6 {
        return Err(MidiError::Malformed("header chunk under six bytes"));
    }
    let h = r.take(hlen)?;
    let (format, ntracks, division) = (
        u16::from_be_bytes([h[0], h[1]]),
        u16::from_be_bytes([h[2], h[3]]),
        u16::from_be_bytes([h[4], h[5]]),
    );
    if format > 1 {
        return Err(MidiError::Unsupported("format 2 files"));
    }
    if division & 0x8000 != 0 {
        return Err(MidiError::Unsupported("SMPTE time division"));
    }
    if division == 0 {
        return Err(MidiError::Malformed("zero ticks per quarter"));
    }
    let mut out = Parsed {
        ppq: division,
        tempos: Vec::new(),
        msgs: Vec::new(),
        end: 0,
        takedown: None,
    };
    let mut read = 0;
    while read < ntracks && r.left() >= 8 {
        let id = r.take(4)?;
        let len = r.u32()? as usize;
        let body = r.take(len)?;
        if id == b"MTrk" {
            parse_track(body, &mut out)?;
            read += 1;
        }
    }
    // Stable: ties keep file order.
    out.msgs.sort_by_key(|m| m.tick);
    Ok(out)
}

fn parse_track(body: &[u8], out: &mut Parsed) -> Result<(), MidiError> {
    let mut r = Reader { data: body, pos: 0 };
    let (mut tick, mut running) = (0u64, None::<u8>);
    while r.left() > 0 {
        tick += u64::from(r.vlq()?);
        out.end = out.end.max(tick);
        match r.peek()? {
            0xFF => {
                r.pos += 1;
                running = None;
                let kind = r.u8()?;
                let len = r.vlq()? as usize;
                let data = r.take(len)?;
                match kind {
                    0x2F => break,
                    0x51 if len == 3 => out
                        .tempos
                        .push((tick, u32::from_be_bytes([0, data[0], data[1], data[2]]))),
                    0x7F if len == 22 && data[..6] == META_ID => {
                        let word = |i: usize| {
                            let mut w = [0u8; 8];
                            w.copy_from_slice(&data[i..i + 8]);
                            u64::from_be_bytes(w)
                        };
                        out.takedown = Some(Takedown {
                            len: word(6),
                            origin_tick: word(14),
                        });
                    }
                    _ => {}
                }
            }
            0xF0 | 0xF7 => {
                r.pos += 1;
                running = None;
                let len = r.vlq()? as usize;
                r.take(len)?;
            }
            b => {
                let status = if b >= 0x80 {
                    r.pos += 1;
                    if b >= 0xF0 {
                        return Err(MidiError::Malformed("system message inside a track"));
                    }
                    running = Some(b);
                    b
                } else {
                    running.ok_or(MidiError::Malformed("data byte with no running status"))?
                };
                let ch = status & 0x0F;
                let d1 = r.data()?;
                let d2 = if matches!(status & 0xF0, 0xC0 | 0xD0) {
                    0
                } else {
                    r.data()?
                };
                let msg = match status & 0xF0 {
                    0x80 => Some(Msg::NoteOff { ch, key: d1 }),
                    0x90 if d2 == 0 => Some(Msg::NoteOff { ch, key: d1 }),
                    0x90 => Some(Msg::NoteOn {
                        ch,
                        key: d1,
                        vel: d2,
                    }),
                    0xB0 => Some(Msg::Controller {
                        ch,
                        cc: d1,
                        val: d2,
                    }),
                    0xD0 => Some(Msg::Pressure { ch, val: d1 }),
                    0xE0 => Some(Msg::Bend {
                        ch,
                        val: u16::from(d1) | u16::from(d2) << 7,
                    }),
                    _ => None,
                };
                if let Some(msg) = msg {
                    out.msgs.push(Timed { tick, msg });
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn vlq(v: u32) -> Vec<u8> {
        let mut out = Vec::new();
        put_vlq(&mut out, v);
        out
    }

    fn read(bytes: &[u8]) -> Result<u32, MidiError> {
        Reader {
            data: bytes,
            pos: 0,
        }
        .vlq()
    }

    #[test]
    fn vlq_edge_values_match_the_spec_table() {
        let table: [(u32, &[u8]); 8] = [
            (0x0000_0000, &[0x00]),
            (0x0000_007F, &[0x7F]),
            (0x0000_0080, &[0x81, 0x00]),
            (0x0000_3FFF, &[0xFF, 0x7F]),
            (0x0000_4000, &[0x81, 0x80, 0x00]),
            (0x001F_FFFF, &[0xFF, 0xFF, 0x7F]),
            (0x0020_0000, &[0x81, 0x80, 0x80, 0x00]),
            (0x0FFF_FFFF, &[0xFF, 0xFF, 0xFF, 0x7F]),
        ];
        for (v, bytes) in table {
            assert_eq!(vlq(v), bytes, "encode {v:#x}");
            assert_eq!(read(bytes), Ok(v), "decode {v:#x}");
        }
    }

    #[test]
    fn vlq_rejects_five_bytes_and_truncation() {
        assert!(matches!(
            read(&[0x81, 0x80, 0x80, 0x80, 0x00]),
            Err(MidiError::Malformed(_))
        ));
        assert_eq!(read(&[0x81]), Err(MidiError::Truncated));
    }
}
