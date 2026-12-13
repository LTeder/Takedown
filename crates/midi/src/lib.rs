//! MPE serialiser and parser: `ControlTrack` to and from `.mid`.
//!
//! The file is a Standard MIDI File written by hand: format 1, a conductor
//! track (tempo map, 4/4, and one Takedown meta event carrying the track
//! length and tick origin that ticks cannot) and one performance track.
//! Hits are drum notes with their expression set before the note-on; the
//! phrase lane is MPE notes with per-note bend, pressure and CCs.
//!
//! [`quantise`] is the one lossy step (core-types §2.9): it establishes
//! exactly what a file under a binding can carry, and everything else is a
//! lossless projection of the quantised track. `ControlTrack::quantise` in
//! core stays unimplemented because core is frozen; this free function is
//! the implementation.

mod decode;
mod encode;
mod error;
mod lattice;
mod quantise;
mod smf;

pub use decode::{Imported, decode};
pub use encode::{Encoded, encode};
pub use error::MidiError;
pub use quantise::quantise;
