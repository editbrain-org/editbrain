"""Moving media into another library, done properly: Move to library on the Project media tab,
and Take in for files someone put in a library's folder by hand.
The engine (MoveMedia) takes each file with its proxies, waveform, thumbnails and
transcript into the library under a new media id, relinks every project found using it,
and leaves a note in the old library so a project not found now is relinked as it opens.
This asks where to, shows what would happen and asks first."""

import os

from editbrain import text as TX
from . import deletes as D
from . import project_media as PM
from .actions import action
from .ingest_again import own_library


@action("media.move_to_library", "Move media to another library…")
def move_to_library(ctx, keys=None, library=None, sure=False):
    """The files chosen on the Project media tab (or `keys`) into another library (or `library`):
    asked which, the open project's own first; then what moves and which projects are
    relinked, asked before anything is done (sure: no question). All or nothing."""
    keys = keys or D.chosen_media(ctx)
    e = ctx.engine
    if library is None:
        rows = [l for l in e.libraries() if l.get("online", True)]
        whole_of = {l["id"]: l.get("library") or l["id"] for l in rows}
        here = {whole_of.get(k.rpartition("#")[0]) for k in keys}  # where they are now
        wholes = {}
        for l in rows:
            if whole_of[l["id"]] not in here:
                wholes.setdefault(whole_of[l["id"]], os.path.basename(l["path"].rstrip("/")))
        if not wholes:
            raise RuntimeError(TX.tr("there is no other library to move them into"))
        own = own_library(e)
        names = sorted(wholes.items(), key=lambda kv: (kv[0] != own, kv[1].lower()))
        label = [TX.tr("{name} (the open project's)", name=n) if w == own else n for w, n in names]
        got = ctx.shell.pick(TX.tr("Move to library"), TX.tr("Move the chosen files into:"), label)
        if got is None:
            return None
        library = names[label.index(got)][0]
    plan = e.move_media(keys, library, dry_run=True)
    if plan["refused"]:
        raise RuntimeError("; ".join(plan["refused"]))
    n = len(plan["moved"])
    text = TX.trn("Move {n} file into that library, with their proxies, waveforms, thumbnails and transcripts?",
                  "Move {n} files into that library, with their proxies, waveforms, thumbnails and transcripts?", n)
    if plan["projects"]:
        text += "\n\n" + TX.tr("Relinked to play from there:") + "\n" + "\n".join(relinked(p) for p in plan["projects"])
    text += "\n\n" + TX.tr("A project not found now is relinked when it next opens.")
    if not sure and ctx.shell.ask(text, {"move": TX.tr("Move")}) != "move":
        return None
    done = e.move_media(keys, library)
    ctx.shell.say(TX.trn("{n} file moved", "{n} files moved", n) + "; " + TX.trn("{n} project relinked", "{n} projects relinked", len(done["projects"])))
    PM.refresh(ctx.shell)
    return done


def relinked(p):
    """A project a move relinks, as a line of the question."""
    return TX.tr("{name} (open: one undo step)", name=p["name"]) if p["open"] else p["name"]


def outside_text(out):
    """What a library uses where it is, for a notice: how many files and where they are."""
    n = out["files"]
    places = sorted(out["places"], key=lambda p: -p["files"])
    where = ", ".join(f"{p['folder']} ({p['files']})" for p in places[:3])
    if len(places) > 3:
        where = TX.trn("{where} and {n} more folder", "{where} and {n} more folders", len(places) - 3, where=where)
    return TX.trn("{n} file of this library is used where it is, not in its folder: {where}. A copy of the library's folder does not hold it.",
                  "{n} files of this library are used where they are, not in its folder: {where}. A copy of the library's folder does not hold them.", n, where=where)


@action("media.bring_in", "Bring into the library the files it uses where they are…")
def bring_in(ctx, library=None, sure=False):
    """The files the library (the Project media tab's, else the open project's own, or
    `library`) uses where they are, outside its own folder, copied into it as they are:
    nothing encoded, each keeping its place, so every clip of it plays the copy. The originals are left alone. Asked first
    (sure: no question)."""
    library = library or PM.library(ctx)
    e = ctx.engine
    out = e.outside(library)
    if not out["files"]:
        raise RuntimeError(TX.tr("every file of this library is in its own folder"))
    n = out["files"]
    text = (TX.trn("Copy {n} file into this library as it is?", "Copy {n} files into this library as they are?", n) + "\n\n" + "\n".join(f"{p['folder']}: {p['files']}" for p in out["places"])
            + "\n\n" + TX.tr("Nothing is encoded again and the originals are left where they are. Each copy takes its original's place, so every clip plays on."))
    if not sure and ctx.shell.ask(text, {"bring": TX.tr("Bring in")}) != "bring":
        return None
    jobs = e.ingest(library, out["paths"], again=True, copy=True)
    ctx.shell.say(TX.trn("{n} file being copied into the library", "{n} files being copied into the library", n))
    PM.refresh(ctx.shell)
    return jobs


@action("media.take_in", "Take in files put in a library's folder by hand…")
def take_in(ctx, library=None, sure=False):
    """Files put in the library's folder by hand (the Project media tab's, else the open
    project's own, or `library`) taken in: one from another library comes with its proxies, waveform, thumbnails and
    transcript, and if it was moved rather than copied every project using it is
    relinked; the rest are ingested where they are. Asked first (sure: no question)."""
    library = library or PM.library(ctx)
    e = ctx.engine
    plan = e.take_in_media(library, dry_run=True)
    files = [f for f in plan["files"] if not f["refused"]]
    if not files:
        why = "; ".join(sorted({f["refused"] for f in plan["files"] if f["refused"]}))
        raise RuntimeError(why or TX.tr("no files were put in this library's folder by hand"))
    lines = []
    for f in files:
        name = os.path.basename(f["path"])
        if not f["from"]:
            lines.append(TX.tr("{name}: ingested where it is", name=name))
        elif f["moved"]:
            lines.append(TX.tr("{name}: from {library}, with its transcript and the rest; it leaves there", name=name, library=f["from_library"]))
        else:
            lines.append(TX.tr("{name}: a copy of one in {library}, with its transcript and the rest", name=name, library=f["from_library"]))
    text = TX.trn("Take in {n} file put in this library's folder by hand?", "Take in {n} files put in this library's folder by hand?", len(files)) + "\n\n" + "\n".join(lines)
    if plan["projects"]:
        text += "\n\n" + TX.tr("Relinked to play from here:") + "\n" + "\n".join(relinked(p) for p in plan["projects"])
    refused = [f for f in plan["files"] if f["refused"]]
    if refused:
        text += "\n\n" + TX.tr("Left as they are:") + "\n" + "\n".join(f"{os.path.basename(f['path'])}: {f['refused']}" for f in refused)
    if not sure and ctx.shell.ask(text, {"take": TX.tr("Take in")}) != "take":
        return None
    done = e.take_in_media(library, paths=[f["path"] for f in files])
    ctx.shell.say(TX.trn("{n} file taken in", "{n} files taken in", len(files)))
    PM.refresh(ctx.shell)
    return done
