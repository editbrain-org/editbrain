"""The converter's IDs and times, each a type of its own (docs/avid-conversion.md, Its shape).

The conversion's bugs would be in IDs, timecodes and edit rates, so a type checker keeps
them apart: a clip's ID can't go where a media file's is wanted, and edit units are never
taken for seconds or for sound samples without saying at which rate.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from typing import NewType

# An Avid clip: a master clip, subclip, group clip or sequence (Avid's "mob" ID, a UMID).
ClipId = NewType("ClipId", str)
# A piece of media: Avid's file source mob, which is the MXF's file package.
FileId = NewType("FileId", str)
# A count of edit units at some track's edit rate: meaningless without the rate.
Units = NewType("Units", int)  # not text
# Sound samples at a file's sample rate.
Samples = NewType("Samples", int)  # not text


class Kind(Enum):
    PICTURE = "picture"
    SOUND = "sound"
    OTHER = "other"

    @staticmethod
    def of(media_kind: str | None) -> Kind:
        if media_kind == "picture":
            return Kind.PICTURE
        if media_kind == "sound":
            return Kind.SOUND
        return Kind.OTHER


@dataclass(frozen=True, order=True)
class EditRate:
    """An edit rate held exactly. Avid writes rates as floats (23.976...), so they are
    snapped to the nearest rate with a denominator of 1001 or less."""

    rate: Fraction

    @staticmethod
    def of(value: float | int | str | Fraction) -> EditRate:
        if isinstance(value, str) and "/" in value:
            num, den = value.split("/", 1)
            return EditRate(Fraction(int(num), int(den)))
        f = Fraction(value).limit_denominator(1001)
        # 23.976 and 29.97 come out as 2997/125 and so on: the video rates are n*1000/1001.
        for base in (24, 30, 48, 60, 120):
            ntsc = Fraction(base * 1000, 1001)
            if abs(f - ntsc) < Fraction(1, 1000):
                return EditRate(ntsc)
        return EditRate(f)

    def seconds(self, units: Units) -> Fraction:
        return Fraction(units) / self.rate

    def flicks(self, units: Units | int) -> int:
        """Units at this rate in flicks (1/705,600,000 s), editbrain's time."""
        return round(Fraction(units) * 705_600_000 / self.rate)

    def units(self, seconds: Fraction) -> Units:
        return Units(round(seconds * self.rate))

    def __str__(self) -> str:
        if self.rate.denominator == 1:
            return str(self.rate.numerator)
        return f"{float(self.rate):.3f}".rstrip("0")


def duration_text(seconds: Fraction | float) -> str:
    """Hours, minutes and seconds, for reports."""
    s = int(round(float(seconds)))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"
