//! The codec interface. The reader finds a frame's bytes through the ingest index;
//! a decoder turns those bytes into pixels.

use crate::frame::FrameDescriptor;

/// Requested decode resolution. Level 0 is full size and each level halves both
/// dimensions. Wavelet codecs (HTJ2K, CineForm) can stop early; DNxHR can't, so it
/// always returns level 0 and the caller scales.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Default)]
pub struct ResolutionLevel(pub u8);

impl ResolutionLevel {
    pub const FULL: ResolutionLevel = ResolutionLevel(0);
}

#[derive(Debug, thiserror::Error)]
pub enum DecodeError {
    #[error("corrupt or truncated frame {frame}: {reason}")]
    Corrupt { frame: i64, reason: String },
    #[error("output buffer holds {have} bytes, frame needs {need}")]
    BufferTooSmall { have: usize, need: usize },
    #[error("decoder backend: {0}")]
    Backend(String),
}

/// One frame's compressed bytes, as read from the index.
pub struct Packet<'a> {
    pub frame: i64,
    pub data: &'a [u8],
}

/// A decoder for one stream. Intraframe only, so any frame decodes on its own and
/// instances can run on any thread of the decode pool.
pub trait Decoder: Send {
    /// What frames from this stream look like at `level`, before decoding any.
    fn descriptor(&self, level: ResolutionLevel) -> FrameDescriptor;

    /// Decode into `out` and return what was actually produced. That may be larger
    /// than requested: a codec that can't reduce returns full size.
    fn decode(
        &mut self,
        packet: Packet<'_>,
        level: ResolutionLevel,
        out: &mut [u8],
    ) -> Result<FrameDescriptor, DecodeError>;
}
