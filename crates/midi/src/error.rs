use std::fmt;

use takedown_core::canonical::MpeProfileError;
use takedown_core::control::TrackError;
use takedown_core::musical::TimeMapError;

/// Why a binding was refused or a file could not be read or written.
#[derive(Clone, Debug, PartialEq)]
pub enum MidiError {
    /// The binding's profile could not be carried by an MPE file.
    Profile(MpeProfileError),
    /// The binding's time map (or the file's) is not exportable at the
    /// track's rate: use `TimeMap::exportable_for` to refine it first.
    Time(TimeMapError),
    /// A timeline rate under 1.2 kHz, where two control frames could share
    /// one tick.
    Rate(u32),
    /// A track rebuilt from a file broke an invariant (a bug here).
    Track(TrackError),
    /// Not a Standard MIDI File.
    NotMidi,
    /// The file ends inside a chunk or event.
    Truncated,
    /// The file breaks the format.
    Malformed(&'static str),
    /// A valid file this crate does not read (format 2, SMPTE time).
    Unsupported(&'static str),
    /// A length or tick beyond what a file or a track can hold.
    TooLong,
    /// More simultaneous notes than the lane has channels (a bug here:
    /// `quantise` guarantees they fit).
    NoFreeChannel,
}

impl fmt::Display for MidiError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Profile(e) => write!(f, "the MPE profile cannot be written: {e}"),
            Self::Time(e) => write!(
                f,
                "the time map is not usable at this rate (refine it with exportable_for): {e}"
            ),
            Self::Rate(hz) => write!(
                f,
                "a timeline rate of {hz} Hz is under the 1200 Hz MIDI needs"
            ),
            Self::Track(e) => write!(f, "the imported track is invalid: {e}"),
            Self::NotMidi => f.write_str("not a Standard MIDI File"),
            Self::Truncated => f.write_str("the MIDI file ends early"),
            Self::Malformed(what) => write!(f, "malformed MIDI file: {what}"),
            Self::Unsupported(what) => write!(f, "unsupported MIDI file: {what}"),
            Self::TooLong => {
                f.write_str("a length or tick is beyond what a MIDI file or track holds")
            }
            Self::NoFreeChannel => f.write_str("no free channel in the lane"),
        }
    }
}

impl std::error::Error for MidiError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Profile(e) => Some(e),
            Self::Time(e) => Some(e),
            Self::Track(e) => Some(e),
            _ => None,
        }
    }
}

impl From<MpeProfileError> for MidiError {
    fn from(e: MpeProfileError) -> Self {
        Self::Profile(e)
    }
}

impl From<TimeMapError> for MidiError {
    fn from(e: TimeMapError) -> Self {
        Self::Time(e)
    }
}

impl From<TrackError> for MidiError {
    fn from(e: TrackError) -> Self {
        Self::Track(e)
    }
}
