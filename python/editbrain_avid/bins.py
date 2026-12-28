"""Reading Avid bins (.avb) with pyavb into the converter's model (model.py).

The one module that touches pyavb: its objects are untyped, so they stay in here and
everything that leaves is a typed record. Every bin is opened here, read-only, and handed
to pyavb as an open file, so pyavb never opens a path itself (docs/avid-conversion.md,
Read only).
"""

from __future__ import annotations

from fractions import Fraction

from typing import Any

import avb  # type: ignore[import-untyped]

from .model import (
    Angle,
    Keys,
    Bin, Clip, ClipTrack, Cut, Effect, Event, Gap, Group, Marker, MediaRef, Nested,
    Sequence, SequenceTrack, Transition, Usage,
)
from .types import ClipId, EditRate, FileId, Kind, Units

# Only a media file's descriptor is media a clip plays; the others (tape, film, a sound
# recorder's, an import's) describe where it came from, and data (captions, ancillary
# data) isn't picture or sound.
FILE_DESCRIPTOR: Any = avb.essence.MediaFileDescriptor
DATA_DESCRIPTOR: Any = avb.essence.DataDescriptor

# Deeper than any real sequence: a guard against a bin that refers to itself.
MAX_DEPTH = 64


def read_bin(path: str, name: str) -> Bin:
    """Read one bin. `path` is opened read-only; `name` is how reports show it."""
    b = Bin(path=name)
    try:
        with open(path, "rb") as fh, avb.open(fh) as f:
            _read_content(f.content, b)
    except Exception as e:  # a damaged or unknown bin is reported, never fatal
        b.error = f"{type(e).__name__}: {e}"
    return b


def _read_content(content: Any, b: Bin) -> None:
    for item in content.items:
        mob = item.mob
        if mob is None:
            continue
        shown = bool(item.user_placed)
        mob_type = mob.mob_type
        if mob_type == "SourceMob":
            ref = _media(mob)
            if ref is not None:
                b.media[ref.file_id] = ref
        elif mob_type == "MasterMob":
            b.clips[ClipId(str(mob.mob_id))] = _clip(mob, Usage.MASTER, shown)
        elif mob_type == "CompositionMob":
            usage = _usage(mob)
            if usage is Usage.SEQUENCE:
                b.sequences[ClipId(str(mob.mob_id))] = _sequence(mob, shown)
            else:
                b.clips[ClipId(str(mob.mob_id))] = _clip(mob, usage, shown)


def _usage(mob: Any) -> Usage:
    return {
        None: Usage.SEQUENCE, "subclip": Usage.SUBCLIP, "group": Usage.GROUP,
        "groupoofter": Usage.GROUP_ANGLES, "effect": Usage.EFFECT, "motion": Usage.MOTION,
        "precompute": Usage.PRECOMPUTE,
    }.get(mob.usage, Usage.OTHER)


def _rate(c: Any) -> EditRate:
    r = getattr(c, "edit_rate", None)
    return EditRate.of(r if r else 1)


def _units(c: Any) -> Units:
    n = getattr(c, "length", None)
    if n is None and type(c).__name__ == "Sequence":
        # A sequence's length is its pieces', less its transitions' (each overlaps the
        # pieces either side).
        total = 0
        for x in getattr(c, "components", None) or []:
            k = int(getattr(x, "length", 0) or 0)
            total += -k if type(x).__name__ == "TransitionEffect" else k
        return Units(total)
    return Units(int(n or 0))


def _media(mob: Any) -> MediaRef | None:
    d = getattr(mob, "descriptor", None)
    if d is None:
        return None
    dname = type(d).__name__
    if not isinstance(d, FILE_DESCRIPTOR) or isinstance(d, DATA_DESCRIPTOR):
        return None
    kind = Kind.OTHER
    tracks = list(mob.tracks)
    if tracks:
        kind = Kind.of(tracks[0].media_kind)
    if kind is Kind.OTHER:
        kind = Kind.SOUND if hasattr(d, "channels") else Kind.PICTURE if hasattr(d, "stored_width") else Kind.OTHER
    loc = getattr(d, "locator", None)
    hint = None
    for l in (loc or []) if isinstance(loc, list) else [loc]:
        hint = getattr(l, "last_known_volume_utf8", None) or getattr(l, "last_known_volume", None) or hint
    sr = getattr(d, "sample_rate", None)
    return MediaRef(
        file_id=FileId(str(mob.mob_id)), name=str(mob.name or ""), kind=kind,
        rate=EditRate.of(d.edit_rate or 1), length=Units(int(d.length or 0)), descriptor=dname,
        width=getattr(d, "stored_width", None), height=getattr(d, "stored_height", None),
        channels=getattr(d, "channels", None), sample_rate=EditRate.of(sr) if sr else None,
        volume_hint=hint,
    )


def _first_source_clip(c: Any, depth: int = 0) -> Any:
    """The source clip a clip track plays: the track's own, or the first one inside an
    essence group or sequence."""
    if c is None or depth > MAX_DEPTH:
        return None
    if type(c).__name__ == "SourceClip":
        return c
    for sub in list(getattr(c, "components", None) or []) if isinstance(getattr(c, "components", None), list) else []:
        found = _first_source_clip(sub, depth + 1)
        if found is not None:
            return found
    for t in getattr(c, "tracks", None) or []:  # an essence group's choices are bare
        found = _first_source_clip(getattr(t, "component", t), depth + 1)
        if found is not None:
            return found
    return None


def _alpha_only(d: Any) -> bool:
    """An RGBA file of the A channel alone: a matte."""
    if type(d).__name__ != "RGBADescriptor":
        return False
    codes = [int(x.get("Code", 0)) for x in getattr(d, "pixel_layout", None) or [] if int(x.get("Code", 0))]
    return bool(codes) and all(code == 65 for code in codes)


def _clip(mob: Any, usage: Usage, shown: bool) -> Clip:
    tracks = []
    for t in mob.tracks:
        kind = Kind.of(t.media_kind)
        if kind is Kind.OTHER:
            continue
        c = t.component
        sc = _first_source_clip(c)
        media = source = alpha = None
        if type(c).__name__ == "EssenceGroup":
            # The choices of one picture: the picture's file, and a graphic's matte.
            for choice in getattr(c, "tracks", None) or []:
                x = getattr(choice, "component", choice)
                ref = x.mob if type(x).__name__ == "SourceClip" else None
                if ref is not None and ref.mob_type == "SourceMob" and _alpha_only(getattr(ref, "descriptor", None)):
                    alpha = FileId(str(ref.mob_id))
                elif ref is not None and (sc is None or sc.mob is None or _alpha_only(getattr(sc.mob, "descriptor", None))):
                    sc = x
        source_track = None
        start = Units(0)
        if sc is not None:
            ref = sc.mob
            if ref is not None and ref.mob_type == "SourceMob":
                media = FileId(str(ref.mob_id))
            elif ref is not None:
                source = ClipId(str(ref.mob_id))
            source_track = int(sc.track_id)
            start = Units(int(sc.start_time or 0))
        tracks.append(ClipTrack(
            kind=kind, index=int(t.index), rate=_rate(c), length=_units(c),
            media=media, source=source, source_track=source_track, start=start, alpha=alpha,
        ))
    if usage is Usage.GROUP_ANGLES:
        # A sequence's group cut plays one of these tracks (its angle) straight.
        tracks = [ClipTrack(t.kind, t.index, t.rate, t.length) for t in tracks]
        return Clip(ClipId(str(mob.mob_id)), str(mob.name or ""), usage, tuple(tracks), shown, _angle_tracks(mob))
    if usage is Usage.GROUP:
        angles, selected = _group(mob)
        # A group's tracks play its angles: what it needs is every angle, not the
        # composition it chooses them from.
        tracks = [ClipTrack(t.kind, t.index, t.rate, t.length) for t in tracks]
        return Clip(ClipId(str(mob.mob_id)), str(mob.name or ""), usage, tuple(tracks), shown, angles, selected)
    return Clip(ClipId(str(mob.mob_id)), str(mob.name or ""), usage, tuple(tracks), shown)


def _group(mob: Any) -> tuple[tuple[Angle, ...], tuple[tuple[str, int], ...]]:
    """A group clip's angles: each track of its group angles composition (its leading
    filler where the angle starts), and which one each of the group's tracks selects."""
    inner = None
    selected: list[tuple[str, int]] = []
    for t in mob.tracks:
        kind = Kind.of(t.media_kind)
        c = t.component
        if kind is Kind.OTHER or type(c).__name__ != "Selector":
            continue
        choices = [getattr(x, "component", x) for x in getattr(c, "tracks", None) or []]
        refs = [x for x in choices if type(x).__name__ == "SourceClip" and x.mob is not None]
        if refs and inner is None:
            inner = refs[0].mob
        n = int(getattr(c, "selected", 0) or 0)
        if 0 <= n < len(choices) and type(choices[n]).__name__ == "SourceClip":
            selected.append((f"{'V' if kind is Kind.PICTURE else 'A'}{int(t.index)}", int(choices[n].track_id)))
    return _angle_tracks(inner), tuple(selected)


def _angle_tracks(inner: Any) -> tuple[Angle, ...]:
    """The tracks of a group's angles composition: each one angle's clip after its leading
    filler (where that angle starts in the group)."""
    angles: list[Angle] = []
    for t in (inner.tracks if inner is not None else []):
        kind = Kind.of(t.media_kind)
        if kind is Kind.OTHER:
            continue
        offset = 0
        parts = list(getattr(t.component, "components", None) or [t.component])
        for x in parts:
            if type(x).__name__ == "SourceClip":
                if x.mob is not None:
                    angles.append(Angle(kind, int(t.index), ClipId(str(x.mob_id)), int(x.track_id or 1),
                                        Units(offset), _rate(t.component)))
                break
            offset += int(getattr(x, "length", 0) or 0)
    return tuple(angles)


def _sequence(mob: Any, shown: bool) -> Sequence:
    tracks: list[SequenceTrack] = []
    markers: list[Marker] = []
    for t in mob.tracks:
        kind = Kind.of(t.media_kind)
        if kind is Kind.OTHER:
            continue
        c = t.component
        label = f"{'V' if kind is Kind.PICTURE else 'A'}{t.index}"
        markers.extend(_markers(c, label))
        tracks.append(SequenceTrack(kind, int(t.index), _rate(c), _events(c, 0)))
    pictures = [t for t in mob.tracks if t.media_kind == "picture"]
    first = pictures[0].component if pictures else (mob.tracks[0].component if mob.tracks else None)
    attrs = getattr(mob, "attributes", None) or {}
    fmt = attrs.get("SEQUERNCE_FORMAT_STRING") if hasattr(attrs, "get") else None
    return Sequence(
        clip_id=ClipId(str(mob.mob_id)), name=str(mob.name or ""),
        rate=_rate(first), length=_units(first),
        format=str(fmt) if fmt else None, tracks=tuple(tracks), markers=tuple(markers),
        shown=shown,
    )


def _events(c: Any, depth: int) -> tuple[Event, ...]:
    """A track's component as events: a Sequence is its components in order."""
    if c is None:
        return ()
    if type(c).__name__ == "Sequence":
        return tuple(_event(x, depth + 1) for x in c.components)
    return (_event(c, depth + 1),)


def _event(c: Any, depth: int) -> Event:
    n = type(c).__name__
    length = _units(c)
    rate = _rate(c)
    if depth > MAX_DEPTH:
        return Effect(length, "(too deep)", (), rate=rate)  # not text
    if n == "SourceClip":
        return Cut(length, _clip_ref(c), int(c.track_id or 0), Units(int(c.start_time or 0)), rate)
    if n == "Filler":
        return Gap(length, rate)
    if n == "Sequence":
        return Nested(length, _events(c, depth), rate)
    if n == "TransitionEffect":
        return Transition(length, str(c.effect_id or n), rate, Units(int(getattr(c, "cutpoint", 0) or 0)))
    if n == "ControlClip":
        pts = []
        for cp in getattr(c, "control_points", None) or []:
            off: Any = getattr(cp, "offset", None)
            val: Any = getattr(cp, "value", None)
            try:
                pts.append((Fraction(int(off[0]), int(off[1]) or 1), int(val[0]) // max(1, int(val[1]))))
            except (TypeError, IndexError, ValueError):
                continue
        return Keys(length, tuple(pts), rate)
    if n == "Selector":
        angles = tuple(_event(getattr(t, "component", t), depth + 1) for t in c.tracks
                       if getattr(t, "component", t) is not None)
        return Group(length, int(c.selected or 0), angles, rate)
    inputs = tuple(
        _event(t.component, depth + 1)
        for t in (getattr(c, "tracks", None) or []) if getattr(t, "component", None) is not None
    )
    speed = None
    ratio = getattr(c, "speed_ratio", None) if n == "MotionEffect" else None
    if ratio and len(ratio) == 2 and int(ratio[1]):
        speed = Fraction(int(ratio[0]), int(ratio[1]))
    attrs = getattr(c, "attributes", None)
    adapter = bool(attrs is not None and hasattr(attrs, "get") and attrs.get("_MIXMATCH_MOTIONADAPTER"))
    level = pan = None
    if n == "PanVolumeEffect":
        if getattr(c, "level_set", False) and getattr(c, "level", None) is not None:
            level = int(c.level)
        if getattr(c, "pan_set", False) and getattr(c, "pan", None) is not None:
            pan = int(c.pan)
    return Effect(length, str(getattr(c, "effect_id", None) or n), inputs, speed, adapter, rate, level, pan)


def _clip_ref(c: Any) -> ClipId | None:
    """The clip a source clip names, or None for Avid's empty reference (all zeros)."""
    mob_id = getattr(c, "mob_id", None)
    material = getattr(mob_id, "material", None)
    if mob_id is None or material is None or getattr(material, "int", 1) == 0:
        return None
    return ClipId(str(mob_id))


def _markers(c: Any, track: str) -> list[Marker]:
    """A track's locators, each at its place in the track: one on a piece of it is at its
    offset into that piece, so the piece's start (after those before it, less their
    transitions) is added."""
    out: list[Marker] = []
    comps = [(c, 0)]
    if type(c).__name__ == "Sequence":
        at = 0
        for x in c.components:
            k = int(getattr(x, "length", 0) or 0)
            if type(x).__name__ == "TransitionEffect":
                at -= k
                comps.append((x, at))
            else:
                comps.append((x, at))
                at += k
    for x, start in comps:
        attrs = getattr(x, "attributes", None)
        if not attrs or not hasattr(attrs, "get"):
            continue
        for m in attrs.get("_ATN_CRM_LIST") or []:
            ma = getattr(m, "attributes", None) or {}
            comment = ma.get("_ATN_CRM_COM", "") if hasattr(ma, "get") else ""
            colour = ma.get("_ATN_CRM_COLOR") if hasattr(ma, "get") else None
            out.append(Marker(Units(start + int(getattr(m, "comp_offset", 0) or 0)), track,
                              str(comment or ""), str(colour) if colour else None))
    return out
