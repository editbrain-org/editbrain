"""Step 2, the plan (docs/avid-conversion.md, Resolver and plan): every action the
conversion will take, written to a file in the work folder for the user to review before
anything is copied. Nothing is written to the media store or a project here.

A plan is made from a project as read (the whole project, or a bin brought in) and the
media index. Its actions, in the order the executor takes them:
- media: each media file to copy, from which copy when found more than once (the search
  roots in priority order, then the newest), with its size;
- bins: each bin to make, in its folders, whole or for some clips;
- clips: each master clip with its media in order (picture first, then sound by track),
  each subclip with its master clip and start, each group with its angles;
- sequences: each sequence, built track for track.
Missing media is listed, and the clips that need it.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import editbrain_avid as TX

from .index import MediaIndex
from .model import Clip, Cut, Effect, Event, Gap, Group, Keys, Nested, Project, Transition, Usage
from .mxf import MediaFile
from .related import Selection, sequence_refs
from .types import ClipId, FileId, Kind, duration_text

VERSION = 2  # 2: bins list their items, groups their angles, sequences their events


@dataclass
class Plan:
    project: str
    made: str
    selection: dict[str, Any] | None
    roots: list[str]
    searched: dict[str, str] = field(default_factory=dict)  # root: when last searched for new files
    media: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)
    bins: list[dict[str, Any]] = field(default_factory=list)
    clips: list[dict[str, Any]] = field(default_factory=list)
    sequences: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"version": VERSION, **self.__dict__}

    def bytes(self) -> int:
        return sum(int(m["size"]) for m in self.media)


def _root_rank(path: str, roots: list[str]) -> int:
    for i, r in enumerate(roots):
        if os.path.abspath(path).startswith(os.path.join(os.path.abspath(r), "")):
            return i
    return len(roots)


def choose_copy(copies: list[MediaFile], roots: list[str]) -> MediaFile:
    """The copy a file is taken from: the first search root's, then the newest, then by
    path (so the same index always gives the same plan)."""
    return sorted(copies, key=lambda m: (_root_rank(m.path, roots), -m.mtime_ns, m.path))[0]


def make_plan(project: Project, index: MediaIndex, roots: list[str],
              selection: Selection | None = None) -> Plan:
    plan = Plan(project.folder, time.strftime("%Y-%m-%d %H:%M"), None, list(roots))
    if selection is not None:
        plan.selection = {"chosen": selection.chosen, "related": sorted(selection.related),
                          "partial": {b: sorted(cs) for b, cs in sorted(selection.partial.items())},
                          "not_whole": list(selection.not_whole)}
    plan.searched = {r: index.searched.get(os.path.abspath(r), "never") for r in roots}
    by_id = index.by_file_id()

    # Every clip and sequence that comes in, once, in the first bin that brings it.
    clips: dict[ClipId, tuple[str, Clip]] = {}
    shown_in: dict[ClipId, str] = {}
    for b in project.bins:
        if b.error:
            continue
        here: list[str] = []
        # Each bin holds all it shows (a clip may be in several); the clip is made once,
        # its home the first bin that shows it.
        for c in b.clips.values():
            if (c.shown or b.partial) and c.usage is not Usage.GROUP_ANGLES:
                shown_in.setdefault(c.clip_id, b.path)
                here.append(c.clip_id)
        for s in b.sequences.values():
            if s.shown or b.partial:
                shown_in.setdefault(s.clip_id, b.path)
                here.append(s.clip_id)
        plan.bins.append({"path": b.path, "whole": not b.partial, "items": here})
    # The clips the shown ones need, wherever a bin keeps them (not shown anywhere: inside).
    for b in project.bins:
        for c in b.clips.values():
            clips.setdefault(c.clip_id, (shown_in.get(c.clip_id, ""), c))
    needed: set[ClipId] = set()
    todo = [cid for cid in shown_in if cid in clips]
    # And what the sequences brought in cut from, kept in their bins if shown nowhere.
    for b in project.bins:
        for sq in b.sequences.values():
            if sq.clip_id in shown_in:
                todo.extend(c for c in sequence_refs(sq) if c in clips)
    while todo:
        cid = todo.pop()
        if cid in needed or cid not in clips:
            continue
        needed.add(cid)
        todo.extend(t.source for t in clips[cid][1].tracks if t.source is not None)
        todo.extend(a.clip for a in clips[cid][1].angles)

    files: dict[FileId, str] = {}  # media file: a clip that plays it
    for cid in sorted(needed, key=lambda c: (clips[c][0], clips[c][1].name)):
        bin_path, c = clips[cid]

        entry: dict[str, Any] = {"clip_id": cid, "name": c.name, "usage": c.usage.value, "bin": bin_path or None}
        if c.usage is Usage.MASTER:
            pics = sorted((t for t in c.tracks if t.kind is Kind.PICTURE and t.media), key=lambda t: t.index)
            snds = sorted((t for t in c.tracks if t.kind is Kind.SOUND and t.media), key=lambda t: t.index)
            entry["media"] = [t.media for t in pics + snds]
            entry["tracks"] = [f"{'V' if t.kind is Kind.PICTURE else 'A'}{t.index}" for t in pics + snds]
            # A graphic's matte, by track (its alpha element, beside the picture).
            entry["alpha"] = {f"V{t.index}": t.alpha for t in pics if t.alpha is not None}
            for t in pics + snds:
                if t.media is not None:
                    files.setdefault(t.media, c.name)
                if t.alpha is not None:
                    files.setdefault(t.alpha, c.name)
        elif c.usage in (Usage.GROUP, Usage.GROUP_ANGLES):
            # Each angle's track: its clip, and where it starts in the group (flicks).
            entry["angles"] = [{"kind": a.kind.value, "track": a.track, "clip": a.clip, "source_track": a.source_track,
                                "offset": a.rate.flicks(a.offset)} for a in c.angles]
            entry["selected"] = dict(c.selected)
            entry["rate"] = str(c.tracks[0].rate) if c.tracks else None
        else:
            src = next((t for t in c.tracks if t.source is not None), None)
            entry["source"] = src.source if src is not None else None
            entry["start"] = int(src.start) if src is not None else 0
            entry["rate"] = str(src.rate) if src is not None else None
            entry["length"] = int(src.length) if src is not None else 0
        plan.clips.append(entry)

    # Damaged files can't say which clip they are: matched by name (Avid names a clip's
    # file "<clip>_<camera clip>...mxf"), so a missing file can say one may be it. Most
# keep their IDs in the footer's copy of the header, and are named for sure.
    damaged: dict[str, list[str]] = {}
    for m in index.files.values():
        if m.error and m.error.startswith("damaged"):
            damaged.setdefault(os.path.basename(m.path).split("_")[0], []).append(m.path)

    def damaged_for(clip_name: str) -> list[str]:
        stem = clip_name.rstrip("*").strip()
        first = stem.split("_")[0]
        return sorted(p for p in damaged.get(first, []) if os.path.basename(p).startswith(stem + "_"))

    for fid, clip_name in sorted(files.items(), key=lambda kv: kv[1]):
        copies = [m for m in by_id.get(fid, []) if m.error is None]
        if not copies:
            known = sorted(m.path for m in by_id.get(fid, []) if m.error and m.error.startswith("damaged"))
            plan.missing.append({"file_id": fid, "clip": clip_name, "damaged": known or damaged_for(clip_name),
                                 "damaged_sure": bool(known)})
            continue
        m = choose_copy(copies, roots)
        plan.media.append({"file_id": fid, "clip": clip_name, "source": m.path, "size": m.size,
                           "kind": m.kind.value, "codec": m.codec, "length": int(m.length),
                           "others": sorted(x.path for x in copies if x.path != m.path)})

    seen: set[ClipId] = set()
    for b in project.bins:
        for s in b.sequences.values():
            if (s.shown or b.partial) and s.clip_id not in seen and shown_in.get(s.clip_id) == b.path:
                seen.add(s.clip_id)
                plan.sequences.append({
                    "clip_id": s.clip_id, "name": s.name, "bin": b.path, "rate": str(s.rate),
                    "length": int(s.length), "format": s.format,
                    "tracks": [{"name": f"{'V' if t.kind is Kind.PICTURE else 'A'}{t.index}", "kind": t.kind.value,
                                "number": t.index, "rate": str(t.rate), "events": [_event_json(e) for e in t.events]}
                               for t in s.tracks],
                    "markers": [{"at": int(m.position), "track": m.track, "comment": m.comment, "colour": m.colour}
                                for m in s.markers]})
    return plan


def _event_json(e: Event) -> dict[str, Any]:
    """An event as the plan keeps it: its kind, its length at its own rate, and the rest."""
    d: dict[str, Any] = {"len": int(e.length), "rate": str(e.rate) if e.rate is not None else None}
    if isinstance(e, Cut):
        d.update(e="cut", clip=e.clip, track=e.track, start=int(e.start))
    elif isinstance(e, Gap):
        d.update(e="gap")
    elif isinstance(e, Transition):
        d.update(e="transition", effect=e.effect, cutpoint=int(e.cutpoint))
    elif isinstance(e, Effect):
        d.update(e="effect", effect=e.effect, adapter=e.adapter, level=e.level, pan=e.pan,
                 speed=[e.speed.numerator, e.speed.denominator] if e.speed is not None else None,
                 inputs=[_event_json(x) for x in e.inputs])
    elif isinstance(e, Group):
        d.update(e="group", selected=e.selected, angles=[_event_json(x) for x in e.angles])
    elif isinstance(e, Nested):
        d.update(e="nested", events=[_event_json(x) for x in e.events])
    elif isinstance(e, Keys):
        d.update(e="keys", points=[[p.numerator, p.denominator, v] for p, v in e.points])
    return d


def write_plan(plan: Plan, path: str) -> None:
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(plan.to_json(), f, indent=1)
    os.replace(tmp, path)


def summary(plan: Plan, copy_mb_s: float | None = None) -> str:
    """The plan in words, for the user to review."""
    usage = {u.value: 0 for u in Usage}
    for c in plan.clips:
        usage[c["usage"]] += 1
    twice = sum(1 for m in plan.media if m["others"])
    pic = sum(1 for m in plan.media if m["kind"] == Kind.PICTURE.value)
    out = [TX.tr("# Plan for {project}", project=plan.project), "", TX.tr("Made {made}. Nothing has been brought in or made yet.", made=plan.made), ""]
    if plan.selection:
        out.append(TX.tr("Brought in: {chosen}, {related} related bins whole, {partial} bins for some clips.",
                         chosen=', '.join(plan.selection['chosen']), related=len(plan.selection['related']), partial=len(plan.selection['partial'])))
        out.append("")
    gb = plan.bytes() / 1e9
    others = sum(v for k, v in usage.items() if k not in ('master clip', 'subclip', 'group clip'))
    out += [
        TX.tr("## What will be done"), "",
        (TX.tr("1. Bring in {files} media files ({picture} picture, {sound} sound), {gb} GB: used where they are, nothing copied"
               " (copied into the library instead, if that is asked for: about {long} at this machine's {speed} MB/s).",
               files=len(plan.media), picture=pic, sound=len(plan.media) - pic, gb=f"{gb:.1f}", long=duration_text(plan.bytes() / 1e6 / copy_mb_s), speed=f"{copy_mb_s:.0f}")
         if copy_mb_s else
         TX.tr("1. Bring in {files} media files ({picture} picture, {sound} sound), {gb} GB: used where they are, nothing copied"
               " (or copied into the library, if that is asked for).", files=len(plan.media), picture=pic, sound=len(plan.media) - pic, gb=f"{gb:.1f}")),
        TX.tr("2. Make {bins} bins ({whole} whole, {partial} for some clips).", bins=len(plan.bins), whole=sum(1 for b in plan.bins if b['whole']), partial=sum(1 for b in plan.bins if not b['whole'])),
        (TX.tr("3. Make {masters} master clips, {subclips} subclips and {groups} group clips (and {others} others).",
               masters=usage['master clip'], subclips=usage['subclip'], groups=usage['group clip'], others=others)
         if others else
         TX.tr("3. Make {masters} master clips, {subclips} subclips and {groups} group clips.", masters=usage['master clip'], subclips=usage['subclip'], groups=usage['group clip'])),
        TX.tr("4. Build {n} sequences.", n=len(plan.sequences)), "",
        TX.tr("{n} files were found more than once: each comes from the first search root that has it, then the newest.", n=twice),
    ]
    if plan.searched:
        dates = sorted(set(plan.searched.values()), key=lambda d: (d != "never", d))
        tail = TX.tr("the files needed were checked now. Make the plan with --search to look for files added since.")
        if dates[0] == "never":
            last = (TX.tr("The media folders were last searched for new files never") if len(dates) == 1
                    else TX.tr("The media folders were last searched for new files never (the oldest of them)"))
        else:
            last = (TX.tr("The media folders were last searched for new files on {date}", date=dates[0]) if len(dates) == 1
                    else TX.tr("The media folders were last searched for new files on {date} (the oldest of them)", date=dates[0]))
        out += ["", last + "; " + tail]
    if plan.missing:
        out += ["", TX.tr("## Missing media ({n})", n=len(plan.missing)), "", TX.tr("These files were not found; their clips come in offline."), ""]
        broken = [m for m in plan.missing if m.get("damaged")]
        if broken:
            out += [TX.tr("{n} of them are files found damaged (their header overwritten with zeros): "
                          "they could be made again from the camera originals.", n=len(broken)), ""]
            out += [TX.tr("- {clip}: damaged file {files}", clip=m['clip'], files=', '.join(m['damaged'])) if m.get("damaged_sure")
                    else TX.tr("- {clip}: damaged file {files} (matched by name)", clip=m['clip'], files=', '.join(m['damaged'])) for m in broken]
            out.append("")
        out += [f"- {m['clip']} ({m['file_id']})" for m in plan.missing[:300] if not m.get("damaged")]
        if len(plan.missing) > 300:
            out.append(TX.tr("- and {n} more (all in the plan file)", n=len(plan.missing) - 300))
    out += ["", TX.tr("## Bins"), "", TX.tr("| Bin | Whole | Items |"), "| --- | --- | ---: |"]
    out += [f"| {b['path']} | {TX.tr('yes') if b['whole'] else TX.tr('some clips')} | {len(b['items'])} |" for b in plan.bins]
    return "\n".join(out) + "\n"
