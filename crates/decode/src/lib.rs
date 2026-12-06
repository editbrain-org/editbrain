//! The engine's decoder: a thin wrapper over libavcodec through a small C shim
//! (`shim/eb_decode.c`), so Rust never sees FFmpeg's struct layouts.

use std::ffi::{CStr, CString, c_char, c_int, c_long};

use media::codec::{DecodeError, Decoder, Packet, ResolutionLevel};
use media::frame::{FrameDescriptor, PixelFormat};

#[repr(C)]
struct EbDecoder {
    _private: [u8; 0],
}

#[repr(C)]
struct EbFrameInfo {
    width: c_int,
    height: c_int,
    pix_fmt: *const c_char,
}

unsafe extern "C" {
    fn eb_dec_open(codec: *const c_char, threads: c_int, extra: *const u8, extra_len: c_int, width: c_int, height: c_int, tag: std::ffi::c_uint, err: *mut c_char, errlen: c_int) -> *mut EbDecoder;
    fn eb_dec_close(d: *mut EbDecoder);
    fn eb_dec_decode(
        d: *mut EbDecoder,
        data: *const u8,
        size: c_int,
        out: *mut u8,
        outlen: c_long,
        info: *mut EbFrameInfo,
        err: *mut c_char,
        errlen: c_int,
    ) -> c_long;
}

fn err_string(buf: &[c_char]) -> String {
    unsafe { CStr::from_ptr(buf.as_ptr()) }.to_string_lossy().into_owned()
}

/// The picture codecs the engine decodes as they are: every frame of each decodes on its
/// own (intraframe), which seeking, scrubbing and playing backward rest on.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PictureCodec {
    /// DNxHD and DNxHR: the house format, and what ingest makes.
    Dnx,
    /// Apple ProRes, cut where it is.
    ProRes,
    /// CineForm: what ingest makes of 12-bit footage, and cut where it is.
    CineForm,
}

/// What a catalog's `profile` starts with for a ProRes picture ("ProRes HQ").
pub const PRORES_PROFILE: &str = "ProRes ";

/// What a catalog's `profile` starts with for a CineForm picture ("CineForm RGB 12-bit").
pub const CINEFORM_PROFILE: &str = "CineForm ";

impl PictureCodec {
    /// libavcodec's name for its decoder.
    pub fn ffmpeg(self) -> &'static str {
        match self {
            PictureCodec::Dnx => "dnxhd",
            PictureCodec::ProRes => "prores",
            PictureCodec::CineForm => "cfhd",
        }
    }

    /// From a catalog's `profile` ("DNXHR HQX", "ProRes HQ", "CineForm RGB 12-bit"): DNx
    /// unless it says otherwise.
    pub fn of_profile(profile: &str) -> PictureCodec {
        if profile.starts_with(PRORES_PROFILE) {
            PictureCodec::ProRes
        } else if profile.starts_with(CINEFORM_PROFILE) {
            PictureCodec::CineForm
        } else {
            PictureCodec::Dnx
        }
    }

    /// From FFmpeg's name for the codec, when it is one the engine decodes.
    pub fn of_ffmpeg(codec: &str) -> Option<PictureCodec> {
        [PictureCodec::Dnx, PictureCodec::ProRes, PictureCodec::CineForm].into_iter().find(|c| c.ffmpeg() == codec)
    }

    /// The catalog's `profile` for a picture of this codec whose own profile FFmpeg
    /// calls `profile`, in `pix_fmt`.
    pub fn catalog_profile(self, profile: &str, pix_fmt: &str) -> String {
        match self {
            PictureCodec::Dnx => profile.to_string(),
            PictureCodec::ProRes => format!("{PRORES_PROFILE}{profile}"),
            PictureCodec::CineForm => format!("{CINEFORM_PROFILE}{}", if pix_fmt.starts_with("gbr") { "RGB 12-bit" } else { "422 10-bit" }),
        }
    }

    /// For a person to read.
    pub fn name(self) -> &'static str {
        match self {
            PictureCodec::Dnx => "DNx",
            PictureCodec::ProRes => "ProRes",
            PictureCodec::CineForm => "CineForm",
        }
    }
}

/// A picture decoder (DNx, ProRes or CineForm). One per decode thread; each holds its own libavcodec context.
pub struct DnxhrDecoder {
    raw: *mut EbDecoder,
    descriptor: FrameDescriptor,
}

// The context is only ever used by the thread that owns the decoder.
unsafe impl Send for DnxhrDecoder {}

impl DnxhrDecoder {
    /// `descriptor` is what the catalog says the stream holds; `threads` is how many
    /// slice threads one frame may use (1 for throughput, more for latency).
    pub fn new(descriptor: FrameDescriptor, threads: usize) -> Result<DnxhrDecoder, DecodeError> {
        DnxhrDecoder::for_codec(PictureCodec::Dnx, descriptor, threads)
    }

    /// As `new`, for a picture of `codec`.
    pub fn for_codec(codec: PictureCodec, descriptor: FrameDescriptor, threads: usize) -> Result<DnxhrDecoder, DecodeError> {
        let name = CString::new(codec.ffmpeg()).unwrap();
        let mut err = [0 as c_char; 256];
        // ProRes at 12 bits is 4444 (or XQ, the same to the decoder), and says so.
        let tag = if codec == PictureCodec::ProRes && descriptor.format.picture().bit_depth() == 12 { u32::from_le_bytes(*b"ap4h") } else { 0 };
        let raw = unsafe { eb_dec_open(name.as_ptr(), threads as c_int, std::ptr::null(), 0, 0, 0, tag, err.as_mut_ptr(), err.len() as c_int) };
        if raw.is_null() {
            return Err(DecodeError::Backend(err_string(&err)));
        }
        Ok(DnxhrDecoder { raw, descriptor })
    }
}

impl Drop for DnxhrDecoder {
    fn drop(&mut self) {
        unsafe { eb_dec_close(self.raw) }
    }
}

impl Decoder for DnxhrDecoder {
    fn descriptor(&self, _level: ResolutionLevel) -> FrameDescriptor {
        // DNxHR can't decode at reduced size.
        self.descriptor
    }

    fn decode(&mut self, packet: Packet<'_>, _level: ResolutionLevel, out: &mut [u8]) -> Result<FrameDescriptor, DecodeError> {
        let need = self.descriptor.bytes() as usize;
        if out.len() < need {
            return Err(DecodeError::BufferTooSmall { have: out.len(), need });
        }
        let mut info = EbFrameInfo { width: 0, height: 0, pix_fmt: std::ptr::null() };
        let mut err = [0 as c_char; 256];
        let n = unsafe {
            eb_dec_decode(
                self.raw,
                packet.data.as_ptr(),
                packet.data.len() as c_int,
                out.as_mut_ptr(),
                out.len() as c_long,
                &mut info,
                err.as_mut_ptr(),
                err.len() as c_int,
            )
        };
        if n < 0 {
            return Err(DecodeError::Corrupt { frame: packet.frame, reason: err_string(&err) });
        }
        let name = if info.pix_fmt.is_null() { "?".into() } else { unsafe { CStr::from_ptr(info.pix_fmt) }.to_string_lossy() };
        let got = FrameDescriptor {
            width: info.width as u32,
            height: info.height as u32,
            format: PixelFormat::from_ffmpeg(&name).ok_or_else(|| DecodeError::Backend(format!("unexpected pixel format {name}")))?,
            color: self.descriptor.color,
        };
        if got != self.descriptor || n as usize != need {
            return Err(DecodeError::Corrupt {
                frame: packet.frame,
                reason: format!("decoded {got:?} ({n} bytes), catalog says {:?}", self.descriptor),
            });
        }
        Ok(got)
    }
}


/// An alpha element's decoder (FFV1, lossless gray): one frame's alpha into the plane
/// after its picture's, as `PixelFormat::alpha_ffmpeg` names it for the picture.
pub struct AlphaDecoder {
    raw: *mut EbDecoder,
    width: u32,
    height: u32,
    pix_fmt: &'static str,
}

// As DnxhrDecoder: only ever used by the thread that owns it.
unsafe impl Send for AlphaDecoder {}

impl AlphaDecoder {
    /// For frames `width` by `height` decoded as `pix_fmt` ("gray" or "gray16le"), of a
    /// stream whose codec configuration (its container's) is `extradata`.
    pub fn new(width: u32, height: u32, pix_fmt: &'static str, extradata: &[u8], threads: usize) -> Result<AlphaDecoder, DecodeError> {
        let name = CString::new("ffv1").unwrap();
        let mut err = [0 as c_char; 256];
        let raw = unsafe { eb_dec_open(name.as_ptr(), threads as c_int, extradata.as_ptr(), extradata.len() as c_int, width as c_int, height as c_int, 0, err.as_mut_ptr(), err.len() as c_int) };
        if raw.is_null() {
            return Err(DecodeError::Backend(err_string(&err)));
        }
        Ok(AlphaDecoder { raw, width, height, pix_fmt })
    }

    /// Bytes of one frame's alpha.
    pub fn bytes(&self) -> usize {
        self.width as usize * self.height as usize * if self.pix_fmt == "gray" { 1 } else { 2 }
    }

    /// Decode frame `frame`'s alpha from `data` into `out`, exactly `bytes()` long.
    pub fn decode(&mut self, frame: i64, data: &[u8], out: &mut [u8]) -> Result<(), DecodeError> {
        let need = self.bytes();
        if out.len() != need {
            return Err(DecodeError::BufferTooSmall { have: out.len(), need });
        }
        let mut info = EbFrameInfo { width: 0, height: 0, pix_fmt: std::ptr::null() };
        let mut err = [0 as c_char; 256];
        let n = unsafe { eb_dec_decode(self.raw, data.as_ptr(), data.len() as c_int, out.as_mut_ptr(), out.len() as c_long, &mut info, err.as_mut_ptr(), err.len() as c_int) };
        if n < 0 {
            return Err(DecodeError::Corrupt { frame, reason: format!("its alpha: {}", err_string(&err)) });
        }
        let name = if info.pix_fmt.is_null() { "?".into() } else { unsafe { CStr::from_ptr(info.pix_fmt) }.to_string_lossy() };
        if info.width as u32 != self.width || info.height as u32 != self.height || name != self.pix_fmt || n as usize != need {
            return Err(DecodeError::Corrupt {
                frame,
                reason: format!("its alpha decoded {}x{} {name}, the catalog says {}x{} {}", info.width, info.height, self.width, self.height, self.pix_fmt),
            });
        }
        Ok(())
    }
}

impl Drop for AlphaDecoder {
    fn drop(&mut self) {
        unsafe { eb_dec_close(self.raw) }
    }
}
