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
        label = [f"{n} (the open project's)" if w == own else n for w, n in names]
        got = ctx.shell.pick("Move to library", "Move the chosen files into:", label)
        if got is None:
            return None
        library = names[label.index(got)][0]
    plan = e.move_media(keys, library, dry_run=True)
    if plan["refused"]:
        raise RuntimeError("; ".join(plan["refused"]))
    n = len(plan["moved"])
    text = f"Move {n} file{'s' if n != 1 else ''} into that library, with their proxies, waveforms, thumbnails and transcripts?"
    if plan["projects"]:
        text += "\n\nRelinked to play from there:\n" + "\n".join(p["name"] + (" (open: one undo step)" if p["open"] else "") for p in plan["projects"])
    text += "\n\nA project not found now is relinked when it next opens."
    if not sure and ctx.shell.ask(text, {"move": "Move"}) != "move":
        return None
    done = e.move_media(keys, library)
    ctx.shell.say(f"{n} file{'s' if n != 1 else ''} moved; {len(done['projects'])} project{'s' if len(done['projects']) != 1 else ''} relinked")
    PM.refresh(ctx.shell)
    return done


def outside_text(out):
    """What a library uses where it is, for a notice: how many files and where they are."""
    n = out["files"]
    places = sorted(out["places"], key=lambda p: -p["files"])
    where = ", ".join(f"{p['folder']} ({p['files']})" for p in places[:3])
    if len(places) > 3:
        where += f" and {len(places) - 3} more folder{'s' if len(places) != 4 else ''}"
    return (f"{n} file{'s' if n != 1 else ''} of this library {'are' if n != 1 else 'is'} used where {'they are' if n != 1 else 'it is'}, "
            f"not in its folder: {where}. A copy of the library's folder does not hold {'them' if n != 1 else 'it'}.")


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
    text = (f"Copy {n} file{'s' if n != 1 else ''} into this library as {'they are' if n != 1 else 'it is'}?\n\n" + "\n".join(f"{p['folder']}: {p['files']}" for p in out["places"])
            + "\n\nNothing is encoded again and the originals are left where they are. Each copy takes its original's place, so every clip plays on.")
    if not sure and ctx.shell.ask(text, {"bring": "Bring in"}) != "bring":
        return None
    jobs = e.ingest(library, out["paths"], again=True, copy=True)
    ctx.shell.say(f"{n} file{'s' if n != 1 else ''} being copied into the library")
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
        raise RuntimeError(why or "no files were put in this library's folder by hand")
    lines = []
    for f in files:
        name = os.path.basename(f["path"])
        if not f["from"]:
            lines.append(f"{name}: ingested where it is")
        elif f["moved"]:
            lines.append(f"{name}: from {f['from_library']}, with its transcript and the rest; it leaves there")
        else:
            lines.append(f"{name}: a copy of one in {f['from_library']}, with its transcript and the rest")
    text = f"Take in {len(files)} file{'s' if len(files) != 1 else ''} put in this library's folder by hand?\n\n" + "\n".join(lines)
    if plan["projects"]:
        text += "\n\nRelinked to play from here:\n" + "\n".join(p["name"] + (" (open: one undo step)" if p["open"] else "") for p in plan["projects"])
    refused = [f for f in plan["files"] if f["refused"]]
    if refused:
        text += "\n\nLeft as they are:\n" + "\n".join(f"{os.path.basename(f['path'])}: {f['refused']}" for f in refused)
    if not sure and ctx.shell.ask(text, {"take": "Take in"}) != "take":
        return None
    done = e.take_in_media(library, paths=[f["path"] for f in files])
    ctx.shell.say(f"{len(files)} file{'s' if len(files) != 1 else ''} taken in")
    PM.refresh(ctx.shell)
    return done
