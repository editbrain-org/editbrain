"""The Avid project as the converter sees it: bins, clips, media files and sequences.

Plain frozen records with no tie to pyavb, so everything past the reader (bins.py) is
typed and testable without Avid's files.
"""

from __future__ import annotations

from fractions import Fraction

from dataclasses import dataclass, field
from enum import Enum
from typing import Union

from .types import ClipId, EditRate, FileId, Kind, Units


class Usage(Enum):
    """What an Avid composition is (Avid's usage code)."""

    MASTER = "master clip"  # not text
    SEQUENCE = "sequence"
    SUBCLIP = "subclip"
    GROUP = "group clip"  # not text
    # The composition a group clip chooses its angles from: each of its tracks one
    # angle's track, its leading filler where that angle starts. Read with its group,
    # never brought in alone.
    GROUP_ANGLES = "group angles"  # not text
    EFFECT = "effect clip"  # not text
    MOTION = "motion effect clip"  # not text
    PRECOMPUTE = "precompute"
    OTHER = "other"


@dataclass(frozen=True)
class MediaRef:
    """A file source mob as a bin describes it: the media a clip track plays."""

    file_id: FileId
    name: str
    kind: Kind
    rate: EditRate
    length: Units
    descriptor: str  # Avid's descriptor class: CDCIDescriptor, PCMADescriptor, ...
    width: int | None = None
    height: int | None = None
    channels: int | None = None
    sample_rate: EditRate | None = None
    volume_hint: str | None = None  # the drive Avid last saw it on


@dataclass(frozen=True)
class ClipTrack:
    kind: Kind
    index: int
    rate: EditRate
    length: Units
    # Where this track's picture or sound comes from: a media file, or another clip
    # (a subclip's master clip, a group's angles) at a start offset.
    media: FileId | None = None
    source: ClipId | None = None
    source_track: int | None = None
    start: Units = Units(0)
    # An imported graphic's alpha: Avid keeps it as a file of its own, a choice beside
    # the picture's in the track's essence group.
    alpha: FileId | None = None


@dataclass(frozen=True)
class Angle:
    """One track of a group clip's angles: a clip's track, starting `offset` into the
    group (at the group's rate)."""

    kind: Kind
    track: int  # its number among the angles' tracks of its kind (V2: the second angle's picture)
    clip: ClipId
    source_track: int
    offset: Units
    rate: EditRate


@dataclass(frozen=True)
class Clip:
    clip_id: ClipId
    name: str
    usage: Usage
    tracks: tuple[ClipTrack, ...]
    shown: bool  # placed in the bin by the user, not only kept for another clip's sake
    # A group clip's angles, and which each of its tracks plays ({"V1": 2}: the angles'
    # second picture track).
    angles: tuple[Angle, ...] = ()
    selected: tuple[tuple[str, int], ...] = ()


# A sequence's events, as far as the survey needs them.


@dataclass(frozen=True)
class Cut:
    length: Units
    clip: ClipId | None
    track: int
    start: Units
    # Every event's lengths and starts are at its own edit rate: a sound cut under a
    # mixed-rate adapter is at its clip's 23.976 in a sequence of 24.
    rate: EditRate | None = None


@dataclass(frozen=True)
class Gap:
    length: Units
    rate: EditRate | None = None


@dataclass(frozen=True)
class Transition:
    """Over the cut between the events either side, each overlapping it by its length;
    the cut is `cutpoint` into it."""

    length: Units
    effect: str
    rate: EditRate | None = None
    cutpoint: Units = Units(0)


@dataclass(frozen=True)
class Effect:
    length: Units
    effect: str
    inputs: tuple[Event, ...]
    # A motion effect's speed (source frames to the sequence's), and whether Avid put it
    # there itself to play a clip of another rate frame for frame (a mixed-rate adapter:
    # its audio time warps are 23.976 sound sped 1001/1000 to keep in step in 24).
    speed: Fraction | None = None
    adapter: bool = False
    rate: EditRate | None = None
    # Audio Pan Volume's fixed level (Avid's fixed point, 2**29 at unity) and pan (0 left,
    # 16384 center, 32768 right), each only when set.
    level: int | None = None
    pan: int | None = None


@dataclass(frozen=True)
class Group:
    """A cut from a group or multigroup clip: the angle chosen and the others."""

    length: Units
    selected: int
    angles: tuple[Event, ...]
    rate: EditRate | None = None


@dataclass(frozen=True)
class Nested:
    """Several events played as one (a sequence in a sequence's track)."""

    length: Units
    events: tuple[Event, ...]
    rate: EditRate | None = None


@dataclass(frozen=True)
class Keys:
    """Avid's rubber band (a ControlClip under Audio Pan Volume): level points, each an
    offset in frames from the effect's start (before it, in the handle, too) and a level
    in Avid's fixed point (2**29 at unity)."""

    length: Units
    points: tuple[tuple[Fraction, int], ...]
    rate: EditRate | None = None


Event = Union[Cut, Gap, Transition, Effect, Group, Nested, Keys]


@dataclass(frozen=True)
class Marker:
    position: Units
    track: str
    comment: str
    colour: str | None


@dataclass(frozen=True)
class SequenceTrack:
    kind: Kind
    index: int
    rate: EditRate
    events: tuple[Event, ...]


@dataclass(frozen=True)
class Sequence:
    clip_id: ClipId
    name: str
    rate: EditRate
    length: Units
    format: str | None  # Avid's own words for the sequence's format, as it shows them
    tracks: tuple[SequenceTrack, ...]
    markers: tuple[Marker, ...]
    shown: bool


@dataclass
class Bin:
    path: str  # relative to the project folder, with its folders
    clips: dict[ClipId, Clip] = field(default_factory=dict)
    sequences: dict[ClipId, Sequence] = field(default_factory=dict)
    media: dict[FileId, MediaRef] = field(default_factory=dict)
    # A bin that can't be read is reported, not fatal.
    error: str | None = None
    # Brought in for only some of its clips (Bringing in a bin): the others left out.
    partial: bool = False


@dataclass
class Project:
    folder: str
    bins: list[Bin] = field(default_factory=list)

    def clip(self, clip_id: ClipId) -> Clip | None:
        for b in self.bins:
            c = b.clips.get(clip_id)
            if c is not None:
                return c
        return None
