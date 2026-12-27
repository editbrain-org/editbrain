"""Reading an MXF file's header with pyaaf2: which Avid clip and media it is, and its format.

The one module that touches pyaaf2's MXF reader. It reads only the header partition (a
few hundred kilobytes), opens the file read-only, and never reads the picture or sound.
"""

from __future__ import annotations

import dataclasses
import io
import types

from dataclasses import dataclass
from typing import Any

from aaf2 import mxf  # type: ignore[import-untyped]

from .types import ClipId, EditRate, FileId, Kind, Units

# pyaaf2's MXFFile opens its path with io.open(path, 'rb'), whose buffer is the file's
# st_blksize: a megabyte on the NAS's SMB mount, so each header read pulled in 1 MB for a
# header of a few hundred kilobytes at most, every file's read spanning the array's disks.
# Its small reads go through a 64 KB buffer instead (the module's one use of io). Measured
# on a NAS (a feature project's dailies, 16 threads, fresh files): 14 -> 20 files a
# second, the same IDs read; the disks' seeks are the limit either way.
HEADER_BUFFER = 64 * 1024
mxf.io = types.SimpleNamespace(open=lambda path, mode: io.open(path, mode, buffering=HEADER_BUFFER))

# Picture coding labels (SMPTE ULs, the bytes after 060e2b34.0401.01xx.) by family.
CODINGS = (
    ("04010202.71", "DNxHD/DNxHR"),
    ("04010202.0103", "ProRes"),
    ("04010202.0106", "ProRes"),
    ("04010202.0101", "MPEG-2"),
    ("04010202.0102", "DV"),
    ("04010202.0110", "H.264"),
    ("04010202.0301", "JPEG 2000"),
    ("04010201", "uncompressed"),
)


@dataclass(frozen=True)
class MediaFile:
    path: str
    size: int
    mtime_ns: int
    file_id: FileId | None = None  # the file package: what a clip's track plays
    clip_id: ClipId | None = None  # the material package: Avid's master clip
    name: str = ""
    kind: Kind = Kind.OTHER
    rate: EditRate | None = None
    length: Units = Units(0)
    codec: str = ""
    width: int | None = None
    height: int | None = None
    channels: int | None = None
    track: int | None = None  # the file's own track number, as written
    error: str | None = None


# Every MXF begins with a partition key, 06 0e 2b 34 (SMPTE's prefix).
MXF_KEY = bytes.fromhex("060e2b34")


def head_error(path: str, size: int) -> str | None:
    """What is wrong with the file's first bytes, if anything (kept in the index, and read
    there by how it begins: in English)."""
    if size == 0:
        return "empty: the file has no bytes"  # not text
    try:
        # Unbuffered: on the NAS's mount a buffered read of 16 bytes fetches a block
        # of a megabyte or more (st_blksize), a hundred gigabytes over the index.
        with open(path, "rb", buffering=0) as f:
            head = f.read(16)
    except OSError as e:
        return f"unreadable: {e}"
    if head[:4] != MXF_KEY:
        # A feature project's dailies had files whose first blocks are zeros
        # (their header overwritten, the picture after it still there).
        what = "the header is zeros" if not head.strip(b"\0") else "it does not begin as an MXF does"  # not text
        return f"damaged: {what}"
    return None


def read_mxf(path: str, size: int, mtime_ns: int) -> MediaFile:
    err = head_error(path, size)
    if err is not None and not err.startswith("damaged"):
        return MediaFile(path, size, mtime_ns, error=err)
    try:
        m = _read(path, size, mtime_ns)
    except Exception as e:  # damaged, truncated or not Avid's: reported, never fatal
        return MediaFile(path, size, mtime_ns, error=err or f"{type(e).__name__}: {e}")
    # A damaged file can still say whose it is: the footer keeps a copy of the header's
    # metadata. It is kept with its IDs and the error, so a plan can name it exactly.
    return m if err is None else dataclasses.replace(m, error=err)


def _read(path: str, size: int, mtime_ns: int) -> MediaFile:
    f = mxf.MXFFile(path)  # opens the path 'rb' and stops at the first body partition
    material: Any = None
    file_pkg: Any = None
    descriptor: Any = None
    for p in f.packages():
        name = type(p).__name__
        if name == "MXFMaterialPackage" and material is None:
            material = p
        elif name == "MXFSourcePackage" and file_pkg is None:
            d = p.resolve_ref("Descriptor")  # not text
            dname = type(d).__name__ if d is not None else ""
            if d is not None and "Tape" not in dname and "Import" not in dname:
                file_pkg, descriptor = p, d
    if file_pkg is None:
        return MediaFile(path, size, mtime_ns, error="no file package (not Avid media?)")  # not text
    data = descriptor.data
    dname = type(descriptor).__name__
    kind = Kind.SOUND if "PCM" in dname or "Sound" in dname or "WAVE" in dname else Kind.PICTURE
    rate_text = str(data.get("SampleRate") or "") or None
    rate = EditRate.of(rate_text) if rate_text else None
    # The file package's picture or sound track (not its timecode track): its number as
    # the file gives it (not the clip's channel: the bins say which file is which), and
    # its length when the descriptor's was left at 0 (as some writers leave it).
    track = None
    slot_length = 0
    for slot in file_pkg.iter_strong_refs("Slots"):  # not text
        seg = slot.resolve_ref("Segment")  # not text
        datadef = str(seg.data.get("DataDef") or "") if seg is not None else ""
        if "Timecode" in datadef:
            continue
        n = slot.data.get("PhysicalTrackNumber")
        track = int(str(n)) if n is not None else None
        slot_length = int(str(seg.data.get("Length") or 0)) if seg is not None else 0
        break
    length = int(str(data.get("Length") or 0)) or slot_length
    return MediaFile(
        path=path, size=size, mtime_ns=mtime_ns,
        file_id=FileId(str(file_pkg.mob_id)),
        clip_id=ClipId(str(material.mob_id)) if material is not None else None,
        name=str(material.data.get("Name") or "") if material is not None else "",
        kind=kind, rate=rate, length=Units(length),
        codec=_codec(kind, data),
        width=_int(data.get("StoredWidth")), height=_int(data.get("StoredHeight")),
        channels=_int(data.get("Channels")), track=track,
    )


def _int(v: Any) -> int | None:
    try:
        return int(str(v)) if v is not None else None
    except ValueError:
        return None


def _codec(kind: Kind, data: Any) -> str:
    if kind is Kind.SOUND:
        bits = data.get("QuantizationBits")
        rate = data.get("AudioSamplingRate")
        return f"PCM {bits}-bit {str(rate).split('/')[0]} Hz" if bits else "PCM"
    # A graphic's matte: Avid keeps an imported picture's alpha in a file of its own, one
    # channel of A (8- or 10-bit), beside the picture's file under the same clip.
    try:
        layout = list(data.get("PixelLayout") or [])
        if layout and all(int(c["Code"]) == 65 for c in layout):
            return f"alpha matte {int(layout[0]['Size'])}-bit"  # not text
    except (TypeError, KeyError, ValueError):
        pass
    # Avid names its DNx flavors by compression ID (CID).
    cid = _int(data.get("ResolutionID"))
    if cid is not None and cid in DNX:
        return DNX[cid]
    if cid is not None and cid in AVID_RESOLUTIONS:
        return AVID_RESOLUTIONS[cid]
    coding = str(data.get("PictureEssenceCoding") or data.get("Compression") or "")
    # pyaaf2 prints a UL with its two halves swapped: the coding's own bytes come first.
    flat = coding.replace("-", "").lower()
    for label, family in CODINGS:
        if flat.startswith(label.replace(".", "")):
            return family
    if cid:
        return f"Avid resolution {cid}"  # not text
    return "uncompressed" if not coding else f"unknown ({coding})"


# Avid DNxHD and DNxHR by compression ID: the bit rate is at 23.976/24 fps.
DNX = {  # not text: the formats' own names, kept in the index
    1235: "DNxHD 175x/185x (10-bit)", 1237: "DNxHD 115/120", 1238: "DNxHD 175/185",
    1241: "DNxHD 185x (10-bit, interlaced)", 1242: "DNxHD 120 (interlaced)",
    1243: "DNxHD 185 (interlaced)", 1244: "DNxHD 120 (thin raster)",
    1250: "DNxHD 720p 90x (10-bit)", 1251: "DNxHD 720p 90", 1252: "DNxHD 720p 60",
    1253: "DNxHD 36", 1258: "DNxHD 720p 45", 1259: "DNxHD 1080p 80",
    1260: "DNxHD 1080i 80", 1270: "DNxHR 444", 1271: "DNxHR HQX", 1272: "DNxHR HQ",
    1273: "DNxHR SQ", 1274: "DNxHR LB",
}

# Avid's other resolution IDs, as found on a feature project's shares and read by FFmpeg.
AVID_RESOLUTIONS = {3710: "ProRes 422 HQ", 3790: "ProRes 4444"}
