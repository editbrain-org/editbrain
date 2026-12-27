"""Step 1, the survey (docs/avid-conversion.md, Three steps): read only, it reports what
the project holds, what carries over and what the media needs, for the user's choices.
"""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

import editbrain_avid as TX

from .index import MediaIndex
from .model import (
    Bin, Clip, Cut, Effect, Event, Gap, Group, Nested, Project, Sequence, Transition, Usage,
)
from .mxf import MediaFile
from .related import Selection
from .types import ClipId, FileId, Kind, duration_text

# What becomes of each kind of Avid effect (the spec's "What carries over"), by words in
# Avid's effect ID. The first match wins; what matches nothing is left out and marked.
CARRY = (
    # Put in by Avid itself for a clip of another rate (23.976 sound in a 24 sequence):
    # the clip plays frame for frame, its sound sped to keep in step.
    ("MIXED-RATE ADAPTER", TX.tr_later("carries over: the clip plays frame for frame, its sound in step (a speed of the rates' ratio)")),  # not text
    ("AUDIO_TIME_WARP", TX.tr_later("speed change: to map onto editbrain's speed changes")),
    ("PAN VOLUME", TX.tr_later("carries over: levels and pan")),  # not text
    ("CONTROLCLIP", TX.tr_later("carries over: level and pan keyframes")),
    ("CHANNEL_COMBINER", TX.tr_later("carries over: the channels kept together as one track")),
    ("AS_PLUG_IN", TX.tr_later("left out and marked: an AudioSuite plug-in")),
    ("EQMB", TX.tr_later("to map onto editbrain's EQ insert")),
    ("ANIMATTE", TX.tr_later("to map onto editbrain's mattes")),
    ("2DMATTE", TX.tr_later("to map onto editbrain's mattes")),
    ("FLIP", TX.tr_later("transform: carries over where editbrain has it")),
    ("BLEND_GRAPHIC", TX.tr_later("left out and marked: a graphic or title over picture")),
    ("DISSOLVE", TX.tr_later("carries over: a transition")),
    ("DIP", TX.tr_later("carries over: a dip to color")),
    ("FADE", TX.tr_later("carries over: a transition")),
    ("SUBMASTER", TX.tr_later("flattened: a collapsed track (nested), noted")),
    ("MOTION", TX.tr_later("speed change: to map onto editbrain's speed changes")),
    ("TIMEWARP", TX.tr_later("speed change: to map onto editbrain's speed changes")),
    ("FREEZE", TX.tr_later("speed change: a freeze frame")),
    ("STROBE", TX.tr_later("speed change: strobe motion")),
    ("REPEAT", TX.tr_later("speed change: repeated frames")),
    ("CAPTURE", TX.tr_later("not an effect: Avid's track of capture masks")),
    ("PANVOL", TX.tr_later("carries over: levels and pan")),
    ("PAN_VOL", TX.tr_later("carries over: levels and pan")),
    ("AUDIO_GAIN", TX.tr_later("carries over: levels")),
    ("COLOR", TX.tr_later("left out and marked: color correction")),
    ("CC_", TX.tr_later("left out and marked: color correction")),
    ("TITLE", TX.tr_later("left out and marked: an Avid title (its text kept in the marker)")),
    ("RESIZE", TX.tr_later("transform: carries over where editbrain has it")),
    ("PIP", TX.tr_later("transform: carries over where editbrain has it")),
    ("CROP", TX.tr_later("transform: carries over where editbrain has it")),
    ("3D", TX.tr_later("transform: carries over where editbrain has it")),
)
LEFT_OUT = TX.tr_later("left out and marked")


def carries(effect: str) -> str:
    """What becomes of an effect, in English (the conversion reads it; a report shows it through tr)."""
    u = effect.upper()
    for word, what in CARRY:
        if word in u:
            return what
    return LEFT_OUT


@dataclass
class Census:
    uses: Counter[str] = field(default_factory=Counter)
    sequences: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    groups: int = 0
    nested: int = 0
    cuts: int = 0
    gaps: int = 0


@dataclass
class Survey:
    project: Project
    sequences: dict[ClipId, tuple[Bin, Sequence]]
    census: Census
    # Media, when an index was given.
    index: MediaIndex | None = None
    found: dict[FileId, list[MediaFile]] = field(default_factory=dict)
    offline: dict[FileId, str] = field(default_factory=dict)  # file id: a clip that names it
    used_s: dict[FileId, Fraction] = field(default_factory=dict)  # seconds the cuts use
    handles_s: Fraction = Fraction(1)


def survey(project: Project, index: MediaIndex | None = None,
           handles_s: Fraction = Fraction(1)) -> Survey:
    sequences: dict[ClipId, tuple[Bin, Sequence]] = {}
    for b in project.bins:
        for s in b.sequences.values():
            if (s.shown or b.partial) and s.clip_id not in sequences:
                sequences[s.clip_id] = (b, s)
    census = Census()
    for _, s in sequences.values():
        for t in s.tracks:
            _count(t.events, s.name, census)
    sv = Survey(project, sequences, census, index=index, handles_s=handles_s)
    clips = _all_clips(project)
    _used(sv, clips)
    if index is not None:
        _media(sv, index, clips)
    return sv


def _count(events: tuple[Event, ...], seq: str, c: Census) -> None:
    for e in events:
        if isinstance(e, Cut):
            c.cuts += 1
        elif isinstance(e, Gap):
            c.gaps += 1
        elif isinstance(e, Transition):
            c.uses[e.effect] += 1
            c.sequences[e.effect].add(seq)
        elif isinstance(e, Effect):
            name = e.effect + (" (mixed-rate adapter)" if e.adapter else "")  # not text
            c.uses[name] += 1
            c.sequences[name].add(seq)
            _count(e.inputs, seq, c)
        elif isinstance(e, Group):
            c.groups += 1
            if 0 <= e.selected < len(e.angles):
                _count((e.angles[e.selected],), seq, c)
        elif isinstance(e, Nested):
            c.nested += 1
            _count(e.events, seq, c)


# Media


def _all_clips(project: Project) -> dict[ClipId, Clip]:
    out: dict[ClipId, Clip] = {}
    for b in project.bins:
        out.update(b.clips)
    return out


def _media(sv: Survey, index: MediaIndex, clips: dict[ClipId, Clip]) -> None:
    by_id = index.by_file_id()
    named: dict[FileId, str] = {}
    for c in clips.values():
        for t in c.tracks:
            for fid in (t.media, t.alpha):
                if fid is not None:
                    named.setdefault(fid, c.name)
    for fid, name in named.items():
        if fid in by_id:
            sv.found[fid] = by_id[fid]
        else:
            sv.offline[fid] = name


def _used(sv: Survey, clips: dict[ClipId, Clip]) -> None:
    """What the cuts use: each cut traced through subclips and groups to its media file,
    the spans merged per file, each with handles. A bin keeps the clips its sequences
    cut from, so this needs no media index."""
    spans: dict[FileId, list[tuple[Fraction, Fraction]]] = defaultdict(list)
    for _, s in sv.sequences.values():
        for t in s.tracks:
            for cut in _cuts(t.events):
                if cut.clip is None:
                    continue
                start = t.rate.seconds(cut.start)
                for fid, at in _trace(cut.clip, cut.track, start, clips):
                    spans[fid].append((at - sv.handles_s, at + t.rate.seconds(cut.length) + sv.handles_s))
    for fid, ss in spans.items():
        sv.used_s[fid] = _merged_length(ss)


def _cuts(events: tuple[Event, ...]) -> list[Cut]:
    out: list[Cut] = []
    for e in events:
        if isinstance(e, Cut):
            out.append(e)
        elif isinstance(e, Effect):
            out.extend(_cuts(e.inputs))
        elif isinstance(e, Group):
            out.extend(_cuts(e.angles))  # every angle's media is wanted, not only the one cut in
        elif isinstance(e, Nested):
            out.extend(_cuts(e.events))
    return out


def _trace(clip_id: ClipId, track: int, at: Fraction, clips: dict[ClipId, Clip],
           depth: int = 0) -> list[tuple[FileId, Fraction]]:
    c = clips.get(clip_id)
    if c is None or depth > 16:
        return []
    out: list[tuple[FileId, Fraction]] = []
    if c.usage is Usage.GROUP:
        # Every angle's media is wanted, each from where it starts in the group.
        for a in c.angles:
            out.extend(_trace(a.clip, a.source_track, at - a.rate.seconds(a.offset), clips, depth + 1))
        return out
    for t in c.tracks:
        if t.index != track:
            continue
        here = at + t.rate.seconds(t.start)
        if t.media is not None:
            out.append((t.media, here))
            if t.alpha is not None:
                out.append((t.alpha, here))
        elif t.source is not None and t.source_track is not None:
            out.extend(_trace(t.source, t.source_track, here, clips, depth + 1))
    return out


def _merged_length(spans: list[tuple[Fraction, Fraction]]) -> Fraction:
    total = Fraction(0)
    end: Fraction | None = None
    start = Fraction(0)
    for a, b in sorted((max(Fraction(0), a), b) for a, b in spans):
        if end is None or a > end:
            if end is not None:
                total += end - start
            start, end = a, b
        else:
            end = max(end, b)
    if end is not None:
        total += end - start
    return total


# The report


def report(sv: Survey, copy_mb_s: float | None = None, selection: Selection | None = None) -> str:
    p = sv.project
    out: list[str] = [TX.tr("# Survey of {folder}", folder=p.folder), ""]
    bad = [b for b in p.bins if b.error]
    out.append(TX.tr("{n} bins read, {bad} could not be read (listed at the end).", n=len(p.bins), bad=len(bad)) if bad else TX.tr("{n} bins read.", n=len(p.bins)))
    if selection is not None:
        out += ["", TX.tr("## Bins brought in"), "", TX.tr("Chosen, whole: {bins}.", bins=", ".join(selection.chosen)), "",
                TX.tr("Never brought in whole (only the clips needed): {folders}.", folders=", ".join(selection.not_whole))]
        if selection.related:
            out += ["", TX.tr("Related, whole (each shows clips the chosen bins use):"), "",
                    TX.tr("| Bin | Clips of the chosen bins' it shows |"), "| --- | ---: |"]
            for name, n in sorted(selection.related.items(), key=lambda kv: (-kv[1], kv[0])):
                out.append(f"| {name} | {n} |")
        if selection.partial:
            out += ["", TX.tr("Only the clips the bins above need to play (their bins not brought in whole):"), "",
                    TX.tr("| Bin | Clips |"), "| --- | ---: |"]
            for name, cs in sorted(selection.partial.items()):
                out.append(f"| {name} | {len(cs)} |")
        if selection.homeless:
            out += ["", TX.tr("{n} clips needed are shown in no bin (kept only inside other bins): "
                              "they come in with the clips that use them.", n=len(selection.homeless))]
    out += ["", TX.tr("## Bins"), "", TX.tr("| Bin | Master clips | Subclips | Groups | Sequences |"), "| --- | ---: | ---: | ---: | ---: |"]
    for b in p.bins:
        if b.error:
            continue
        # A bin brought in for some clips counts those, shown in it or not.
        shown = Counter(c.usage for c in b.clips.values() if c.shown or b.partial)
        seqs = sum(1 for s in b.sequences.values() if s.shown or b.partial)
        label = TX.tr("{bin} (only clips needed)", bin=b.path) if b.partial else b.path
        out.append(f"| {label} | {shown[Usage.MASTER]} | {shown[Usage.SUBCLIP]} | {shown[Usage.GROUP]} | {seqs} |")

    out += ["", TX.tr("## Sequences"), "", TX.tr("| Sequence | Bin | Length | Rate | Format | Tracks | Markers |"),
            "| --- | --- | ---: | ---: | --- | --- | ---: |"]
    for b, s in sv.sequences.values():
        v = sum(1 for t in s.tracks if t.kind is Kind.PICTURE)
        a = sum(1 for t in s.tracks if t.kind is Kind.SOUND)
        out.append(f"| {s.name} | {b.path} | {duration_text(s.rate.seconds(s.length))} | {s.rate} | {s.format or ''} | {v}V {a}A | {len(s.markers)} |")

    c = sv.census
    out += ["", TX.tr("## Effects census"), "",
            TX.tr("{cuts} cuts, {gaps} gaps, {groups} cuts from group clips (flattened to the angle cut in), {nested} runs of events inside groups and effects.",
                  cuts=c.cuts, gaps=c.gaps, groups=c.groups, nested=c.nested), "",
            TX.tr("| Effect | Uses | In sequences | What becomes of it |"), "| --- | ---: | ---: | --- |"]
    for eff, n in c.uses.most_common():
        what = carries(eff)
        out.append(f"| {eff} | {n} | {len(c.sequences[eff])} | {TX.tr(what)} |")

    if sv.used_s:
        refs = {fid: r for b in p.bins for fid, r in b.media.items()}
        pic = sum((v for f, v in sv.used_s.items() if f in refs and refs[f].kind is Kind.PICTURE), Fraction(0))
        out += ["", TX.tr("The cuts use {files} media files: {long} of picture, with {handles} s handles and every angle of a group.",
                          files=len(sv.used_s), long=duration_text(pic), handles=f"{float(sv.handles_s):g}")]

    if sv.index is not None:
        out += ["", TX.tr("## Media"), ""]
        files = [f for fs in sv.found.values() for f in fs]
        chosen = [fs[0] for fs in sv.found.values()]
        dupes = sum(1 for fs in sv.found.values() if len(fs) > 1)
        size = sum(f.size for f in chosen)
        secs = sum((f.rate.seconds(f.length) for f in chosen if f.kind is Kind.PICTURE and f.rate), Fraction(0))
        codecs = Counter((f.codec, f.width, f.height) for f in chosen if f.kind is Kind.PICTURE)
        out.append(TX.tr("{found} media files the bins name were found ({files} files, {dupes} found more than once), {offline} not found.",
                         found=len(sv.found), files=len(files), dupes=dupes, offline=len(sv.offline)))
        out.append(TX.tr("All of it: {gb} GB, {long} of picture.", gb=f"{size / 1e9:.1f}", long=duration_text(secs)))
        if sv.used_s:
            used_files = [sv.found[f][0] for f in sv.used_s if f in sv.found]
            used_bytes = sum(f.size * min(Fraction(1), sv.used_s[f.file_id] / f.rate.seconds(f.length))
                             for f in used_files if f.file_id and f.rate and f.length)
            used_pic = sum((sv.used_s[f.file_id] for f in used_files if f.kind is Kind.PICTURE and f.file_id), Fraction(0))
            out.append(TX.tr("What the cuts use, with {handles} s handles: about {gb} GB, {long} of picture, from {files} files.",
                             handles=f"{float(sv.handles_s):g}", gb=f"{float(used_bytes) / 1e9:.1f}", long=duration_text(used_pic), files=len(used_files)))
        if copy_mb_s:
            out.append(TX.tr("Copying all of it at this machine's {speed} MB/s: about {long}.", speed=f"{copy_mb_s:.0f}", long=duration_text(size / 1e6 / copy_mb_s)))
        out += ["", TX.tr("| Picture format | Files |"), "| --- | ---: |"]
        for (codec, w, h), n in codecs.most_common():
            out.append(f"| {codec} {w}x{h} | {n} |")
        if sv.offline:
            out += ["", TX.tr("### Not found ({n})", n=len(sv.offline)), ""]
            for fid, name in sorted(sv.offline.items(), key=lambda kv: kv[1])[:200]:
                out.append(f"- {name} ({fid})")
            if len(sv.offline) > 200:
                out.append(TX.tr("- and {n} more", n=len(sv.offline) - 200))

    if bad:
        out += ["", TX.tr("## Bins that could not be read"), ""]
        out += [f"- {b.path}: {b.error}" for b in bad]
    return "\n".join(out) + "\n"


def machine_copy_speed() -> float | None:
    """The copy speed measured on this machine, from the engine's settings."""
    from .folders import config_home
    conf = os.path.join(config_home(), "editbrain", "engine.conf")
    try:
        with open(conf, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "copy_mb_s":
                    return float(parts[1])
    except (OSError, ValueError):
        pass
    return None
