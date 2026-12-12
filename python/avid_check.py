"""The Avid converter's survey and media index (python/editbrain_avid, docs/avid-conversion.md):
no engine, no screen. Runs in the converter's own venv (scripts/avid_setup.sh), and starts
itself there when run with another Python:

    .venv/bin/python python/avid_check.py [--dir <folder>]

- mypy in strict mode passes over the whole converter, as the spec requires.
- Edit rates are held exactly: Avid's 23.976 is 24000/1001, an MXF's "48000/1" is 48000.
- A project of its own: media made by ffmpeg as Avid makes it (OP-Atom MXF, DNxHD picture,
  one file per sound channel), and bins made by pyavb whose clips name those files: a
  dailies bin (a master clip of picture and two sound channels, one of them with no file;
  a subclip of it) and a cuts bin (a sequence: a gap, a cut from the master clip, a cut
  from the subclip). A copy in the Attic is not read.
- The reader finds both bins and not the Attic's; the clips, the subclip's master, the
  sequence's length, tracks and events are as made.
- The media index reads the three MXFs, keeps them, and on a rescan reads only a file
  that changed; each file's clip and media IDs are the ones the bins name.
- The survey finds the two sound and picture files and the one missing, and what the cuts
  use: the two cuts' spans with handles merged, to the frame.
- Ingest uses DNx where it is: the check's DNxHD MXF is not copied, the catalog
  pointing at it; an H.264 proxy becomes DNxHR LB (docs/media-spec.md).
- Read only: the project and media are made read-only before the survey runs, and are
  byte for byte and time for time as they were after it; a work folder inside the
  project or the media is refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "editbrain_api"))
from editbrain import runtime  # noqa: E402

VENV = os.environ.get("EDITBRAIN_AVID") or os.path.join(runtime.data_home(), "editbrain", "avid")
PY = os.path.join(VENV, "venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def in_venv() -> None:
    try:
        import avb  # noqa: F401
        import aaf2  # noqa: F401
    except ImportError:
        # In the venv already, by its folder: its python and the shell's .venv's can both
        # be links to the one system python (uv on Mint), so comparing them
        # resolved said "missing" of a venv just made.
        if os.path.realpath(sys.prefix) == os.path.realpath(os.path.join(VENV, "venv")) or not os.path.exists(PY):
            print(f"FAIL the converter's venv is missing: run scripts/avid_setup.sh (looked in {VENV})")
            sys.exit(1)
        if os.name == "nt":
            # Windows' exec starts a new process and ends this one at once, saying 0 to the
            # runner while the check goes on: the venv's run waited for, its code passed on.
            import subprocess
            sys.exit(subprocess.run([PY, os.path.abspath(__file__), *sys.argv[1:]]).returncode)
        os.execv(PY, [PY, os.path.abspath(__file__), *sys.argv[1:]])


def mxf(path: str, args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-f", "mxf_opatom", path], check=True)


def tree_state(*folders: str) -> dict[str, tuple[str, int, int]]:
    out = {}
    for folder in folders:
        for dirpath, _, files in os.walk(folder):
            for n in files:
                p = os.path.join(dirpath, n)
                st = os.stat(p)
                with open(p, "rb") as f:
                    out[p] = (hashlib.sha256(f.read()).hexdigest(), st.st_size, st.st_mtime_ns)
    return out


def set_writable(folders: list[str], writable: bool) -> None:
    for folder in folders:
        for dirpath, dirs, files in os.walk(folder):
            for n in files + dirs:
                p = os.path.join(dirpath, n)
                os.chmod(p, (0o755 if os.path.isdir(p) else 0o644) if writable else (0o555 if os.path.isdir(p) else 0o444))
        os.chmod(folder, 0o755 if writable else 0o555)


def make_bins(proj: str, files: dict[str, object]) -> dict[str, str]:
    """The dailies and cuts bins, their clips naming the MXFs' IDs. Returns the IDs made."""
    import avb  # type: ignore[import-untyped]
    from avb.mobid import MobID  # type: ignore[import-untyped]

    rate = 24
    ids: dict[str, str] = {}

    def file_mob(f: object, kind: str, urn: str | None, name: str) -> object:
        m = f.create.Composition(mob_type="SourceMob")  # type: ignore[attr-defined]
        if kind == "picture":
            m.descriptor = f.create.CDCIDescriptor()  # type: ignore[attr-defined]
            m.descriptor.stored_width, m.descriptor.stored_height = 1920, 1080
            m.descriptor.edit_rate = rate
            m.descriptor.length = 48
        else:
            m.descriptor = f.create.PCMADescriptor()  # type: ignore[attr-defined]
            d = m.descriptor
            d.channels, d.quantization_bits, d.sample_rate = 1, 24, 48000
            d.locked, d.has_peak_envelope_data = False, False
            d.block_align, d.average_bps, d.timecode_framerate = 3, 144000, ""
            for n in ("audio_ref_level", "electro_spatial_formulation", "dial_norm", "coding_format",
                      "sequence_offset", "peak_envelope_version", "peak_envelope_format",
                      "points_per_peak_value", "peak_envelope_block_size", "peak_channel_count",
                      "peak_frame_count", "peak_of_peaks_offset", "peak_envelope_timestamp", "ebu_timestamp"):
                setattr(d, n, 0)
            m.descriptor.edit_rate = 48000
            m.descriptor.length = 96000
        m.descriptor.mob_kind = 1
        if urn:
            m.mob_id = MobID(urn)
        m.name = name
        m.length = 48
        t = f.create.Track()  # type: ignore[attr-defined]
        t.index = 1
        t.component = f.create.SourceClip(edit_rate=rate, media_kind=kind)  # type: ignore[attr-defined]
        t.component.length = 48
        m.tracks.append(t)
        return m

    def track(f: object, index: int, kind: str, comp: object) -> object:
        t = f.create.Track()  # type: ignore[attr-defined]
        t.index = index
        t.component = comp
        t.filler_proxy = f.create.TrackRef(edit_rate=rate, media_kind=kind)  # type: ignore[attr-defined]
        t.filler_proxy.length = 2147483647
        return t

    def master(f: object) -> tuple[object, list[object]]:
        pic = file_mob(f, "picture", str(files["v_file"]), "Take 1")
        a1 = file_mob(f, "sound", str(files["a1_file"]), "Take 1")
        a2 = file_mob(f, "sound", ids.get("a2_file"), "Take 1")  # its file never copied: offline
        ids["a2_file"] = str(a2.mob_id)  # type: ignore[attr-defined]
        m = f.create.Composition(mob_type="MasterMob")  # type: ignore[attr-defined]
        m.name = "Take 1"
        if files.get("clip"):
            m.mob_id = MobID(str(files["clip"]))
        for i, (src, kind) in enumerate([(pic, "picture"), (a1, "sound"), (a2, "sound")]):
            sc = f.create.SourceClip(edit_rate=rate, media_kind=kind)  # type: ignore[attr-defined]
            sc.length, sc.track_id, sc.start_time = 48, 1, 0
            sc.mob_id = src.mob_id  # type: ignore[attr-defined]
            m.tracks.append(track(f, 1 if kind == "picture" else i, kind, sc))
        m.length = 48
        return m, [pic, a1, a2]

    def plain(f: object, name: str) -> tuple[object, object]:
        """A master clip of one picture track whose file is not there; its ID kept."""
        pic = file_mob(f, "picture", ids.get(name + " file"), name)
        m = f.create.Composition(mob_type="MasterMob")  # type: ignore[attr-defined]
        m.name = name
        if name in ids:
            m.mob_id = MobID(ids[name])
        sc = f.create.SourceClip(edit_rate=rate, media_kind="picture")  # type: ignore[attr-defined]
        sc.length, sc.track_id, sc.start_time = 48, 1, 0
        sc.mob_id = pic.mob_id  # type: ignore[attr-defined]
        m.tracks.append(track(f, 1, "picture", sc))
        m.length = 48
        ids[name], ids[name + " file"] = str(m.mob_id), str(pic.mob_id)  # type: ignore[attr-defined]
        return m, pic

    def subclip(f: object, m: object, name: str = "Take 1.sub") -> object:
        s = f.create.Composition(mob_type="CompositionMob")  # type: ignore[attr-defined]
        s.name = name
        s.usage_code = 2
        sc = f.create.SourceClip(edit_rate=rate, media_kind="picture")  # type: ignore[attr-defined]
        sc.length, sc.track_id, sc.start_time = 18, 1, 30
        sc.mob_id = m.mob_id  # type: ignore[attr-defined]
        s.tracks.append(track(f, 1, "picture", sc))
        s.length = 18
        return s

    # Dailies: the master clip and its subclip shown, the media mobs kept for them.
    os.makedirs(os.path.join(proj, "Dailies"))
    with avb.open() as f:
        m, media = master(f)
        sub = subclip(f, m)
        ids["master"] = str(m.mob_id)  # type: ignore[attr-defined]
        ids["sub"] = str(sub.mob_id)  # type: ignore[attr-defined]
        f.content.add_mob(m)
        f.content.add_mob(sub)
        for x in media:
            f.content.add_mob(x).user_placed = False
        # A subclip of Take 2, whose master clip is shown only in the MX bin.
        m2, pic2 = plain(f, "Take 2")
        sub2 = subclip(f, m2, "Take 2.sub")
        ids["sub2"] = str(sub2.mob_id)  # type: ignore[attr-defined]
        f.content.add_mob(sub2)
        for x in (m2, pic2):
            f.content.add_mob(x).user_placed = False
        f.write(os.path.join(proj, "Dailies", "Day 1.avb"))

    # MX: Take 2 (needed by a dailies subclip) and Take 3 (needed by nothing).
    os.makedirs(os.path.join(proj, "MX"))
    with avb.open() as f:
        for name in ("Take 2", "Take 3"):
            mm, pic = plain(f, name)
            f.content.add_mob(mm)
            f.content.add_mob(pic).user_placed = False
        f.write(os.path.join(proj, "MX", "MX 1.avb"))

    # Cuts: a sequence of a gap of 24, 48 frames from the master clip at 10, 6 from the
    # subclip at 5 (the master's 35 to 41); the clips it cuts from kept, not shown.
    files = dict(files, clip=ids["master"])
    os.makedirs(os.path.join(proj, "Cuts"))
    with avb.open() as f:
        m, media = master(f)
        sub = subclip(f, m)
        sub.mob_id = MobID(ids["sub"])  # type: ignore[attr-defined]
        seq = f.create.Composition(mob_type="CompositionMob")  # type: ignore[attr-defined]
        seq.name = "Reel 1 v1"
        body = f.create.Sequence(edit_rate=rate, media_kind="picture")
        gap = f.create.Filler(edit_rate=rate, media_kind="picture")
        gap.length = 24
        body.components.append(gap)
        for src, start, length in ((m, 10, 48), (sub, 5, 6)):
            c = f.create.SourceClip(edit_rate=rate, media_kind="picture")
            c.track_id, c.start_time, c.length = 1, start, length
            c.mob_id = src.mob_id  # type: ignore[attr-defined]
            body.components.append(c)
        seq.tracks.append(track(f, 1, "picture", body))  # its length: its pieces
        ids["sequence"] = str(seq.mob_id)
        f.content.add_mob(seq)
        for x in [m, sub, *media]:
            f.content.add_mob(x).user_placed = False
        f.write(os.path.join(proj, "Cuts", "Reel 1.avb"))

    # An assistant's copy of the dailies bin, and one thrown away: the same clips.
    for folder in ("Copies", "Trash"):
        os.makedirs(os.path.join(proj, folder))
        shutil.copy(os.path.join(proj, "Dailies", "Day 1.avb"), os.path.join(proj, folder, "Day 1 copy.avb"))

    # An imported graphic: its picture track an essence group of its picture's file and
    # its matte's (an RGBA file of A alone), as Avid makes one. In a project of its own.
    gproj = os.path.join(os.path.dirname(proj), "Graphics Project")
    os.makedirs(os.path.join(gproj, "Graphics"))
    with avb.open() as f:
        fill = file_mob(f, "picture", None, "Title")
        matte = file_mob(f, "picture", None, "Title")
        rgba = f.create.RGBADescriptor()  # type: ignore[attr-defined]
        for k in ("stored_width", "stored_height", "edit_rate", "length", "mob_kind"):
            setattr(rgba, k, getattr(matte.descriptor, k))  # type: ignore[attr-defined]
        rgba.pixel_layout = [{"Code": 65, "Size": 8}, {"Code": 0, "Size": 0}]
        matte.descriptor = rgba  # type: ignore[attr-defined]
        m = f.create.Composition(mob_type="MasterMob")  # type: ignore[attr-defined]
        m.name = "Title"
        group = f.create.EssenceGroup(edit_rate=rate, media_kind="picture")  # type: ignore[attr-defined]
        group.length = 48
        for src in (fill, matte):
            sc = f.create.SourceClip(edit_rate=rate, media_kind="picture")  # type: ignore[attr-defined]
            sc.length, sc.track_id, sc.start_time = 48, 1, 0
            sc.mob_id = src.mob_id  # type: ignore[attr-defined]
            choice = f.create.Track()  # type: ignore[attr-defined]
            choice.component = sc
            group.tracks.append(choice)
        m.tracks.append(track(f, 1, "picture", group))
        m.length = 48
        f.content.add_mob(m)
        for x in (fill, matte):
            f.content.add_mob(x).user_placed = False
        ids["title"], ids["title fill"], ids["title matte"] = str(m.mob_id), str(fill.mob_id), str(matte.mob_id)  # type: ignore[attr-defined]
        f.write(os.path.join(gproj, "Graphics", "Titles.avb"))

    # Avid's automatic backup of a bin: never read.
    os.makedirs(os.path.join(proj, "Attic"))
    shutil.copy(os.path.join(proj, "Cuts", "Reel 1.avb"), os.path.join(proj, "Attic", "Reel 1.avb"))
    open(os.path.join(proj, "Check.avp"), "w", encoding="utf-8").close()
    return ids


def sequences_built(check: Any) -> None:
    """A sequence as the plan has it, built into changes without an engine: each way an
    Avid event becomes an item."""
    from editbrain_avid.convert import Ids, build_sequence
    f24 = 29_400_000  # a frame at 24
    f23 = 29_429_400  # at 24000/1001
    have = {"pic": 101, "snd": 102, "gfx": 103, "a": 104, "b": 105}
    info = {101: {"tracks": ["V1", "A1"], "rate": [24000, 1001], "width": 1920, "height": 1080},
            102: {"tracks": ["A1"], "rate": [24000, 1001]},
            103: {"tracks": ["V1", "V2"], "rate": [24000, 1001], "still": True},
            104: {"tracks": ["V1", "A1"], "rate": [24, 1]}, 105: {"tracks": ["V1", "A1"], "rate": [24, 1]}}
    names = {"pic": "Pic", "snd": "Snd", "gfx": "Title", "a": "Cam A", "b": "Cam B", "gone": "Gone"}
    plan_clips = {"gfx": {"usage": "master clip", "alpha": {"V2": "matte"}},
                  "grp": {"usage": "group angles", "angles": [
                      {"kind": "picture", "track": 1, "clip": "a", "source_track": 1, "offset": 10 * f24},
                      {"kind": "picture", "track": 2, "clip": "b", "source_track": 1, "offset": 0}]}}

    def cut(clip: str, n: int, start: int = 0, track: int = 1, rate: str = "24") -> dict[str, Any]:
        return {"e": "cut", "len": n, "rate": rate, "clip": clip, "track": track, "start": start}

    def gap(n: int) -> dict[str, Any]:
        return {"e": "gap", "len": n, "rate": "24"}

    seq = {"clip_id": "s", "name": "S", "rate": "24", "markers": [{"at": 5, "comment": "look", "colour": "Blue"}], "tracks": [
        {"name": "V1", "kind": "picture", "number": 1, "events": [
            gap(10),
            {"e": "transition", "len": 6, "rate": "24", "effect": "EFF2_BLEND_DISSOLVE", "cutpoint": 0},  # a fade in
            cut("pic", 30, 100),  # a 23.976 picture in 24: frame for frame
            # A dissolve over the cut: it starts 4 back, the cut 2 into it (at 32), and
            # everything after it 4 earlier.
            {"e": "transition", "len": 4, "rate": "24", "effect": "EFF2_BLEND_DISSOLVE", "cutpoint": 2},
            {"e": "group", "len": 20, "rate": "24", "selected": 1,
             "angles": [cut("grp", 20, 50, 1), cut("grp", 20, 50, 2)]},  # angle 2 (Cam B)
            cut("grp", 10, 70, 1),  # a group's angle 1 (Cam A, starting 10 in)
            cut("gone", 8),
        ]},
        {"name": "V2", "kind": "picture", "number": 2, "events": [
            {"e": "effect", "len": 12, "rate": "24", "effect": "EFF2_BLEND_GRAPHIC", "adapter": False, "speed": None,
             "inputs": [{"e": "nested", "len": 12, "rate": "24", "events": [gap(12)]}, cut("gfx", 12, 0, 1)]},
        ]},
        {"name": "A1", "kind": "sound", "number": 1, "events": [
            {"e": "effect", "len": 46, "rate": "24", "effect": "EFF_TIMEWARP.AUDIO_TIME_WARP", "adapter": True, "speed": [1001, 1000],
             "inputs": [{"e": "nested", "len": 47, "rate": "24000/1001", "events": [gap(0), cut("snd", 47, 177, 1, "24000/1001"), gap(0)]}]},
            {"e": "effect", "len": 24, "rate": "24", "effect": "Audio Pan Volume", "level": 1 << 28, "pan": 0, "speed": None, "adapter": False,
             "inputs": [cut("pic", 24, 0, 1), {"e": "keys", "len": 24, "rate": "24", "points": [[0, 1, 1 << 29], [12, 1, 1 << 28]]}]},
            {"e": "transition", "len": 4, "rate": "24", "effect": "BLEND_AUDIO_DISSOLVE", "cutpoint": 2},  # out to nothing
            gap(20),
        ]},
    ]}
    sid, b = build_sequence(seq, Ids([]), have, info, names, plan_clips)
    items: dict[str, list[dict[str, Any]]] = {}
    tracks = {c["AddTrack"]["track"]["id"]: c["AddTrack"]["track"]["name"] for c in b.changes if "AddTrack" in c}
    for c in b.changes:
        if "AddItem" in c:
            items.setdefault(tracks[c["AddItem"]["track"]], []).append(c["AddItem"]["item"])
    v1 = [(i["start"] // f24, i["dur"] // f24, i["source"]["Clip"]["clip"], i["source_in"], i["props"].get("editbrain.speed")) for i in items.get("V1", [])]
    check(v1[:1] == [(4, 28, 101, 100 * f23, {"rate": [1001, 1000]})],
          f"a 23.976 picture in 24 plays frame for frame from its frame 100, faded in from nothing, to the cut of the dissolve after it ({v1[:1]})")
    check(v1[1:3] == [(32, 18, 105, 52 * f24, None), (50, 10, 104, 60 * f24, None)],
          f"group cuts play the angle cut in: Cam B from the dissolve's cut, then Cam A from where it starts in the group ({v1[1:3]})")
    trans = sorted((tracks[t], at // f24, n, k, al) for t, at, n, k, al in b.transitions)
    check(trans == [("A1", 70, 4, "dissolve", "centre"), ("V1", 4, 6, "dissolve", "start"), ("V1", 32, 4, "dissolve", "centre")],
          f"transitions: a fade in at the item's start, a dissolve at the cut, a sound fade out at its item's end ({trans})")
    marks = [(at // f24, colour, name) for at, colour, name, _ in b.markers]
    check((60, "red", "Missing: Gone") in marks and (5, "blue", "look") in marks,
          f"a clip not brought in leaves a red marker; a locator its own, in its color ({marks})")
    v2 = items.get("V2", [])
    check(len(v2) == 1 and v2[0]["props"].get("editbrain.off") is True and v2[0]["props"].get("editbrain.speed") is None,
          "a graphic waiting for its matte is in its place, turned off, and a still is never sped")
    info[103]["alpha"] = True
    _, b2 = build_sequence(seq, Ids([]), have, info, names, plan_clips)
    v2b = [c["AddItem"]["item"] for c in b2.changes if "AddItem" in c and c["AddItem"]["item"]["source"]["Clip"]["clip"] == 103]
    check(len(v2b) == 1 and "editbrain.off" not in v2b[0]["props"] and not any("Graphic" in m[2] for m in b2.markers),
          "a graphic given its matte as alpha plays, keyed over the picture, unmarked")
    # A thin-raster picture (1440 wide, shown as 1920) and its full-raster matte, joined.
    from editbrain_avid.convert import Result, _join_mattes
    with tempfile.TemporaryDirectory() as jd:
        thin, full = os.path.join(jd, "fill.mov"), os.path.join(jd, "matte.mov")
        for size, to in (("1440x1080", thin), ("1920x1080", full)):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=white:s={size}:r=24", "-frames:v", "1",
                            "-pix_fmt", "yuv422p10le", "-c:v", "prores_ks", to], check=True)
        jres = Result()
        made = _join_mattes({"media": [{"file_id": "f", "source": thin}, {"file_id": "m", "source": full}],
                             "clips": [{"clip_id": "g", "tracks": ["V2"], "media": ["f"], "alpha": {"V2": "m"}}]}, jd, jres, lambda _t: None)
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,pix_fmt",
                                "-of", "csv=p=0", *made.values()], capture_output=True, text=True).stdout.strip() if made else ""
        check(len(made) == 1 and probe.startswith("1920,1080,yuva") and not jres.failed,
              f"a picture stored narrower than its matte is joined to it at the matte's size ({probe!r}, {jres.failed})")
    # A graphic made by an earlier run without its matte: given it by a later one, and
    # turned on where it was cut in, its markers gone.
    from editbrain_avid.convert import _matte_late, _turn_on
    g = {"clip_id": "g", "tracks": ["V1", "V2"], "media": ["f", "f"], "alpha": {"V2": "m"}}
    before = {"editbrain.tracks": [{"name": "V1", "media": "lib#1", "channel": 0, "offset": 0}, {"name": "V2", "media": "lib#1", "channel": 0, "offset": 0}]}
    given = _matte_late(g, 7, before, {"joined:f+m": "lib#9"})
    check([c["SetProp"]["key"] for c in given] == ["editbrain.tracks", "editbrain.alpha"]
          and all(t["media"] == "lib#9" for t in given[0]["SetProp"]["value"]) and given[1]["SetProp"]["value"] == "premultiplied",
          f"a graphic there already is given the file its matte is joined in ({given})")
    check(_matte_late(g, 7, {**before, "editbrain.alpha": "premultiplied"}, {"joined:f+m": "lib#9"}) == [] and _matte_late(g, 7, before, {}) == [],
          "one that has it, or whose matte is not joined, is left as it is")

    class Stub:
        def __init__(self) -> None:
            self.did: list[Any] = []

        def set_property(self, target: int, key: str, value: Any = None, remove: bool = False) -> None:
            self.did.append(("prop", target, key, remove))

        def markers(self, sequence: int = 0, clip: int = 0) -> dict[str, Any]:
            return {"markers": [{"id": 31, "at": 480, "name": "Avid: graphic Title", "note": "V2: turned off: its matte couldn't be joined to it"},
                                {"id": 32, "at": 480, "name": "Avid: Matte Key", "note": "V2: not carried over yet"},
                                {"id": 33, "at": 480, "name": "Avid: Resize", "note": "V2: left out"},
                                {"id": 34, "at": 960, "name": "Avid: graphic Other", "note": "V2: turned off"},
                                {"id": 35, "at": 480, "name": "A note of the editor's about the matte", "note": ""}]}

        def remove_annotation(self, id: int, label: str = "") -> None:
            self.did.append(("unmark", id))

    stub, lres = Stub(), Result()
    _turn_on(stub, [7], {7: [(50, 61, 480)], 8: [(50, 62, 960)]}, lres)
    check(stub.did == [("prop", 61, "editbrain.off", True), ("unmark", 31), ("unmark", 32)] and lres.graphics_on == 1,
          f"where it was cut in off, it is turned on and the two markers saying why are gone, no other ({stub.did})")
    a1 = items.get("A1", [])
    check(len(a1) == 2 and a1[0]["props"].get("editbrain.speed") == {"rate": [1001, 1000], "sound": "varispeed"}
          and a1[0]["source_in"] == 177 * f23 and a1[0]["dur"] == 46 * f24,
          f"Avid's mixed-rate adapter: the sound varispeed at 1001/1000 from its own frame 177 ({a1[:1]})")
    keys = a1[1]["props"].get("editbrain.keys", {}).get("level") if len(a1) > 1 else None
    check(a1[1]["props"].get("editbrain.pan") == -1.0 and keys == [{"at": 0, "v": -6.02}, {"at": 12 * f24, "v": -12.04}]
          and "editbrain.gain" not in a1[1]["props"],
          f"Audio Pan Volume: panned left, its level (half) times its rubber band as level keys in dB in the clip's time ({a1[1:]})")


def converted(socket: str, root: str, work: str, proj: str, media: str, ids: dict[str, str],
              cli: Any, check: Any) -> None:
    """The cuts bin's plan made into an editbrain project, twice."""
    from editbrain_avid.convert import connect
    e = connect(socket)
    lib = os.path.join(root, "converted media")
    os.makedirs(lib, exist_ok=True)
    e.set_media_location("avid-check", lib)
    try:
        project = os.path.join(root, "Converted.ebproj")
        plan = os.path.join(work, "plan-Check_Project-Reel_1.json")
        rc = cli(["--work", work, "convert", plan, "--project", os.path.join(proj, "x.ebproj"), "--socket", socket])
        check(rc == 2, "a project inside the Avid project is refused")
        rc = cli(["--work", work, "convert", plan, "--project", project, "--socket", socket, "--location", "avid-check"])
        objs = e.objects()
        by_avid = {o["props"].get("avid.clip_id"): o for o in objs if o["props"].get("avid.clip_id")}
        names = {o["id"]: o["props"].get("editbrain.name") for o in objs}
        clips = {c["id"]: c for c in e.clips()}
        take1 = by_avid.get(ids["master"])
        t1 = clips.get(take1["id"]) if take1 else None
        check(rc == 0 and t1 is not None and t1.get("tracks") == ["V1", "A1"] and t1.get("online")
              and [x["track"] for x in take1["props"].get("avid.offline", [])] == ["A2"],  # type: ignore[index]
              f"Take 1 is a clip of its picture and sound, its missing A2 kept aside to relink ({t1})")
        sub = by_avid.get(ids["sub"])
        check(sub is not None and sub["props"].get("editbrain.subclip_of") == (take1 or {}).get("id")
              and sub["props"].get("editbrain.range") == [30 * 29_400_000, 18 * 29_400_000],
              f"Take 1.sub plays Take 1 from frame 30 for 18 frames ({sub and sub['props'].get('editbrain.range')})")
        bins = {o["props"]["editbrain.name"]: o["props"] for o in objs if o["kind"] == "editbrain.bin"}
        day = bins.get("Day 1", {})
        check(names.get(day.get("editbrain.parent")) == "Dailies"
              and [names.get(i) for i in day.get("editbrain.contents", [])] == ["Take 1", "Take 1.sub", "Take 2.sub"],
              f"the dailies bin, in its folder, holds its clips in Avid's order ({day})")
        check([names.get(i) for i in bins.get("MX 1", {}).get("editbrain.contents", [])] == ["Take 2"],
              "the MX bin holds only Take 2, brought in for the dailies' subclip")
        seqs = [q for q in e.project()["sequences"] if q["name"] == "Reel 1 v1"]
        f = 29_400_000
        got = []
        if seqs:
            for t in e.timeline(seqs[0]["id"])["tracks"]:
                got += [(i["start"] // f, i["dur"] // f, names.get(i["source"].get("Clip", {}).get("clip")), i["source_in"] // f)
                        for i in t["items"]]
        check(got == [(24, 48, "Take 1", 10), (72, 6, "Take 1.sub", 5)],
              f"the sequence: after 24 frames of gap, 48 of Take 1 from its frame 10, then 6 of the subclip from its 5 ({got})")
        check(bool(seqs) and bins.get("Reel 1", {}).get("editbrain.contents") == [seqs[0]["id"]], "the cuts bin holds the sequence")
        from editbrain_avid.convert import load_plan, narrow
        one = narrow(load_plan(plan), ["Reel 1 v1"])
        check(sorted(c["name"] for c in one["clips"]) == ["Take 1", "Take 1.sub"] and len(one["media"]) == 2
              and sorted(b["path"] for b in one["bins"]) == ["Copies/Day 1 copy.avb", "Cuts/Reel 1.avb", "Dailies/Day 1.avb"],
              f"one sequence alone needs only the clips it cuts from, their media and the bins holding them ({one['bins']})")
        n = len(objs)
        import contextlib
        import io
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            rc = cli(["--json", "--work", work, "convert", plan, "--project", project, "--socket", socket, "--location", "avid-check"])
        check(rc == 0 and len(e.objects()) == n and len(e.project()["sequences"]) == 1,
              f"converting again makes nothing twice ({n} objects, then {len(e.objects())})")
        events = [json.loads(line) for line in said.getvalue().splitlines() if line.startswith("{")]
        order = [k for ev in events for k in ("media", "stage", "done") if k in ev]
        stages = [ev["stage"][0] for ev in events if "stage" in ev]
        check(order[:1] == ["media"] and order[-1:] == ["done"] and stages == ["clips", "sequences", "bins"]
              and [ev["stage"] for ev in events if "stage" in ev][1] == ["sequences", 0, 1],
              f"for the shell, the conversion says how far it is: the media, then clips, each sequence, bins ({order}, {stages})")
        e.close_project()
    finally:
        e.set_media_location("avid-check", "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--socket", help="an engine to convert into (the suite's); without it the conversion isn't checked")
    a = ap.parse_args()
    in_venv()
    sys.path.insert(0, HERE)
    from editbrain_avid.index import MediaIndex
    from editbrain_avid.model import Cut, Gap, Usage
    from editbrain_avid.mxf import MediaFile, read_mxf
    from editbrain_avid.plan import choose_copy, make_plan
    from editbrain_avid.project import read_project
    from editbrain_avid.related import BinIndex, select
    from editbrain_avid.survey import report, survey
    from editbrain_avid.types import EditRate, FileId, Kind, Units
    from editbrain_avid.__main__ import main as cli

    # Strict types.
    r = subprocess.run([sys.executable, "-m", "mypy", "--strict", "--no-incremental", "editbrain_avid"],
                       cwd=HERE, capture_output=True, text=True)
    check(r.returncode == 0, "mypy --strict passes over the converter" + ("" if r.returncode == 0 else ":\n" + r.stdout[-2000:]))

    check(EditRate.of(23.976) == EditRate(Fraction(24000, 1001)), "Avid's 23.976 is 24000/1001")
    check(EditRate.of(29.97) == EditRate(Fraction(30000, 1001)), "29.97 is 30000/1001")
    check(EditRate.of("48000/1").seconds(Units(96000)) == 2, "96000 samples at 48000/1 are 2 s")
    check(EditRate.of(24).units(Fraction(5, 2)) == 60, "2.5 s at 24 are 60 frames")

    root = a.dir or tempfile.mkdtemp(prefix="avid_check.")
    if os.path.exists(root):
        set_writable([root], True)
        shutil.rmtree(root)
    proj, media, work = (os.path.join(root, n) for n in ("Check Project", "Avid MediaFiles", "work"))
    os.makedirs(os.path.join(media, "MXF", "1"))
    v = os.path.join(media, "MXF", "1", "Take 1.mxf")
    a1 = os.path.join(media, "MXF", "1", "Take 1_A01.mxf")
    a9 = os.path.join(media, "MXF", "1", "Other_A01.mxf")
    mxf(v, ["-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=24", "-t", "2", "-c:v", "dnxhd", "-b:v", "36M", "-pix_fmt", "yuv422p"])
    mxf(a1, ["-f", "lavfi", "-i", "sine=r=48000", "-t", "2", "-c:a", "pcm_s24le"])
    mxf(a9, ["-f", "lavfi", "-i", "sine=r=48000", "-t", "1", "-c:a", "pcm_s24le"])
    # Take 1's second sound file, its header overwritten with zeros (as found on a feature project).
    damaged_a2 = os.path.join(media, "MXF", "1", "Take 1_A02.mxf")
    with open(a9, "rb") as f:
        body = bytearray(f.read())
    body[:65536] = bytes(65536)
    with open(damaged_a2, "wb") as f:
        f.write(body)
    # Not media: the NAS's snapshot copy of the same files, which must not be read.
    snap = os.path.join(media, "@Recently-Snapshot", "GMT-05_2026-11-01")
    os.makedirs(snap)
    shutil.copy(v, snap)

    st = os.stat(v)
    mv = read_mxf(v, st.st_size, st.st_mtime_ns)
    st = os.stat(a1)
    ma = read_mxf(a1, st.st_size, st.st_mtime_ns)
    check(mv.error is None and mv.kind is Kind.PICTURE and mv.width == 1920 and mv.length == 48
          and mv.codec.startswith("DNx") and mv.rate == EditRate.of(24),
          f"the picture MXF reads as DNx 1920x1080, 48 frames at 24 ({mv.codec}, {mv.length})")
    check(ma.error is None and ma.kind is Kind.SOUND and ma.channels == 1 and ma.length == 96000
          and ma.rate == EditRate.of(48000), f"the sound MXF reads as one channel, 96000 samples at 48 kHz")
    check(bool(mv.file_id) and mv.file_id != mv.clip_id, "an MXF names its media (file package) and its clip apart")

    ids = make_bins(proj, {"v_file": mv.file_id, "a1_file": ma.file_id})

    # Read only from here: the project and media can't be written, and are compared after.
    set_writable([proj, media], False)
    before = tree_state(proj, media)
    try:
        p = read_project(proj)
        names = sorted(b.path for b in p.bins)
        check(names == ["Copies/Day 1 copy.avb", "Cuts/Reel 1.avb", "Dailies/Day 1.avb", "MX/MX 1.avb", "Trash/Day 1 copy.avb"],
              f"the five bins read and not the Attic's ({names})")
        check(all(b.error is None for b in p.bins), "no bin failed: " + "; ".join(str(b.error) for b in p.bins if b.error))
        day = next(b for b in p.bins if b.path.startswith("Dailies"))
        p.bins = [b for b in p.bins if not b.path.startswith(("Copies", "Trash"))]  # the rest as before
        shown = sorted((c.name, c.usage) for c in day.clips.values() if c.shown)
        check(shown == [("Take 1", Usage.MASTER), ("Take 1.sub", Usage.SUBCLIP), ("Take 2.sub", Usage.SUBCLIP)],
              f"the dailies show the master clip and two subclips ({shown})")
        mc = day.clips[ids["master"]]  # type: ignore[index]
        check([(t.kind, t.media) for t in mc.tracks] == [(Kind.PICTURE, mv.file_id), (Kind.SOUND, ma.file_id), (Kind.SOUND, ids["a2_file"])],
              "the master clip plays the picture file and two sound files")
        sc = day.clips[ids["sub"]]  # type: ignore[index]
        check(sc.tracks[0].source == ids["master"] and sc.tracks[0].start == 30, "the subclip is of the master clip from frame 30")
        check(set(day.media) == {mv.file_id, ma.file_id, ids["a2_file"], ids["Take 2 file"]}, "the bin's media: the four files")
        cuts = next(b for b in p.bins if b.path.startswith("Cuts"))
        seq = cuts.sequences[ids["sequence"]]  # type: ignore[index]
        ev = seq.tracks[0].events
        check(seq.shown and seq.length == 78 and seq.rate == EditRate.of(24) and len(seq.tracks) == 1,
              f"the sequence: 78 frames at 24, one picture track ({seq.length}, {seq.rate})")
        r24 = EditRate.of(24)
        check(ev == (Gap(Units(24), r24), Cut(Units(48), ids["master"], 1, Units(10), r24), Cut(Units(6), ids["sub"], 1, Units(5), r24)),  # type: ignore[arg-type]
              "its events: a gap of 24, 48 frames of the master clip at 10, 6 of the subclip at 5")

        idx = MediaIndex.load(os.path.join(work, "media-index.json"))
        read, kept = idx.scan([media])
        check(read == 4 and kept == 0 and len(idx.files) == 4, f"the index reads the four MXFs, not the snapshot's ({read} read, {len(idx.files)} kept)")
        check((idx.files[damaged_a2].error or "").startswith("damaged: the header is zeros"),
              f"a file whose header is zeros is damaged ({idx.files[damaged_a2].error})")
        # Zeroed only at the start (as one real B camera file was), the rest of
        # the header still says whose the file is.
        z = os.path.join(work, "zeroed start.mxf")
        with open(a9, "rb") as f:
            zb = bytearray(f.read())
        zb[:16] = bytes(16)
        with open(z, "wb") as f:
            f.write(zb)
        zm = read_mxf(z, len(zb), 0)
        check((zm.error or "").startswith("damaged") and zm.file_id is not None and zm.file_id == idx.files[a9].file_id,
              f"a damaged file that still says whose it is keeps its IDs with the error ({zm.error})")
        # An index made before damaged files were told apart (version 1, the damaged file
        # held as good): its files' first bytes are looked at once.
        v1 = os.path.join(work, "v1-index.json")
        with open(idx.path, encoding="utf-8") as f:
            old_data = json.load(f)
        old_data["version"] = 1
        for d in old_data["files"]:
            d["error"] = None
        with open(v1, "w", encoding="utf-8") as f:
            json.dump(old_data, f)
        i1 = MediaIndex.load(v1)
        i1.refresh([v])
        check(i1.unchecked == {a1, a9, damaged_a2} and MediaIndex.load(v1).unchecked == {a1, a9, damaged_a2},
              "a plan looks only at the files it needs; the others are kept to look at")
        i1 = MediaIndex.load(v1)
        check(len(i1.unchecked) == 3 and i1.check_heads() == 1 and (i1.files[damaged_a2].error or "").startswith("damaged")
              and not MediaIndex.load(v1).unchecked, "an index made before is looked over once and finds the damaged file")
        idx2 = MediaIndex.load(os.path.join(work, "media-index.json"))
        read, kept = idx2.scan([media])
        check(read == 1 and kept == 3, f"a rescan reads nothing unchanged but the damaged file ({read} read, {kept} kept)")
        check(idx2.files[v] == idx.files[v], "the index keeps a file's record as read")
        check(idx2.unsearched([media, work]) == [work] and os.path.abspath(media) in MediaIndex.load(idx2.path).searched,
              "the index keeps when each root was searched for new files")
        # Checking only the files needed: a copy outside the read-only media, changed, then gone.
        extra = os.path.join(work, "extra")
        os.makedirs(extra)
        x = os.path.join(extra, "x.mxf")
        shutil.copyfile(v, x)
        ix = MediaIndex(os.path.join(work, "extra-index.json"))
        ix.scan([extra])
        check(ix.refresh([x]) == (1, 0), "a file needed and unchanged is not read again")
        os.utime(x, ns=(1_000_000_000, 1_000_000_000))
        check(ix.refresh([x]) == (1, 1) and ix.files[x].mtime_ns == 1_000_000_000 and ix.files[x].file_id == idx.files[v].file_id,
              "a file needed and changed is read again")
        os.remove(x)
        check(ix.refresh([x]) == (1, 1) and x not in ix.files and x not in MediaIndex.load(ix.path).files,
              "a file needed and gone is dropped from the index")

        sv = survey(p, idx2, handles_s=Fraction(1))
        check(set(sv.found) == {mv.file_id, ma.file_id} and set(sv.offline) == {ids["a2_file"], ids["Take 2 file"], ids["Take 3 file"]},
              f"the survey finds two files and three missing ({len(sv.found)} found, {len(sv.offline)} missing)")
        # 48 frames at 10 and 6 at the master's 35: 10/24-1 s to 58/24+1 s and 35/24-1 to
        # 41/24+1 overlap: one span from 0 (not before the file's start) to 58/24+1.
        want = Fraction(58, 24) + 1
        got = sv.used_s.get(FileId(mv.file_id or ""))
        check(got == want, f"what the cuts use of the picture: {float(want):.4f} s, the spans merged with handles ({got})")
        text = report(sv)
        check("| Reel 1 v1 | Cuts/Reel 1.avb | 0:00:03 | 24 |" in text and "### Not found (3)" in text,
              "the report lists the sequence and the missing file")

        # Bringing in a bin: the cuts bin chosen.
        bix = BinIndex.load(os.path.join(work, "bin-index.json"), proj)
        read, kept = bix.scan(workers=2)
        check(read == 5 and kept == 0, f"the bin index reads the five bins, not the Attic's ({read} read)")
        read, kept = BinIndex.load(os.path.join(work, "bin-index.json"), proj).scan(workers=2)
        check(read == 0 and kept == 5, f"a rescan of the bin index reads nothing unchanged ({read} read, {kept} kept)")
        sel = select(bix, ["Cuts/Reel 1.avb"])
        check(sorted(sel.related) == ["Copies/Day 1 copy.avb", "Dailies/Day 1.avb"],
              f"a copy showing the same clips comes in whole too; the Trash's never ({sorted(sel.related)})")
        sel = select(bix, ["Cuts/Reel 1.avb"], ("Copies",))
        check(sel.whole() == ["Cuts/Reel 1.avb", "Dailies/Day 1.avb"] and sel.related == {"Dailies/Day 1.avb": 2},
              f"with copies held back, only the dailies bin comes in whole: it shows the two clips the cut uses ({sel.related})")
        check(sel.partial == {"MX/MX 1.avb": {ids["Take 2"]}} and not sel.homeless,
              f"Take 2 comes in alone from MX, for the dailies' subclip of it; Take 3 does not ({sel.partial})")
        ps = read_project(proj, names=sel.whole(), partial=sel.partial)
        mx = next(b for b in ps.bins if b.path.startswith("MX"))
        check(mx.partial and set(mx.clips) == {ids["Take 2"]}, "the MX bin is read for Take 2 only")
        text = report(survey(ps), selection=sel)
        check("| Dailies/Day 1.avb | 2 |" in text and "| MX/MX 1.avb | 1 |" in text and "MX/MX 1.avb (only clips needed) | 1 |" in text,
              "the report says which bins came in whole and which for some clips")
        # A clip the cut uses shown only in a held-back bin is still brought in, alone.
        sel2 = select(bix, ["Cuts/Reel 1.avb"], ("Copies", "Dailies"))
        alone = [cs for b, cs in sel2.partial.items() if b in ("Dailies/Day 1.avb", "Copies/Day 1 copy.avb")]
        check(not sel2.related and len(alone) == 1 and {ids["master"], ids["sub"]} <= alone[0],
              f"the dailies held back too: the cut's two clips still come in, alone ({sel2.partial})")
        # Avid's mixed-rate adapter: an audio time warp it put in itself.
        from editbrain_avid.bins import _event
        from editbrain_avid.survey import carries

        class MotionEffect:
            effect_id = "EFF_TIMEWARP.AUDIO_TIME_WARP"
            speed_ratio = [1001, 1000]
            attributes = {"_MIXMATCH_MOTIONADAPTER": 2}
            length = 46
            tracks: list[object] = []
        ev2 = _event(MotionEffect(), 0)
        check(getattr(ev2, "adapter", False) and getattr(ev2, "speed", None) == Fraction(1001, 1000)
              and carries(ev2.effect + " (mixed-rate adapter)").startswith("carries over")  # type: ignore[union-attr]
              and carries(ev2.effect).startswith("speed change"),  # type: ignore[union-attr]
              "Avid's audio time warp for a clip of another rate is told from one the editor set, its speed 1001/1000")

        # An imported graphic: its picture and its matte.
        gp = read_project(os.path.join(os.path.dirname(proj), "Graphics Project"))
        title = gp.bins[0].clips.get(ids["title"])  # type: ignore[call-overload]
        tt = title.tracks[0] if title is not None and title.tracks else None
        check(tt is not None and tt.media == ids["title fill"] and tt.alpha == ids["title matte"],
              f"a graphic's picture track gives its picture's file and its matte's ({tt})")
        gplan = make_plan(gp, idx2, [media])
        ge = next((c for c in gplan.clips if c["name"] == "Title"), {})
        check(ge.get("media") == [ids["title fill"]] and ge.get("alpha") == {"V1": ids["title matte"]}
              and sorted(m["file_id"] for m in gplan.missing) == sorted([ids["title fill"], ids["title matte"]]),
              "the plan gives the graphic's matte by track, and needs its file as it does the picture's")

        # The plan for the cuts bin brought in.
        plan = make_plan(ps, idx2, [media], sel)
        by_name = {c["name"]: c for c in plan.clips}
        check(sorted(by_name) == ["Take 1", "Take 1.sub", "Take 2", "Take 2.sub"],
              f"the plan's clips: Take 1 and both subclips, and Take 2 for its subclip ({sorted(by_name)})")
        check(by_name["Take 1"]["media"] == [mv.file_id, ma.file_id, ids["a2_file"]] and by_name["Take 1"]["tracks"] == ["V1", "A1", "A2"],
              "Take 1's media in order: picture, then sound by track")
        check(by_name["Take 1.sub"]["source"] == ids["master"] and by_name["Take 1.sub"]["start"] == 30,
              "the subclip: of Take 1 from frame 30")
        check(by_name["Take 2"]["bin"] == "MX/MX 1.avb" and by_name["Take 1"]["bin"] == "Dailies/Day 1.avb",
              "each clip goes in the bin that shows it")
        check([m["file_id"] for m in plan.media] == [mv.file_id, ma.file_id] or sorted(m["file_id"] for m in plan.media) == sorted([mv.file_id, ma.file_id]),
              "the plan copies the two files found")
        check(sorted(m["file_id"] for m in plan.missing) == sorted([ids["a2_file"], ids["Take 2 file"]]),
              "and lists the two missing: Take 1's A2, Take 2's picture (not Take 3's, not brought in)")
        dm = {m["clip"]: m["damaged"] for m in plan.missing}
        check(dm.get("Take 1") == [damaged_a2] and dm.get("Take 2") == [],
              f"Take 1's missing file names the damaged one that may be it ({dm})")
        check([(b["path"], b["whole"]) for b in plan.bins] == [("Cuts/Reel 1.avb", True), ("Dailies/Day 1.avb", True), ("MX/MX 1.avb", False)],
              "its bins: the cuts and dailies whole, MX for some clips")
        check([q["name"] for q in plan.sequences] == ["Reel 1 v1"], "its one sequence")
        a_copy = MediaFile(path=os.path.join(media, "MXF", "1", "x.mxf"), size=1, mtime_ns=2)
        b_copy = MediaFile(path="/elsewhere/x.mxf", size=1, mtime_ns=9)
        c_copy = MediaFile(path=os.path.join(media, "MXF", "1", "y.mxf"), size=1, mtime_ns=5)
        check(choose_copy([b_copy, a_copy, c_copy], [media]) == c_copy,
              "a file found twice comes from the first search root, then the newest")
        rc = cli(["--work", work, "plan", proj, "--bin", "Reel 1", "--media", media])
        check(rc == 0 and os.path.exists(os.path.join(work, "plan-Check_Project-Reel_1.json"))
              and os.path.exists(os.path.join(work, "plan-Check_Project-Reel_1.md")), "the command writes the plan and its summary in the work folder")
        with open(os.path.join(work, "plan-Check_Project-Reel_1.md"), encoding="utf-8") as f:
            md = f.read()
        check("last searched for new files on 20" in md, "the plan says when the media folders were last searched for new files")
        check("used where they are, nothing copied" in md and "1. Copy" not in md, "the plan says the media is used where it is, not copied")
        rc = cli(["--work", work, "survey", proj, "--bin", "Reel 1", "--not-whole", "Copies"])
        check(rc == 0 and os.path.exists(os.path.join(work, "survey-Check_Project-Reel_1.md")), "the command brings in a bin by its name")

        # The command, with its guard: no work folder inside the project or media.
        rc = cli(["--work", os.path.join(proj, "work"), "survey", proj])
        check(rc == 2, "a work folder inside the Avid project is refused")
        rc = cli(["--work", os.path.join(media, "MXF", "w"), "survey", proj, "--media", media])
        check(rc == 2, "a work folder inside the media is refused")
        out = os.path.join(work, "survey.md")
        rc = cli(["--work", work, "survey", proj, "--media", media, "--out", out])
        check(rc == 0 and os.path.exists(out), "the command writes the survey in the work folder")
        rc = cli(["--work", work, "survey", proj, "--only", "Dailies"])
        check(rc == 0, "a survey of only some bins (a bin folder) runs")

        sequences_built(check)
        if a.socket:
            converted(a.socket, root, work, proj, media, ids, cli, check)
        else:
            print("skip the conversion: no --socket (an engine to convert into)")
    finally:
        after = tree_state(proj, media)
        set_writable([proj, media], True)
    check(after == before, "the project and media are byte for byte and time for time as they were")

    # Ingest uses Avid's DNx where it is (docs/media-spec.md): the check's DNxHD MXF is
    # not copied; an H.264 proxy comes out DNxHR LB, not HQ.
    ingest = os.path.join(os.path.dirname(HERE), "target", "release", "editbrain-ingest" + (".exe" if os.name == "nt" else ""))
    if not os.path.exists(ingest):
        check(False, f"editbrain-ingest is built ({ingest})")
    else:
        lib = os.path.join(root, "ingest-lib")
        os.makedirs(lib, exist_ok=True)
        proxy = os.path.join(root, "proxy.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=24", "-t", "2",
                        "-c:v", "libx264", "-b:v", "800k", "-pix_fmt", "yuv420p", proxy], check=True)
        subprocess.run([ingest, "--library", lib, "add", v, proxy], check=True, capture_output=True)
        subprocess.run([ingest, "--library", lib, "run", "--workers", "2"], check=True, capture_output=True, timeout=600)
        made = {}
        for dirpath, _, names in os.walk(lib):
            for n in names:
                if n.endswith((".mov", ".mxf")):
                    q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=profile",
                                        "-of", "csv=p=0", os.path.join(dirpath, n)], capture_output=True, text=True).stdout.strip().splitlines()[0]
                    made[n] = (q, os.path.getsize(os.path.join(dirpath, n)))
        import sqlite3
        db = sqlite3.connect(os.path.join(lib, "catalog.db"))
        try:
            kept = db.execute("SELECT path, in_place, profile FROM media WHERE source = ?", (v,)).fetchall()
        finally:
            db.close()
        dnx = [x for n, x in made.items() if "Take 1" in n]
        h264 = [x for n, x in made.items() if "proxy" in n]
        # Kept by a media location's name and the rest, never this machine's whole path.
        # (The tool by itself keeps the path it is given unless a media location covers
        # the file; the engine gives it a location when it opens the library.)
        # The location may be the file's own folder or one above it (a whole drive's).
        there = [p == v or (p.startswith("@") and v.replace(os.sep, "/").endswith("/" + p.split("/", 1)[1])) for p, _, _ in kept]
        check(not dnx and len(kept) == 1 and kept[0][1] == 1 and there[0] and kept[0][2] == "DNXHD",
              f"ingest uses Avid's DNxHD where it is: nothing copied, the catalog pointing at the MXF ({kept}; copies {dnx})")
        check(len(h264) == 1 and h264[0][0] == "DNXHR LB", f"an H.264 proxy is ingested as DNxHR LB, not bigger ({h264})")

    print("FAIL" if failures else "PASS", f"avid_check: {len(failures)} failed" if failures else "avid_check")
    if not a.dir:
        shutil.rmtree(root, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
