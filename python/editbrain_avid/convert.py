"""Step 3, the conversion (docs/avid-conversion.md, Executor): a plan made into an editbrain
project through the engine. The Avid project and media are only read: media the engine
plays as it is (DNx picture, PCM sound) is used where it is, or with `copy` copied into
the library unchanged; the rest is made anew in the library. Nothing is written beside it.

Built so far, in this order:
- media: each file of the plan ingested into the project's library (DNx and PCM used
  where they are, the rest to the smallest DNxHR that holds it), a batch at a time;
- clips: each master clip of its picture and sound files (V1 first, then A1, A2...),
  a track whose file is missing or failed kept aside in `avid.offline` for relinking;
  each subclip a range of its clip; each group a multicam of its angles, lined up where
  each starts;
- bins, in folders as Avid has them, holding their clips in Avid's order.
- sequences: track for track, each cut an item of its clip's track; a clip of a
  compatible rate played frame for frame (23.976 in 24, at 1001/1000, its sound
  varispeed) as Avid plays it, and Avid's motion effects as speeds; transitions at their
  cuts; locators as markers; a clip missing or offline, and each effect not carried,
  left as a marker where it was (red, magenta), the item kept.
- a graphic's picture and matte joined (in the work folder) into one file with alpha,
  its clip read premultiplied;
- sound levels, pan and rubber band.

Every object made keeps its Avid id (`avid.clip_id`, `avid.bin`, `avid.folder`), and a
run first reads what the project holds, so a run again (stopped part way, more bins, a
drive found) makes only what is missing. Ingest skips a file its library already has.
The objects are made with ids of the converter's own writer tag, so they never meet the
engine's.
"""

from __future__ import annotations

import json
import math
import subprocess
import os
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

import editbrain_avid as TX

from .types import EditRate

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "editbrain_api"))
from editbrain.client import Engine  # type: ignore[import-not-found,import-untyped,unused-ignore]  # noqa: E402  (not found on Linux, found untyped on Windows)

WRITER = 0xA51D  # the converter's tag over its ids (docs/engine.md: ids are a writer's tag over its counter)
WRITER_SHIFT = 33
CLIP, BIN, FOLDER, MULTICAM = "editbrain.clip", "editbrain.bin", "editbrain.folder", "editbrain.multicam"
CHANGES_A_CALL = 400
BUILDING = "avid.building"  # on a sequence until all of it is made: a run stopped part way builds it again
FINAL = ("done", "failed", "rejected", "cancelled")


@dataclass
class Result:
    ingested: int = 0
    already: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)  # source, why
    mattes_waiting: int = 0
    made: dict[str, int] = field(default_factory=dict)  # kind: how many made this run
    kept: dict[str, int] = field(default_factory=dict)  # kind: how many there already
    left_out: list[tuple[str, str]] = field(default_factory=list)  # clip, why
    offline_tracks: int = 0
    mattes_joined: int = 0
    graphics_on: int = 0  # items of graphics given their mattes late, turned on
    items: int = 0
    transitions: int = 0
    transitions_failed: int = 0
    speeds: int = 0
    levels: int = 0
    markers: int = 0
    effects_left: dict[str, int] = field(default_factory=dict)
    effects_waiting: dict[str, int] = field(default_factory=dict)

    def count(self, d: dict[str, int], k: str) -> None:
        d[k] = d.get(k, 0) + 1


class Ids:
    """The converter's ids: its writer tag over a counter carried on past any it made."""

    def __init__(self, existing: Iterable[int]):
        mine = [i & ((1 << WRITER_SHIFT) - 1) for i in existing if i >> WRITER_SHIFT == WRITER]
        self.next = max(mine, default=1) + 1

    def take(self) -> int:
        n = (WRITER << WRITER_SHIFT) | self.next
        self.next += 1
        return n


def _rate(text: str | None) -> EditRate:
    return EditRate.of(Fraction(text) if text else Fraction(24))


def convert(plan: dict[str, Any], project: str, engine: Any, location: str = "",
            progress: Callable[[str], None] | None = None, batch: int = 100,
            wait_s: float = 3600 * 24, work: str | None = None, transcribe: bool | None = None,
            ingested: Callable[[int, int, list[str]], None] | None = None, copy: bool = False,
            stage: Callable[[str, int, int], None] | None = None, faces: bool | None = None) -> Result:
    """`copy`: media the engine plays as it is (Avid's DNx and PCM) copied into the library
    unchanged; without it, it is used where it is and nothing is copied.
    `work`: the converter's own folder, where a graphic's picture and matte are joined
    into one file to ingest (never beside the Avid media); without it they aren't.
    `transcribe`: each file transcribed once it is in (None: as the engine's setting says).
    `faces`: each picture file's faces found once it is in (None: as the engine's setting says).
    `ingested(done, total, keys)`: after each batch of files, the media keys it brought in.
    `stage(name, done, total)`: what comes after the media, as it goes: "clips", then
    "sequences" (one call a sequence), then "bins"."""
    say = progress or (lambda _m: None)
    stage = stage or (lambda _n, _d, _t: None)
    res = Result()
    # Opened already by the shell that started this (it shows the project as it fills).
    if (engine.project(header=True).get("path") or "") != project:
        engine.open_project(project)

    # What the project holds already, by Avid id.
    have: dict[str, int] = {}
    half: list[int] = []
    ids_seen: list[int] = []
    bins_have: dict[str, tuple[int, list[int]]] = {}
    was: dict[int, dict[str, Any]] = {}  # each clip there already: its properties
    off: dict[int, list[tuple[int, int, int]]] = {}  # a clip: its items turned off, as (sequence, item, start)
    folders_have: dict[str, int] = {}
    for o in engine.objects(kinds=[CLIP, BIN, FOLDER, MULTICAM]):
        ids_seen.append(int(o["id"]))
        p = o.get("props") or {}
        if p.get("avid.clip_id"):
            have[str(p["avid.clip_id"])] = int(o["id"])
            if o["kind"] == CLIP:
                was[int(o["id"])] = p
        if o["kind"] == BIN and p.get("avid.bin"):
            bins_have[str(p["avid.bin"])] = (int(o["id"]), [int(x) for x in p.get("editbrain.contents") or []])
        if o["kind"] == FOLDER and p.get("avid.folder"):
            folders_have[str(p["avid.folder"])] = int(o["id"])
    # Every id the project holds (its sequences' tracks and items too), and the counter
    # the last run left, for parts of the project not read in yet.
    proj = engine.project()
    for sq in proj.get("sequences") or []:
        ids_seen.append(int(sq["id"]))
        if (sq.get("props") or {}).get(BUILDING):
            half.append(int(sq["id"]))  # a run stopped part way through it: built again, whole
        elif (sq.get("props") or {}).get("avid.clip_id"):
            have[str(sq["props"]["avid.clip_id"])] = int(sq["id"])
        for t in sq.get("tracks") or []:
            ids_seen.append(int(t["id"]))
            ids_seen.extend(int(i["id"]) for i in t.get("items") or [])
            for i in t.get("items") or []:
                played = ((i.get("source") or {}).get("Clip") or {}).get("clip")
                if played is not None and (i.get("props") or {}).get("editbrain.off") is True:
                    off.setdefault(int(played), []).append((int(sq["id"]), int(i["id"]), int(i["start"])))
    for sid in half:
        engine.remove_sequence(sid, label=TX.tr("Avid conversion"))
    ids = Ids(ids_seen)
    last = (proj.get("props") or {}).get("avid.next_id")
    if isinstance(last, int):
        ids.next = max(ids.next, last)

    # Media. A graphic's picture and matte are joined into one file with alpha, which
    # ingest makes its picture and alpha element; the matte alone is never ingested.
    mattes = {f for c in plan["clips"] for f in (c.get("alpha") or {}).values()}
    todo = [m for m in plan["media"] if m["file_id"] not in mattes]
    joins = _join_mattes(plan, work, res, say) if work else {}
    todo += [{"file_id": j, "source": path} for j, path in joins.items()]
    res.mattes_waiting = len(mattes) - len(joins)
    keys = _ingest(engine, todo, location, batch, wait_s, res, say, transcribe, ingested, copy, faces)
    # Avid's media is the Avid show's to keep: the locations it is used from are read-only,
    # so nothing of editbrain's is ever written among it.
    _keep_read_only(engine, [m["source"] for m in todo if m["file_id"] not in joins], say)
    # A joined file is working matter: once the library has its copy, it goes. No media
    # is kept outside a library.
    for j, path in joins.items():
        if j in keys:
            try:
                os.remove(path)
            except OSError:
                pass
    if joins:
        try:
            os.rmdir(os.path.join(str(work), "mattes"))
        except OSError:
            pass  # one not ingested yet is still there

    # Clips: masters first, then subclips (of a subclip after it), then groups.
    stage("clips", 0, len(plan["clips"]))
    changes: list[dict[str, Any]] = []

    def flush() -> None:
        while changes:
            engine.apply_changes(changes[:CHANGES_A_CALL], label=TX.tr("Avid conversion"))
            del changes[:CHANGES_A_CALL]

    by_id = {c["clip_id"]: c for c in plan["clips"]}
    masters = [c for c in plan["clips"] if c["usage"] == "master clip"]
    late: list[int] = []  # graphics there already, given their mattes by this run
    for c in masters:
        if c["clip_id"] in have:
            res.count(res.kept, "clip")
            # A graphic made by an earlier run without its matte (not joined then): given
            # it now, and turned on where it was cut in (below).
            cid = have[c["clip_id"]]
            given = _matte_late(c, cid, was.get(cid), keys)
            if given:
                changes.extend(given)
                res.mattes_joined += 1
                late.append(cid)
            continue
        tracks, offline = [], []
        for label, fid in zip(c["tracks"], c["media"]):
            if fid in keys:
                tracks.append({"name": label, "media": keys[fid], "channel": 0, "offset": 0})
            else:
                offline.append({"track": label, "file_id": fid})
        props: dict[str, Any] = {"editbrain.name": c["name"], "editbrain.tracks": tracks, "avid.clip_id": c["clip_id"]}
        if offline:
            props["avid.offline"] = offline
            res.offline_tracks += len(offline)
        if c.get("alpha"):
            props["avid.matte"] = c["alpha"]
            joined = next((keys[_join_id(c, label)] for label in c["alpha"] if _join_id(c, label) in keys), None)
            if joined:
                # Every picture track the graphic with its matte (Avid's V1 is the same
                # picture, keyed by an effect); its fill was made over black: premultiplied.
                for t in tracks:
                    if t["name"].startswith("V"):
                        t["media"] = joined
                props["editbrain.alpha"] = "premultiplied"
                res.mattes_joined += 1
        have[c["clip_id"]] = ids.take()
        changes.append({"AddObject": {"id": have[c["clip_id"]], "kind": CLIP, "props": props}})
        res.count(res.made, "clip")
    flush()

    subs = [c for c in plan["clips"] if c["usage"] == "subclip"]
    for _ in range(8):  # a subclip of a subclip, up to 8 deep
        later = []
        for c in subs:
            if c["clip_id"] in have:
                res.count(res.kept, "subclip")
                continue
            src = c.get("source")
            if src not in have:
                later.append(c)
                continue
            r = _rate(c.get("rate"))
            props = {"editbrain.name": c["name"], "editbrain.subclip_of": have[src],
                     "editbrain.range": [r.flicks(c.get("start", 0)), r.flicks(c.get("length", 0))],
                     "avid.clip_id": c["clip_id"]}
            have[c["clip_id"]] = ids.take()
            changes.append({"AddObject": {"id": have[c["clip_id"]], "kind": CLIP, "props": props}})
            res.count(res.made, "subclip")
        flush()
        if not later or len(later) == len(subs):
            subs = later
            break
        subs = later
    for c in subs:
        res.left_out.append((c["name"], TX.tr("a subclip of a clip not brought in")))

    for c in plan["clips"]:
        if c["usage"] != "group clip":
            continue
        if c["clip_id"] in have:
            res.count(res.kept, "group")
            continue
        angles = _angles(c, have)
        if len(angles) < 1:
            res.left_out.append((c["name"], TX.tr("a group whose angles were not brought in")))
            continue
        have[c["clip_id"]] = int(engine.add_multicam(c["name"], angles, sync="marks",
                                                     props={"avid.clip_id": c["clip_id"]}, label=TX.tr("Avid conversion")))
        res.count(res.made, "group")
    for c in plan["clips"]:
        if c["usage"] not in ("master clip", "subclip", "group clip", "group angles"):
            res.left_out.append((c["name"] or c["clip_id"], TX.tr("an Avid {usage}: not carried over yet", usage=c['usage'])))

    flush()
    _turn_on(engine, late, off, res)

    # Sequences, each built whole: its tracks and items as changes, then its transitions
    # and markers through the engine (which fits a transition to the media's handles).
    # By id: asked for all, the engine answers for the bins it has read in (it lets go of
    # those not used for a while).
    clip_info = {int(c["id"]): c for c in engine.clips(ids=sorted(set(have.values()))) if "error" not in c}
    # A still (Avid keeps an imported picture as one frame) has no rate of its own.
    one_frame = {m["file_id"] for m in plan["media"] if m.get("kind") == "picture" and int(m.get("length") or 0) == 1}
    for c in masters:
        if c["clip_id"] in have and any(f in one_frame for f in c.get("media") or []):
            clip_info.setdefault(have[c["clip_id"]], {})["still"] = True
    names = {c["clip_id"]: c["name"] for c in plan["clips"]}
    for n, sq in enumerate(plan["sequences"]):
        stage("sequences", n, len(plan["sequences"]))
        if sq["clip_id"] in have:
            res.count(res.kept, "sequence")
            continue
        sid, b = build_sequence(sq, ids, have, clip_info, names, by_id)
        b.changes[0]["AddSequence"]["props"][BUILDING] = True  # till it is whole (below)
        for i in range(0, len(b.changes), CHANGES_A_CALL):
            engine.apply_changes(b.changes[i:i + CHANGES_A_CALL], label=TX.tr("Avid conversion"))
        have[sq["clip_id"]] = sid
        engine.set_sequence_format(sid, size=b.size or (1920, 1080))
        for track, at, frames, tk, align in b.transitions:
            try:
                engine.set_transition([track], at, frames=frames, kind=tk, align=align, label=TX.tr("Avid conversion"))
                res.transitions += 1
            except Exception as ex:  # a cut it can't find or handles too short: reported
                b.markers.append((at, "magenta", "Avid: transition", f"not made: {ex}"))  # not text
                res.transitions_failed += 1
        for at, colour, name, note in b.markers:
            engine.add_marker(sid, at, colour=colour, name=name, note=note, label=TX.tr("Avid conversion"))
        engine.set_property(sid, BUILDING, remove=True)
        res.count(res.made, "sequence")
        res.items += b.items
        res.speeds += b.speeds
        res.levels += b.levels
        res.markers += len(b.markers)
        for k, v in b.effects_left.items():
            res.effects_left[k] = res.effects_left.get(k, 0) + v
        for k, v in b.effects_waiting.items():
            res.effects_waiting[k] = res.effects_waiting.get(k, 0) + v
        say(TX.tr("sequence {name}: {items} items, {transitions} transitions, {markers} markers", name=sq['name'], items=b.items, transitions=len(b.transitions), markers=len(b.markers)))

    # Folders and bins.
    def folder(path: str) -> int | None:
        if not path:
            return None
        if path in folders_have:
            return folders_have[path]
        parent = folder(os.path.dirname(path))
        fid = ids.take()
        props: dict[str, Any] = {"editbrain.name": os.path.basename(path), "avid.folder": path}
        if parent is not None:
            props["editbrain.parent"] = parent
        changes.append({"AddObject": {"id": fid, "kind": FOLDER, "props": props}})
        folders_have[path] = fid
        res.count(res.made, "folder")
        return fid

    stage("bins", 0, len(plan["bins"]))
    for b in plan["bins"]:
        contents = [have[i] for i in b["items"] if i in have]
        if b["path"] in bins_have:
            bid, old = bins_have[b["path"]]
            more = [i for i in contents if i not in old]
            if more:
                changes.append({"SetProp": {"target": bid, "key": "editbrain.contents", "value": old + more}})
            res.count(res.kept, "bin")
            continue
        parent = folder(os.path.dirname(b["path"]))
        name = os.path.splitext(os.path.basename(b["path"]))[0]
        props = {"editbrain.name": name, "editbrain.contents": contents, "avid.bin": b["path"]}
        if parent is not None:
            props["editbrain.parent"] = parent
        bid = ids.take()
        changes.append({"AddObject": {"id": bid, "kind": BIN, "props": props}})
        bins_have[b["path"]] = (bid, contents)
        res.count(res.made, "bin")
    changes.append({"SetProp": {"target": int(proj["id"]), "key": "avid.next_id", "value": ids.next}})
    flush()
    say(TX.tr("made {made}, there already {kept}", made=res.made, kept=res.kept))
    return res


def _angles(c: dict[str, Any], have: dict[str, int]) -> list[dict[str, Any]]:
    """A group's angles for a multicam: one per angle (its picture's clip, else its
    sound's), each marked at the clip time that plays at the same group time as the
    others' marks: the latest start."""
    by_track: dict[int, dict[str, Any]] = {}
    for a in c.get("angles") or []:
        if a["kind"] == "picture" or a["track"] not in by_track:
            by_track[a["track"]] = a
    latest = max((a["offset"] for a in by_track.values()), default=0)
    out = []
    for n in sorted(by_track):
        a = by_track[n]
        if a["clip"] in have:
            out.append({"clip": have[a["clip"]], "mark": latest - a["offset"]})
    return out


def _matte_late(c: dict[str, Any], cid: int, props: dict[str, Any] | None, keys: dict[str, str]) -> list[dict[str, Any]]:
    """The changes giving a graphic's clip, there already without its matte, the file its
    picture and matte are joined in; none when it has it, or there is no such file."""
    joined = next((keys[_join_id(c, label)] for label in c.get("alpha") or {} if _join_id(c, label) in keys), None)
    if not joined or props is None or props.get("editbrain.alpha"):
        return []
    tracks = [{**t, "media": joined} if str(t.get("name", "")).startswith("V") else t for t in props.get("editbrain.tracks") or []]
    return [{"SetProp": {"target": cid, "key": "editbrain.tracks", "value": tracks}},
            {"SetProp": {"target": cid, "key": "editbrain.alpha", "value": "premultiplied"}}]


def _turn_on(engine: Any, late: list[int], off: dict[int, list[tuple[int, int, int]]], res: Result) -> None:
    """Where a graphic given its matte late (`late`, clips) was cut in turned off (`off`: a
    clip's items as (sequence, item, start)): turned on, and the markers there saying it
    was off, or that its key was left out, taken away."""
    marks: dict[int, list[dict[str, Any]]] = {}
    for cid in late:
        for sid, item, start in off.get(cid, []):
            engine.set_property(item, "editbrain.off", remove=True)
            if sid not in marks:
                marks[sid] = [m for m in engine.markers(sequence=sid).get("markers") or [] if str(m.get("name", "")).startswith("Avid:")]
            for m in marks[sid]:
                about = str(m.get("name", "")).upper()
                if int(m.get("at", -1)) == start and ("GRAPHIC" in about or "MATTE" in about):
                    engine.remove_annotation(int(m["id"]), label=TX.tr("Avid conversion"))
            res.graphics_on += 1


def _join_id(c: dict[str, Any], label: str) -> str:
    """The joined file's id: its picture's and matte's."""
    fill = dict(zip(c["tracks"], c["media"])).get(label)
    return f"joined:{fill}+{c['alpha'][label]}"


def _size(path: str) -> tuple[int, int] | None:
    """A file's picture, wide and high, as stored."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        w, h = r.stdout.strip().splitlines()[0].split(",")[:2]
        return int(w), int(h)
    except (IndexError, ValueError):
        return None


def _keep_read_only(engine: Any, sources: list[str], say: Callable[[str], None]) -> None:
    """Each media location holding one of `sources` made read-only, if it is not."""
    try:
        st = engine.status()
        places = dict(st.media_locations)
        read_only = set(st.read_only_locations)
    except Exception:  # noqa: BLE001  (an engine from before read-only locations)
        return
    for name, at in sorted(places.items()):
        root = os.path.join(os.path.normpath(at), "")
        if name in read_only or not any(os.path.normpath(s).startswith(root) for s in sources):
            continue
        # The deepest location holding a file decides, so only one that holds sources itself.
        deeper = [os.path.join(os.path.normpath(p), "") for n, p in places.items() if n != name and os.path.join(os.path.normpath(p), "").startswith(root)]
        if not any(os.path.normpath(s).startswith(root) and not any(os.path.normpath(s).startswith(d) for d in deeper) for s in sources):
            continue
        try:
            engine.set_media_location(name, at, read_only=True)
            say(TX.tr("media location {name} ({at}) is read-only from now on: Avid's media is used where it is, and nothing is written there", name=name, at=at))
        except Exception as ex:  # noqa: BLE001  (it holds a library: left as it is, said)
            say(TX.tr("media location {name} is not made read-only: {problem}", name=name, problem=ex))


def _join_mattes(plan: dict[str, Any], work: str, res: Result, say: Callable[[str], None]) -> dict[str, str]:
    """Each graphic's picture and matte, both found, joined in the work folder into one
    ProRes 4444 file with alpha (FFmpeg's alphamerge): join id: its path. The library
    takes a copy and the joined file is then deleted (`convert`); a later run joins it
    again under the same name, which ingest knows it has."""
    found = {m["file_id"]: m["source"] for m in plan["media"]}
    folder = os.path.join(work, "mattes")
    out: dict[str, str] = {}
    for c in plan["clips"]:
        for label, matte in (c.get("alpha") or {}).items():
            fill = dict(zip(c["tracks"], c["media"])).get(label)
            if fill not in found or matte not in found:
                continue
            jid = _join_id(c, label)
            path = os.path.join(folder, "".join(ch if ch.isalnum() else "_" for ch in jid.split(":")[-1])[-120:] + ".mov")
            if not os.path.exists(path):
                os.makedirs(folder, exist_ok=True)
                part = path + ".part.mov"
                # The picture at the matte's size: a thin-raster DNxHD (1440 wide for 1920)
                # has a full-raster matte, and alphamerge joins only frames of one size.
                size = _size(found[matte])
                fit = f"scale={size[0]}:{size[1]},setsar=1" if size and size != _size(found[str(fill)]) else "null"
                r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", found[str(fill)], "-i", found[matte], "-filter_complex",
                                    f"[1:v]format=gray[a];[0:v]{fit}[f];[f][a]alphamerge,format=yuva444p10le", "-c:v", "prores_ks",
                                    "-profile:v", "4444", "-an", part], capture_output=True, text=True)
                if r.returncode != 0 or not os.path.exists(part):
                    res.failed.append((found[matte], TX.tr("its matte couldn't be joined to its picture: {problem}", problem=(r.stderr.strip().splitlines() or ["?"])[-1])))
                    continue
                os.replace(part, path)
            out[jid] = path
    if out:
        say(TX.tr("mattes: {n} joined to their pictures", n=len(out)))
    return out


def _ingest(engine: Any, media: list[dict[str, Any]], location: str, batch: int, wait_s: float,
            res: Result, say: Callable[[str], None], transcribe: bool | None = None,
            ingested: Callable[[int, int, list[str]], None] | None = None, copy: bool = False,
            faces: bool | None = None) -> dict[str, str]:
    """Each file into the project's library: returns file id: media key."""
    keys: dict[str, str] = {}
    # By the path as the engine says it (normalized: on Windows it says C:\x\y for a
    # C:\x/y given), its jobs matched to their files.
    by_source = {os.path.normcase(os.path.normpath(m["source"])): m for m in media}
    sources = [m["source"] for m in by_source.values()]
    deadline = time.monotonic() + wait_s
    for i in range(0, len(sources), batch):
        part = sources[i:i + batch]
        before = set(keys.values())
        jobs = engine.ingest("", part, location=location, transcribe=transcribe, copy=copy, faces=faces)
        pending: dict[tuple[str, int], str] = {}  # (library, job): source; a job's number is its library's own
        for j in jobs:
            if j["state"] == "done" and j.get("key"):
                keys[by_source[os.path.normcase(os.path.normpath(j["source"]))]["file_id"]] = j["key"]
                res.already += 1
            elif j["state"] in FINAL:
                res.failed.append((j["source"], j.get("note") or j["state"]))
            else:
                pending[(str(j["library"]), int(j["job"]))] = j["source"]
        while pending and time.monotonic() < deadline:
            for j in engine.status().ingest:
                key = (str(j.library), int(j.job))
                if key in pending and j.state in FINAL and j.source == pending[key]:
                    src = pending.pop(key)
                    if j.state == "done" and j.key:
                        keys[by_source[os.path.normcase(os.path.normpath(src))]["file_id"]] = j.key
                        res.ingested += 1
                    else:
                        res.failed.append((src, j.note or j.state))
            if pending:
                time.sleep(0.5)
        for src in pending.values():
            res.failed.append((src, TX.tr("still ingesting when the conversion stopped waiting")))
        say(TX.tr("media: {done} of {total} files in", done=min(i + batch, len(sources)), total=len(sources)))
        if ingested is not None:
            ingested(min(i + batch, len(sources)), len(sources), sorted(set(keys.values()) - before))
    return keys


def report(plan: dict[str, Any], project: str, res: Result) -> str:
    def kinds(n: dict[str, int]) -> str:
        return ', '.join(f'{v} {k}s' for k, v in sorted(n.items())) or TX.tr("nothing")

    out = [TX.tr("# Converted into {project}", project=project), "", TX.tr("From the plan for {project}, made {made}.", project=plan['project'], made=plan['made']), "",
           TX.tr("## Done"), "",
           TX.tr("- Media: {ingested} files ingested, {already} in the library already, {failed} failed.", ingested=res.ingested, already=res.already, failed=len(res.failed)),
           TX.tr("- Made: {kinds}.", kinds=kinds(res.made)),
           TX.tr("- There already: {kinds}.", kinds=kinds(res.kept)),
           TX.tr("- {n} clip tracks are offline (their file missing, damaged or failed), kept in each clip's avid.offline to relink.", n=res.offline_tracks),
           (TX.tr("- {joined} graphics given their mattes as alpha; {waiting} mattes not joined (their graphics come in turned off, marked); "
                  "{on} places a graphic was off for want of its matte turned on.", joined=res.mattes_joined, waiting=res.mattes_waiting, on=res.graphics_on)
            if res.graphics_on else
            TX.tr("- {joined} graphics given their mattes as alpha; {waiting} mattes not joined (their graphics come in turned off, marked).",
                  joined=res.mattes_joined, waiting=res.mattes_waiting)),
           TX.tr("- Sequences: {built} built, {items} items, {transitions} transitions"
                 " ({not_made} not made, marked), {speeds} speed changes, {levels} levels and pans, {markers} markers.",
                 built=res.made.get('sequence', 0), items=res.items, transitions=res.transitions, not_made=res.transitions_failed,
                 speeds=res.speeds, levels=res.levels, markers=res.markers),
           TX.tr("- Each place something was left out has a marker: red for a clip missing or offline, magenta for an effect.")]
    if res.effects_left:
        out += ["", TX.tr("## Effects left out, marked"), "", TX.tr("| Effect | Uses |"), "| --- | ---: |"]
        out += [f"| {_effect_name(k)} | {v} |" for k, v in sorted(res.effects_left.items(), key=lambda kv: -kv[1])]
    if res.effects_waiting:
        out += ["", TX.tr("## Effects to carry over, not yet (the item kept as it is, unmarked)"), "", TX.tr("| Effect | Uses |"), "| --- | ---: |"]
        out += [f"| {_effect_name(k)} | {v} |" for k, v in sorted(res.effects_waiting.items(), key=lambda kv: -kv[1])]
    if res.failed:
        out += ["", TX.tr("## Media that failed ({n})", n=len(res.failed)), ""] + [f"- {s}: {why}" for s, why in res.failed]
    if res.left_out:
        out += ["", TX.tr("## Left out ({n})", n=len(res.left_out)), ""] + [f"- {n}: {why}" for n, why in res.left_out[:500]]
    return "\n".join(out) + "\n"


def narrow(plan: dict[str, Any], sequences: list[str]) -> dict[str, Any]:
    """The plan for only these sequences (by name): the clips they cut from and what
    those play (a subclip's clip, a group's angles), their media, and the bins holding
    any of it."""
    chosen = [q for q in plan["sequences"] if q["name"] in sequences]
    by_id = {c["clip_id"]: c for c in plan["clips"]}
    need: set[str] = set()

    def cuts(events: list[dict[str, Any]]) -> None:
        for e in events:
            if e["e"] == "cut" and e.get("clip"):
                todo.append(e["clip"])
            cuts(e.get("inputs") or e.get("events") or e.get("angles") or [])

    todo: list[str] = []
    for q in chosen:
        for t in q["tracks"]:
            cuts(t["events"])
    while todo:
        c = todo.pop()
        if c in need or c not in by_id:
            continue
        need.add(c)
        e = by_id[c]
        if e.get("source"):
            todo.append(e["source"])
        todo.extend(a["clip"] for a in e.get("angles") or [])
    clips = [c for c in plan["clips"] if c["clip_id"] in need]
    files = {f for c in clips for f in (c.get("media") or []) + list((c.get("alpha") or {}).values())}
    keep = need | {q["clip_id"] for q in chosen}
    bins = [dict(b, items=[i for i in b["items"] if i in keep]) for b in plan["bins"]]
    return dict(plan, sequences=chosen, clips=clips, media=[m for m in plan["media"] if m["file_id"] in files],
                bins=[b for b in bins if b["items"]])


def connect(socket: str | None) -> Any:
    return Engine(socket)


def load_plan(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        plan: dict[str, Any] = json.load(f)
    from .plan import VERSION
    if plan.get("version") != VERSION:
        raise ValueError(TX.tr("{path}: a plan of version {version}, not {wanted}: make it again", path=path, version=plan.get('version'), wanted=VERSION))
    return plan


# Sequences.

COMPATIBLE = {frozenset({Fraction(24000, 1001), Fraction(24)}), frozenset({Fraction(30000, 1001), Fraction(30)}),
              frozenset({Fraction(60000, 1001), Fraction(60)})}
UNITY = 1 << 29  # Avid's level at unity gain (its fixed point)
COLOURS = ("red", "green", "blue", "cyan", "magenta", "yellow", "white", "black")


@dataclass
class Built:
    """One sequence's changes, and what is done after them through the engine."""

    changes: list[dict[str, Any]] = field(default_factory=list)
    transitions: list[tuple[int, int, int, str, str]] = field(default_factory=list)  # track, at, frames, kind, align
    markers: list[tuple[int, str, str, str]] = field(default_factory=list)  # at, color, name, note
    items: int = 0
    speeds: int = 0
    levels: int = 0  # items given Avid's level, pan or rubber band
    effects_left: dict[str, int] = field(default_factory=dict)  # effect: uses not carried (marked)
    effects_waiting: dict[str, int] = field(default_factory=dict)  # effect: uses to carry, not yet (no marker)
    size: tuple[int, int] | None = None


class _Track:
    def __init__(self, b: Built, ids: Ids, track_id: int, label: str, kind: str, seq_rate: EditRate,
                 have: dict[str, int], clip_info: dict[int, dict[str, Any]], names: dict[str, str],
                 plan_clips: dict[str, dict[str, Any]]):
        self.b, self.ids, self.track_id, self.label, self.kind = b, ids, track_id, label, kind
        self.plan_clips = plan_clips
        self.seq_rate, self.have, self.clip_info, self.names = seq_rate, have, clip_info, names
        self.items: list[dict[str, Any]] = []
        # A transition waiting for what follows it: an item (a cut between two, or one
        # coming in from nothing) or a gap (the item before going out to nothing).
        self.pending: dict[str, Any] | None = None

    def flicks(self, e: dict[str, Any], n: int | None = None) -> int:
        return _rate(e.get("rate")).flicks(e["len"] if n is None else n)

    def place(self, events: list[dict[str, Any]], pos: int) -> int:
        for e in events:
            pos = self.event(e, pos)
        return pos

    def event(self, e: dict[str, Any], pos: int) -> int:
        kind = e["e"]
        if kind == "gap":
            if self.flicks(e):  # Avid wraps pieces in filler of none: not a gap
                self.edge_out()
            return pos + self.flicks(e)
        if kind == "cut":
            self.cut(e, pos, self.flicks(e), None)
            return pos + self.flicks(e)
        if kind == "transition":
            self.edge_out()
            start = pos - self.flicks(e)
            n = e["len"]
            cp = int(e.get("cutpoint", 0))
            t = e.get("effect") or ""
            tk = "dip_black" if "DIP" in t.upper() and self.kind == "picture" else "dissolve"
            if "DISSOLVE" not in t.upper() and "DIP" not in t.upper() and "FADE" not in t.upper():
                self.left(t, start + self.flicks(e, cp), "a transition editbrain hasn't: a dissolve in its place")  # not text
            last = self.items[-1] if self.items and self.items[-1]["start"] + self.items[-1]["dur"] == pos else None
            self.pending = {"start": start, "cut": start + self.flicks(e, cp), "end": pos, "kind": tk,
                            "frames": max(1, round(Fraction(self.flicks(e)) / self.seq_rate.flicks(1))),
                            "align": "start" if cp <= n // 4 else "end" if cp >= n - n // 4 else "centre",
                            "before": last}
            return start
        if kind == "nested":
            self.place(e.get("events") or [], pos)
            return pos + self.flicks(e)
        if kind == "group":
            angles = e.get("angles") or []
            n = e.get("selected", 0)
            if 0 <= n < len(angles):
                self.event(angles[n], pos)
            return pos + self.flicks(e)
        if kind == "effect":
            self.effect(e, pos)
            return pos + self.flicks(e)
        return pos + self.flicks(e)

    def effect(self, e: dict[str, Any], pos: int) -> None:
        name = e.get("effect") or ""
        speed = e.get("speed")
        inputs = e.get("inputs") or []
        if speed is not None:
            cut = _first_cut(inputs)
            if cut is not None:
                self.cut(cut, pos, self.flicks(e), (int(speed[0]), int(speed[1])), adapter=bool(e.get("adapter")))
            if not e.get("adapter"):
                self.b.speeds += 1
            return
        keys = next((x for x in inputs if x["e"] == "keys"), None)
        if name == "Audio Pan Volume" or e.get("level") is not None or e.get("pan") is not None:
            # Avid's sound level and pan: the item kept, given them.
            n = len(self.items)
            for x in inputs:
                if x["e"] != "keys" and _first_cut([x]) is not None:
                    self.event(x, pos)
                    break
            self.mix(self.items[n:], e, keys, pos)
            return
        # The item kept: its effect's first input that plays something.
        n = len(self.items)
        for x in inputs:
            if _first_cut([x]) is not None:
                self.event(x, pos)
                break
        placed = self.items[n:]
        if any(k in name.upper() for k in ("GRAPHIC", "MATTE")) and placed and all(
                self.clip_info.get(i["source"]["Clip"]["clip"], {}).get("alpha") for i in placed):
            return  # a graphic keyed over the picture through its matte: its alpha does that
        from .survey import carries
        what = carries(name)
        if what.startswith("left out"):
            self.left(name, pos, "left out")  # not text
        else:
            self.b.effects_waiting[name] = self.b.effects_waiting.get(name, 0) + 1

    def mix(self, items: list[dict[str, Any]], e: dict[str, Any], keys: dict[str, Any] | None, pos: int) -> None:
        """Avid's level (fixed, times its rubber band's points) and pan on the items an
        Audio Pan Volume holds: editbrain's gain (linear) and pan (-1 to 1), or "level"
        keyframes (dB, at times in the item's clip) where the band has points."""
        gain = e["level"] / UNITY if e.get("level") is not None else 1.0
        pan = max(-1.0, min(1.0, (e["pan"] - 16384) / 16384)) if e.get("pan") is not None else None
        points = keys.get("points") if keys else None
        if points or abs(gain - 1.0) > 1e-6 or pan:
            self.b.levels += 1
        for item in items:
            props = item["props"]
            if pan:
                props["editbrain.pan"] = round(pan, 4)
            speed = Fraction(*props["editbrain.speed"]["rate"]) if "editbrain.speed" in props else Fraction(1)
            if points:
                r = _rate(keys.get("rate") if keys else None)
                level: list[dict[str, Any]] = []
                for num, den, v in points:
                    at = pos + round(Fraction(num, den) * r.flicks(1))
                    clip_at = item["source_in"] + round((at - item["start"]) * speed)
                    if level and level[-1]["at"] >= clip_at:
                        continue  # in time order, one a time
                    level.append({"at": clip_at, "v": _db(v / UNITY * gain)})
                props["editbrain.keys"] = {"level": level}
            elif abs(gain - 1.0) > 1e-6:
                props["editbrain.gain"] = round(gain, 6)

    def edge_out(self) -> None:
        """A transition with nothing after it: the item before it goes out to nothing, at
        its end, inside its own length."""
        p, self.pending = self.pending, None
        if p is not None and p["before"] is not None:
            b = p["before"]
            self.b.transitions.append((self.track_id, b["start"] + b["dur"], p["frames"], p["kind"], p["align"]))

    def finish(self) -> None:
        self.edge_out()

    def left(self, effect: str, at: int, why: str) -> None:
        self.b.effects_left[effect] = self.b.effects_left.get(effect, 0) + 1
        self.b.markers.append((at, "magenta", f"Avid: {_effect_name(effect)}", f"{self.label}: {why}"))  # not text

    def cut(self, e: dict[str, Any], pos: int, dur: int, speed: tuple[int, int] | None, adapter: bool = False) -> None:
        avid = e.get("clip")
        number = e.get("track") or 1
        from_angle: int | None = None
        angles = self.plan_clips.get(avid or "", {})
        if angles.get("usage") == "group angles":
            # A group cut: this track of the group's angles composition is one angle's
            # clip, from where that angle starts in the group (flattened to it).
            a = next((a for a in angles.get("angles") or [] if a["kind"] == self.kind and a["track"] == number), None)
            if a is not None:
                avid, number = a["clip"], a["source_track"]
                from_angle = _rate(e.get("rate")).flicks(e.get("start", 0)) - a["offset"]
        clip = self.have.get(avid) if avid else None
        label = f"{'V' if self.kind == 'picture' else 'A'}{number}"
        start = pos
        pending = self.pending if self.pending is not None and self.pending["start"] == pos else None
        if pending is not None:
            self.pending = None
        elif self.pending is not None:
            self.edge_out()
        if clip is None or label not in (self.clip_info.get(clip, {}).get("tracks") or []):
            name = self.names.get(avid or "", "") or "an Avid clip"  # not text
            if clip is None:
                self.b.markers.append((pos, "red", f"Missing: {name}", f"{self.label}: not brought in, or no media"))  # not text
            else:
                self.b.markers.append((pos, "red", f"Offline: {name} {label}", f"{self.label}: its file is missing"))  # not text
            return
        r = _rate(e.get("rate"))
        info = self.clip_info[clip]
        clip_rate = Fraction(info["rate"][0], info["rate"][1]) if info.get("rate") else r.rate
        props: dict[str, Any] = {}
        if from_angle is not None:
            source_in = from_angle
        elif speed is None and self.kind == "picture" and not info.get("still") and clip_rate != r.rate \
                and frozenset({clip_rate, r.rate}) in COMPATIBLE:
            # Avid plays a picture of a compatible rate frame for frame (23.976 in 24): its
            # frames at the cut's count, the clip at the rates' ratio. (Its sound is sped
            # only by a mixed-rate adapter, which says so.)
            ratio = r.rate / clip_rate
            speed = (ratio.numerator, ratio.denominator)
            source_in = EditRate.of(clip_rate).flicks(e.get("start", 0))
        else:
            source_in = r.flicks(e.get("start", 0))
        if speed is not None and speed != (1, 1):
            props["editbrain.speed"] = {"rate": [speed[0], speed[1]]}
            if self.kind == "sound":
                props["editbrain.speed"]["sound"] = "varispeed"
        if pending is not None and pending["before"] is not None:
            # A cut under a transition: the outgoing item ends at the cut, this one starts
            # there (what each has past it are its handles, the transition's to play).
            b = pending["before"]
            b["dur"] = pending["cut"] - b["start"]
            skip = pending["cut"] - start
            start, dur = start + skip, dur - skip
            source_in += round(skip * Fraction(*(speed or (1, 1))))
            self.b.transitions.append((self.track_id, pending["cut"], pending["frames"], pending["kind"], pending["align"]))
        elif pending is not None:
            # Coming in from nothing, at its start.
            self.b.transitions.append((self.track_id, start, pending["frames"], pending["kind"], pending["align"]))
        if dur <= 0:
            return
        # (Avid's graphic clip: V1 its fill, V2 its fill and matte; a key cuts in either.)
        matte = self.plan_clips.get(avid or "", {}).get("alpha")
        if matte and not info.get("alpha"):
            # A graphic over the picture through its matte, the matte not joined (missing,
            # or a kind FFmpeg can't read): solid without it, so it stays off (in its
            # place, unseen), marked.
            props["editbrain.off"] = True
            self.b.markers.append((start, "magenta", f"Avid: graphic {self.names.get(avid or '', '')}",  # not text
                                   f"{self.label}: turned off: its matte couldn't be joined to it"))  # not text
        item = {"id": self.ids.take(), "start": start, "dur": dur, "source": {"Clip": {"clip": clip, "track": label}},
                "source_in": source_in, "slip": 0, "props": props}
        if self.items and self.items[-1]["start"] + self.items[-1]["dur"] > start:
            self.items[-1]["dur"] = start - self.items[-1]["start"]  # never overlapping
            if self.items[-1]["dur"] <= 0:
                self.items.pop()
        self.items.append(item)
        if self.b.size is None and self.kind == "picture" and info.get("width"):
            self.b.size = (int(info["width"]), int(info["height"]))


def _db(g: float) -> float:
    return -96.0 if g <= 0 else round(20 * math.log10(g), 2)


def _first_cut(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    for x in events:
        if x["e"] == "cut" and x.get("clip"):
            return x
        found = _first_cut(x.get("inputs") or x.get("events") or ([x["angles"][x.get("selected", 0)]]
                                                                   if x.get("angles") and 0 <= x.get("selected", 0) < len(x["angles"]) else []))
        if found is not None:
            return found
    return None


def _effect_name(effect: str) -> str:
    """Avid's id made readable: EFF2_BLEND_DISSOLVE to Blend Dissolve."""
    words = effect.split(".")[-1].replace("EFF2_", "").replace("EFF_", "").replace("_", " ").strip()
    return words.title() if words else effect


def build_sequence(s: dict[str, Any], ids: Ids, have: dict[str, int], clip_info: dict[int, dict[str, Any]],
                   names: dict[str, str], plan_clips: dict[str, dict[str, Any]]) -> tuple[int, Built]:
    b = Built()
    seq_id = ids.take()
    rate = _rate(s.get("rate"))
    b.changes.append({"AddSequence": {"id": seq_id, "name": s["name"], "rate": [rate.rate.numerator, rate.rate.denominator],
                                      "tracks": [], "props": {"avid.clip_id": s["clip_id"]}}})
    tracks = sorted(s["tracks"], key=lambda t: (t["kind"] != "picture", t["number"]))
    for i, t in enumerate(tracks):
        tid = ids.take()
        b.changes.append({"AddTrack": {"sequence": seq_id, "index": i, "track": {
            "id": tid, "kind": "Video" if t["kind"] == "picture" else "Audio", "name": t["name"],  # not text
            "number": t["number"], "items": [], "props": {}}}})
        tr = _Track(b, ids, tid, t["name"], t["kind"], rate, have, clip_info, names, plan_clips)
        tr.place(t["events"], 0)
        tr.finish()
        for item in tr.items:
            b.changes.append({"AddItem": {"track": tid, "item": item}})
        b.items += len(tr.items)
    for m in s.get("markers") or []:
        colour = str(m.get("colour") or "red").lower()
        b.markers.append((rate.flicks(m["at"]), colour if colour in COLOURS else "red", m.get("comment") or "", ""))
    return seq_id, b
