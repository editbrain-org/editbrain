//! What a decoded frame is, independent of size and bit depth.

/// Pixel layouts the engine handles. Planar YUV comes from decoders; RGBA float is the
/// compositor's working space; 8-bit R'G'B'A with straight alpha is what the engine
/// draws itself (titles), one packed plane. The `a` formats are a picture with its
/// alpha element's plane after its own (`alpha_bytes`): full size, straight or
/// premultiplied as its clip says, 8-bit after an 8-bit picture and full-scale 16-bit
/// after a 10-bit one, so a 16-bit matte keeps every level.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PixelFormat {
    Yuv422p8,
    Yuv422p10,
    Yuv422p12,
    Yuv444p10,
    Yuv444p12,
    Gbrp10,
    Gbrp12,
    RgbaF16,
    RgbaF32,
    Rgba8,
    Yuva422p8,
    Yuva422p10,
    Yuva444p10,
    Gbrap10,
}

impl PixelFormat {
    pub fn bit_depth(self) -> u8 {
        match self {
            PixelFormat::Yuv422p8 | PixelFormat::Rgba8 | PixelFormat::Yuva422p8 => 8,
            PixelFormat::Yuv422p10 | PixelFormat::Yuv444p10 | PixelFormat::Gbrp10 => 10,
            PixelFormat::Yuva422p10 | PixelFormat::Yuva444p10 | PixelFormat::Gbrap10 => 10,
            PixelFormat::Yuv422p12 | PixelFormat::Yuv444p12 | PixelFormat::Gbrp12 => 12,
            PixelFormat::RgbaF16 => 16,
            PixelFormat::RgbaF32 => 32,
        }
    }

    /// The format FFmpeg names `name`, for the formats decoders hand the engine.
    pub fn from_ffmpeg(name: &str) -> Option<PixelFormat> {
        Some(match name {
            "yuv422p" => PixelFormat::Yuv422p8,
            "yuv422p10le" => PixelFormat::Yuv422p10,
            "yuv422p12le" => PixelFormat::Yuv422p12,
            "yuv444p10le" => PixelFormat::Yuv444p10,
            "yuv444p12le" => PixelFormat::Yuv444p12,
            "gbrp10le" => PixelFormat::Gbrp10,
            "gbrp12le" => PixelFormat::Gbrp12,
            _ => return None,
        })
    }

    /// The picture with an alpha element's plane after it, if there is one of it.
    pub fn with_alpha(self) -> Option<PixelFormat> {
        Some(match self {
            PixelFormat::Yuv422p8 => PixelFormat::Yuva422p8,
            PixelFormat::Yuv422p10 => PixelFormat::Yuva422p10,
            PixelFormat::Yuv444p10 => PixelFormat::Yuva444p10,
            PixelFormat::Gbrp10 => PixelFormat::Gbrap10,
            _ => return None,
        })
    }

    /// The picture alone: an `a` format without its alpha plane, any other as it is.
    pub fn picture(self) -> PixelFormat {
        match self {
            PixelFormat::Yuva422p8 => PixelFormat::Yuv422p8,
            PixelFormat::Yuva422p10 => PixelFormat::Yuv422p10,
            PixelFormat::Yuva444p10 => PixelFormat::Yuv444p10,
            PixelFormat::Gbrap10 => PixelFormat::Gbrp10,
            f => f,
        }
    }

    /// Whether it carries an alpha element's plane.
    pub fn has_alpha_plane(self) -> bool {
        self.picture() != self
    }

    /// The alpha plane's code for opaque: 255, or 65535 for a full-scale 16-bit plane.
    pub fn alpha_max(self) -> u32 {
        if self.sample_bytes() == 1 { 255 } else { 65535 }
    }

    /// FFmpeg's gray format an alpha element is decoded as, for this picture's plane.
    pub fn alpha_ffmpeg(self) -> &'static str {
        if self.picture().sample_bytes() == 1 { "gray" } else { "gray16le" }
    }

    /// Width and height divisors of each plane, for the planar formats.
    pub fn planes(self) -> &'static [(u32, u32)] {
        match self {
            PixelFormat::Yuv422p8 | PixelFormat::Yuv422p10 | PixelFormat::Yuv422p12 => &[(1, 1), (2, 1), (2, 1)],
            PixelFormat::Yuv444p10 | PixelFormat::Yuv444p12 | PixelFormat::Gbrp10 | PixelFormat::Gbrp12 => {
                &[(1, 1), (1, 1), (1, 1)]
            }
            PixelFormat::RgbaF16 | PixelFormat::RgbaF32 | PixelFormat::Rgba8 => &[(1, 1)],
            PixelFormat::Yuva422p8 | PixelFormat::Yuva422p10 => &[(1, 1), (2, 1), (2, 1), (1, 1)],
            PixelFormat::Yuva444p10 | PixelFormat::Gbrap10 => &[(1, 1), (1, 1), (1, 1), (1, 1)],
        }
    }

    /// Bytes of one texel of a plane: a sample, or for the packed formats all four.
    pub fn texel_bytes(self) -> u32 {
        match self {
            PixelFormat::Rgba8 => 4,
            PixelFormat::RgbaF16 => 8,
            PixelFormat::RgbaF32 => 16,
            _ => self.sample_bytes(),
        }
    }

    /// Bytes per sample: 1 for 8-bit, 2 for 10 to 16 bits, 4 for 32-bit float.
    pub fn sample_bytes(self) -> u32 {
        match self.bit_depth() {
            0..=8 => 1,
            9..=16 => 2,
            _ => 4,
        }
    }

    /// Bytes for one frame of this format, with samples above 8 bits stored in 16.
    pub fn frame_bytes(self, width: u32, height: u32) -> u64 {
        let px = width as u64 * height as u64;
        if self.has_alpha_plane() {
            return self.picture().frame_bytes(width, height) + px * self.sample_bytes() as u64;
        }
        let sample = if self.bit_depth() > 8 { 2 } else { 1 };
        match self {
            PixelFormat::Yuv422p8 | PixelFormat::Yuv422p10 | PixelFormat::Yuv422p12 => {
                px * 2 * sample
            }
            PixelFormat::Yuv444p10 | PixelFormat::Yuv444p12 | PixelFormat::Gbrp10 | PixelFormat::Gbrp12 => {
                px * 3 * sample
            }
            PixelFormat::RgbaF16 => px * 8,
            PixelFormat::RgbaF32 => px * 16,
            PixelFormat::Rgba8 => px * 4,
            PixelFormat::Yuva422p8 | PixelFormat::Yuva422p10 | PixelFormat::Yuva444p10 | PixelFormat::Gbrap10 => unreachable!("counted above"),
        }
    }
}

/// Color metadata as ITU-T H.273 code points, the same numbers MOV `colr` atoms and
/// FFmpeg use. 2 means unspecified.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct ColorInfo {
    pub primaries: u8,
    pub transfer: u8,
    pub matrix: u8,
    pub full_range: bool,
}

impl ColorInfo {
    pub const REC709: ColorInfo = ColorInfo { primaries: 1, transfer: 1, matrix: 1, full_range: false };

    /// From the catalog's H.273 codes; Y'CbCr from ingest is always limited range.
    pub fn from_codes((primaries, transfer, matrix): (u8, u8, u8)) -> ColorInfo {
        ColorInfo { primaries, transfer, matrix, full_range: false }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct FrameDescriptor {
    pub width: u32,
    pub height: u32,
    pub format: PixelFormat,
    pub color: ColorInfo,
}

impl FrameDescriptor {
    pub fn bytes(&self) -> u64 {
        self.format.frame_bytes(self.width, self.height)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sizes_match_plan_budget() {
        // Plan: 1080p 8-bit 4:2:2 is about 4.1 MB; 8K 16-bit RGB about 199 MB.
        assert_eq!(PixelFormat::Yuv422p8.frame_bytes(1920, 1080), 4_147_200);
        let k8 = PixelFormat::Gbrp12.frame_bytes(7680, 4320);
        assert_eq!(k8, 199_065_600);
    }

    #[test]
    fn an_alpha_plane_follows_the_picture_at_full_size() {
        for f in [PixelFormat::Yuv422p8, PixelFormat::Yuv422p10, PixelFormat::Yuv444p10, PixelFormat::Gbrp10] {
            let a = f.with_alpha().unwrap();
            assert!(a.has_alpha_plane() && !f.has_alpha_plane() && a.picture() == f && a.bit_depth() == f.bit_depth());
            assert_eq!(a.planes().len(), 4);
            assert_eq!(a.planes()[3], (1, 1));
            assert_eq!(a.frame_bytes(1920, 1080), f.frame_bytes(1920, 1080) + 1920 * 1080 * f.sample_bytes() as u64);
            // The sum of its planes, as the stager and uploads lay them out.
            let sum: u64 = a.planes().iter().map(|&(dx, dy)| 1920u64.div_ceil(dx as u64) * 1080u64.div_ceil(dy as u64) * a.sample_bytes() as u64).sum();
            assert_eq!(sum, a.frame_bytes(1920, 1080));
        }
        assert_eq!(PixelFormat::Yuva422p8.alpha_max(), 255);
        assert_eq!(PixelFormat::Yuva444p10.alpha_max(), 65535);
        assert_eq!(PixelFormat::Yuv422p8.alpha_ffmpeg(), "gray");
        assert_eq!(PixelFormat::Gbrp10.alpha_ffmpeg(), "gray16le");
        assert!(PixelFormat::Yuv422p12.with_alpha().is_none());
    }
}
