# Media Spec

What every file that passes ingest looks like. The engine reads only files that meet this spec, through the frame index built at ingest, besides what it generates itself (titles, color clips, bars, leaders, tone and silence, none of them files). The rules are in `crates/ingest` (`plan.rs`, `validate.rs`).

## Container

- QuickTime MOV, not fragmented. The `moov` atom must be present and complete. This is what ingest writes.
- An original used where it is may also be MXF holding DNx picture, PCM sound, or both: Avid's media files (one track a file, its essence one run cut by the index table's frame size) or a file with a frame of each track in turn. `ingest::mxf` finds where each frame and sample lies; ingest proves it against FFmpeg's reading, decodes frames from those bytes, and compares the sound's first second, as for QuickTime. An MXF whose streams are right but whose layout the reader cannot follow (a header written over, a wrapping it does not know) is made anew in the library, its picture copied as it is, and its job says why.
- One video track and up to 24 audio tracks. Optional `tmcd` timecode track.
- Every video sample has an explicit byte offset and size in the sample table (`stco`/`co64`, `stsc`, `stsz`).

## Video

- Codec: DNxHD or DNxHR, and CineForm for 12-bit pictures; intraframe only. Every frame decodes on its own.
- **A DNx picture is kept as it is, never encoded again** (an offline file saved in a bigger format is waste). Every DNxHD (Avid's 36, 45, 80, 115/120, 175, 185 and the rest; 8- or 10-bit 4:2:2) and every DNxHR profile (LB, SQ, HQ, HQX, 444) is used where it is in QuickTime or MXF (an Avid MXF of DNxHD 36 plays from the MXF), or copied unchanged. It must still be progressive, at a constant supported rate, upright, and of square pixels; otherwise it is encoded as below.
- Thin-raster DNxHD (1440x1080 stored, shown at 1920, and the like) is encoded again at the width it is shown at, its pixels made square: the engine draws square pixels.
- Anything else is encoded, its profile following the source, and **never a bigger profile than the source needs**: an 8-bit source goes to the smallest of DNxHR LB, SQ and HQ that holds as much picture as it does (its data rate in bits a pixel a frame, against LB's 0.73 and SQ's 2.34), so an offline file (Avid's JFIF 15:1s, 10:1 and the like, an H.264 proxy, DV) goes to DNxHR LB. A source whose data rate isn't known goes to HQ. 10-bit and 4:4:4 sources go as the table says:

| Source | Profile | Pixel format (`media::frame::PixelFormat`) |
| --- | --- | --- |
| 8-bit 4:2:0 or 4:2:2 | DNxHR LB, SQ or HQ, by its data rate (HQ when not known) | `Yuv422p8` |
| 10-bit 4:2:0 or 4:2:2 | DNxHR HQX | `Yuv422p10` |
| 10-bit 4:4:4 or RGB | DNxHR 444 | `Yuv444p10`, or `Gbrp10` for RGB |
| 12-bit and deeper, without alpha | CineForm, 12-bit R'G'B', at its finest setting | `Gbrp12` |

- ProRes 4444 and 4444 XQ without alpha are cut where they are at their 12 bits (4:4:4), in QuickTime, as the ProRes 422 family is at 10. The compositor's half-float working space is exact to 10 bits; Settings ▸ Color ▸ Working space set to full keeps every 12-bit level. Other sources of 12 bits and more are made CineForm, 12-bit R'G'B' (FFmpeg writes DNxHR to 10 bits; its CineForm holds 12, and only as R'G'B'). At its finest setting a UHD frame is about the size of DNxHR 444's and closer to the source. A Y'CbCr source is taken to R'G'B' by its own matrix, or by BT.709 where it names none, as the engine reads an untagged picture. R'G'B' holds nothing past black and white, so what such a source carries beyond them (super-whites, colors outside the range) is clipped as it is made; ProRes 4444, cut where it is, keeps them. A CineForm file in QuickTime, 12-bit R'G'B' or 10-bit 4:2:2, is cut where it is like DNx and ProRes. CineForm R'G'B' does not say what range its values are in, and its writers differ: FFmpeg, which makes the library's own, writes and reads the whole range; DaVinci Resolve writes and reads video's range (black at 16 of 255, white at 235). The engine reads R'G'B' as the whole range. So a CineForm R'G'B' file FFmpeg did not write (its picture's `encoder` tag says who did) is taken to be in video's range and is made anew with its values spread to the whole range, the note saying so; measured on Resolve's render it is then the same picture as Resolve's ProRes 4444 (52 dB). The other way, a library CineForm file opened in Resolve needs its clip's Data Levels set to Full there. One frame of CineForm decodes on one thread, so a single UHD frame takes longer to show than DNxHR's, whose slices decode side by side; played, the decode threads share the frames and System analytics says how many layers the machine holds. A 12-bit source with alpha (ProRes 4444 decodes as 12-bit) is the exception: its picture is taken to 10-bit, the ingest note saying so, and its alpha is kept as an alpha element (below).
- DNxHR 444 whose color transform is chosen block by block (DaVinci Resolve writes its DNxHR 444 12-bit this way) is rejected: FFmpeg decodes it to the wrong colors. The note says to render ProRes 4444 or DNxHR HQX instead.
- Alpha: a source with its own alpha (`yuva*`, `gbrap*`, `ya*`, `rgba`, `argb`, `pal8` and the like) is transcoded as any other, its picture to the profile above, always (never kept as it is, since DNxHR has no alpha), and its alpha into an **alpha element** beside it (below). The picture's pixel format then carries the element as a fourth plane after the picture's: `Yuva422p8`, `Yuva422p10`, `Yuva444p10` or `Gbrap10`. An alpha found opaque through every frame is not kept, the note saying so, and the file is solid like any other.

- Size: the source's native size. Width and height even.
- Scan: progressive. Interlaced sources are deinterlaced at ingest with `bwdif` at their original frame rate.
- Orientation: upright. A source whose display matrix (or rotate tag) turns it, as a phone held upright records, is transcoded with the turn applied (FFmpeg applies it as it decodes), even when it is otherwise in the house format; portrait comes out portrait, and a file in the library never carries a turn (validation refuses one).
- Frame rate: constant, and one of 24000/1001, 24, 25, 30000/1001, 30, 50, 60000/1001 or 60 (`media::time::Rate::SUPPORTED`); a clip may also be 47.952, 48, 100, 119.88 or 120 (`Rate::CLIP_RATES`: high-frame-rate footage kept at its own rate; sequences stay at the eight). Ingest finds variable frame rate by scanning packet timestamps, because phones often declare a clean rate in the stream header.
    - A source is constant when its frames are evenly spaced (within one time-base tick) and the measured rate is within 0.1% of a supported declared rate.
    - Otherwise it's conformed, keeping its running time. The target is the declared rate when that's supported and the measured average is within 5% of it; phones declare 30 and drop frames in low light, so they average below 30. Failing that, the target is the supported rate nearest the average.
    - A conformed source whose last frames give no picture (a screen recorder's closing frame, timed after a gap, which no decoder returns) is made at the length of the picture that is there, up to a second short of its counted running time, and its sound fitted to that; the job's note says how many frames. More than a second short is refused.
    - Every conform is logged in the catalog.
- Color: a `colr` atom with H.273 primaries, transfer and matrix (`media::frame::ColorInfo`). The values are copied from the source; unknown stays 2 (unspecified) and is never guessed. Range is limited: ingest writes `tv`, and the engine reads Y'CbCr as limited range. What the engine does with the tags is Color management in docs/engine.md.

## Camera raw

Blackmagic RAW (`.braw`), RED R3D (`.R3D`), ARRIRAW (`.mxf`, `.ari`) and ProRes RAW (`.mov`) are developed once, at ingest, and kept in the library as 12-bit CineForm. The raw file is never played and never changed; it stays the clip's source.

- **Who reads it.** No open decoder reads these formats, and their makers' terms do not let an open project include theirs. So editbrain ships none: it uses the maker's own tool where it is installed on the machine. Blackmagic RAW is read by Blackmagic's RAW SDK, through a small helper (`scripts/raw/braw_develop.cpp`) built against the SDK on the machine; RED R3D by RED's REDline; ARRIRAW by the ARRI Reference Tool's command line (`art-cmd`). `scripts/raw_setup.sh` finds them, builds the helper, and writes where they are to `tools.json` in the raw folder (`EDITBRAIN_RAW`, else `editbrain/raw` in the data folder). A raw file whose tool is not set up is rejected, the note naming the tool and the script.
- **ProRes RAW.** It has no maker's tool on Linux, and FFmpeg (8 and newer; `scripts/raw_setup.sh --ffmpeg` says where one is, and the one on the PATH is taken if it is new enough) decodes it only as far as the sensor's samples. editbrain develops those itself (`Sensor` in `crates/ingest/src/raw.rs`), by what each frame's header carries: the samples are scaled between the sensor's black and full values; red and blue are multiplied by the header's white balance, each sample held at the sensor's full value (past it a site has no reading, and balanced unheld would tint the highlights); the two colors each site lacks are worked out from its neighbors by Malvar, He and Cutler's high-quality linear interpolation; the header's matrix and gain take the camera's colors to scene-linear CIE XYZ, and from there to Rec. 2020; and the picture is written in Apple Log, whose range holds the gain's headroom. The clip's space is Apple Log / Rec. 2020. The margins the header says to leave out are left out. The first frame's header is used for the whole clip. Measured on an Atomos recording against DaVinci Resolve's develop of the same frame, the colors agree to a part in a thousand in each channel; Resolve's is a little softer.
- **What it is developed to.** For the makers' tools, the camera's own log curve and wide gamut, as shot (white balance, ISO), with no look, LUT or gamut compression: Blackmagic Design Film in Blackmagic Wide Gamut (generation 5), RED Log3G10 in REDWideGamutRGB (REDline's primary development), ARRI LogC4 in ARRI Wide Gamut 4 (LogC3 in Wide Gamut 3 for a camera older than the ALEXA 35). The catalog records that space as the clip's, and the clip plays converted from it like any log file from that camera (Color, in the help). The tools' frames are 16-bit R'G'B', full range, holding the log curve's code values as they are; a log picture in R'G'B' planes is read that way, where a Y'CbCr file's code values are spread from 64 to 940.
- **How.** The develop is a stream into FFmpeg, which writes the CineForm file: the Blackmagic helper sends frames down a pipe; REDline and ARRI's tool write TIFF files, a second of them at a time, each read, sent on and deleted. REDline develops on the graphics card through CUDA where it can, else on the processor. The file made is then ingested as any CineForm file is, so its frame index, validation, waveforms and proxies are the usual ones. A clip of one frame is a still that keeps its 12 bits.
- **What comes with it.** The clip's frame rate, every frame, and its timecode as the tool gives it. A Blackmagic RAW or ProRes RAW clip's sound comes with it. In a folder, a RED clip's later segments (`_002.R3D` on) and its `.RMD`, and a Blackmagic `.sidecar`, are parts of their clip, not clips of their own.
- **Sizes.** FFmpeg's CineForm encoder takes widths that are multiples of 16. A picture of another width made CineForm (a raw clip's, or any 12-bit source's) loses the odd columns, evenly from each side, and the note says so.

Not built: reading CineForm R'G'B' in video's range where it is (it is made anew); for ProRes RAW, bringing back highlights where only some of a site's colors are past full, a frame's own white balance where it changes within a clip, and sensor patterns other than the one FFmpeg decodes (red first); a RED or ARRI clip's sound (the note says how many channels were left); an anamorphic clip's pixels are kept as recorded, not unsqueezed (the note says by how much); choosing the develop's white balance, ISO or look, or developing a clip again with others.

## Audio

- Linear PCM, 48 kHz, 24-bit signed little-endian.
- One mono track per channel, up to 24 tracks. Channels past 24 are dropped and the count is logged in the catalog.
- That is what ingest writes. In an original used where it is, sound is read as it lies: 48 kHz PCM at 16, 24 or 32 bits, or 32-bit floating, in either byte order, with any number of channels to a track. Each channel plays as a mono track of its own, in the file's order, up to 24. Ingest proves the reading against FFmpeg's decoding of the first second of every track. Sound at another rate, or that is not PCM, is made anew in the library.
- Audio starts at the same time as video and is padded or trimmed to exactly the picture's length. Samples per frame follow the rate's exact cadence (`Rate::samples_in_frame`), for example 1602/1601 at 29.97.

## Sound-only files

Sound with no picture is kept as QuickTime holding only mono 24-bit 48 kHz PCM tracks, up to 24, all one length. A QuickTime file already holding 48 kHz PCM (in any of the layouts under Audio) is indexed where it is; anything else (WAV, MP3, AAC...) is rewritten, each channel its own track, and tracks from several streams padded to the longest. A Broadcast WAV's start comes from its `bext` time reference, to the sample, and its iXML gives the recorder's timecode rate and each track's name; a file without one starts at 0. Details are under Sound-only media in docs/engine.md.

## Stills

A still picture (PNG, JPEG, TIFF, BMP, WebP, EXR, DPX, TGA: anything FFmpeg reads with one of its image readers, and no sound) becomes one frame of DNxHR in QuickTime, at 24000/1001, marked a still in the catalog (`still`). Its format follows the picture's as for video: RGB to DNxHR 444 10-bit, a JPEG's YUV to DNxHR HQ (or HQX for 10-bit). A palette picture is RGB. Any bit depth is taken (16-bit to 10-bit). An odd width or height loses its last column or row, and the note says so. Untagged color is sRGB (BT.709 primaries, the sRGB curve); a JPEG keeps its BT.601 matrix. A picture with transparency gets its alpha element as video does.

A still plays its one frame for as long as it is cut in: the engine opens it as a held clip (as titles are drawn), so edits and trims are never stopped by the end of its media, it has handles either side for transitions, and it shows the same frame at any sequence rate. A still clip's length in a bin is set when it is made, from the Still length preference (`editing.still_seconds`, 5 seconds unless set). No proxies or transcripts are made of a still.

## Metadata kept from the source

- Start timecode, and whether it's drop-frame (29.97 and 59.94 only); for sound-only files, the start sample.
- Reel or tape name.
- Path and content hash (BLAKE3) of the camera original.
- Each sound track's channel role (FL, FR, FC, LFE...) from the stream's channel layout, and its name from a recorder's iXML. A production recorder's tracks are named but given no role.
- The camera's make and model, and its log curve when the file or a Sony XML sidecar says so; never guessed from the camera alone.
- Whether it was conformed (from what rate) or deinterlaced.

The catalog keeps a file's path relative to its library, or inside a media location, and whole only outside every one (Media locations in docs/engine.md).

## Beside each file

- Waveform peaks, made at ingest: `<library>/peaks/<media id>.peaks`, tied to the file's size and a hash of its audio chunk index.
- An alpha element, for a source with alpha: `<library>/media/<name>.alpha.mov` beside `<name>.mov`, FFV1 (lossless, every frame a keyframe, `-level 3 -g 1 -slices 16 -slicecrc 0`) in QuickTime, `gray` for an 8-bit picture or `gray16le` (full scale) for a 10-bit one, the same size and frame count as the picture. Its pixels are the source's alpha exactly. The catalog keeps its name, format, frame index and FFV1's configuration (its `glbl`); it is validated as the picture is (codec, format, size, frames against ffprobe), trashed with its picture, and found again beside it wherever the library goes.
- Proxies, made when needed: smaller DNxHR copies in chunks of 96 parent frames, `<library>/proxies/<media id>/<size>-<profile>/<first frame>.mov`, with no sound. Frame N of a proxy is frame N of its parent, and its color tags are the parent's (Proxies in docs/engine.md). A parent with an alpha element gives each chunk one too, `<first frame>.alpha.mov`, its alpha area-averaged to the proxy's size and taken to the proxy's depth without dither, so clear stays clear and solid solid.

## Validation gate

A file is indexed only if all of these hold (a sound-only file: the container and tracks, its chunk table against ffprobe's packets, and each track's first second read directly against FFmpeg's decoding):

1. The container and streams match this spec.
2. For every video frame, the offset and size from the sample table match `ffprobe -show_packets`.
3. The frame count times the frame duration equals the video track duration, and each audio track's sample count covers the same span to within one frame's cadence.
4. The first, middle and last frames, read with a direct `pread` at their offsets, decode without error.
