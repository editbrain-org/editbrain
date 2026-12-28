"""Ingesting a file the library has already (in any part, another machine's too) asks
first: use the one there, or ingest it again, replacing it (under its media id, so
clips go on pointing at it; one in another machine's part is ingested afresh here).
Ingesting while ingest is paused asks whether to resume it. A project with no library yet makes
it in a media location: asked which when there are several and no storage table says
(or, when there are none, for a folder to make one: a folder on the machine's largest
drive is offered, another can be chosen)."""

import os

from PySide6 import QtWidgets
from editbrain import text as TX

PROJECT_LIBRARY = "editbrain.library"  # the project's own library, in its view (the project is id 1)


def own_library(engine):
    """The open project's own library id, if it has one yet."""
    try:
        return (engine.view(1).get(1) or {}).get(PROJECT_LIBRARY)
    except Exception:  # noqa: BLE001  (no project open)
        return None


# Asked at the first ingest on a machine with no media location.
FIRST_LOCATION = TX.tr_later("Before the first ingest, editbrain needs a folder to keep media in (a media location). "
                             "What you ingest is copied or converted into it, and your files stay where they are. "
                             "A fast drive with room for your footage is best. It is asked once: "
                             "Settings ▸ Media and ingest ▸ Media locations lists it, and takes more.")


def choose_location(ctx, parent):
    """Where a project with no library yet makes it: "" when there is nothing to ask (it
    has one, or there is one media location), the media location chosen, or None if
    the question was turned down."""
    e = ctx.engine
    if own_library(e):
        return ""
    # Where a library may go: not a location made for media used where it lies (the
    # folder is someone's own), nor a read-only one.
    st = e.status()
    never = set(st.linked_locations) | set(st.read_only_locations)
    locs = {n: p for n, p in st.media_locations.items() if n not in never}
    if not locs:
        # Said before any chooser: a chooser opening by itself on a drop reads as the
        # drop gone wrong, and one closed leaves nothing ingested with nothing said.
        from editbrain import volumes
        from editbrain_shell import choosers
        offer = volumes.media_default()
        sh = getattr(ctx, "_shell", None) or getattr(ctx, "shell", None) or ctx
        if offer:
            room = TX.tr("{total} GB, {free} GB free", total=f"{offer['total'] / 1000 ** 3:,.0f}", free=f"{offer['free'] / 1000 ** 3:,.0f}")
            choice = sh.ask(TX.tr("{FIRST_LOCATION}\n\nThe largest drive on this machine is {drive} ({room}).", FIRST_LOCATION=TX.tr(FIRST_LOCATION), drive=offer['drive'], room=room),
                            {"use": TX.tr("Use {path}", path=offer['path']), "choose": TX.tr("Choose another folder…")}, default="use")
        else:
            choice = sh.ask(FIRST_LOCATION, {"choose": TX.tr("Choose the folder…")}, default="choose")
        d = ""
        if choice == "use":
            try:
                os.makedirs(offer["path"], exist_ok=True)
                d = offer["path"]
            except OSError as ex:
                ctx.say(TX.tr("{path} could not be made ({problem}): choose a folder", path=offer['path'], problem=ex.strerror or ex))
                choice = "choose"
        if choice == "choose":
            d = choosers.folder(ctx, TX.tr("A folder for media (a media location)"))
        if not d:
            ctx.say(TX.tr("Nothing ingested: no folder for media was chosen"))
            return None
        name = "".join(c if c.isalnum() or c in "-_." else "-" for c in os.path.basename(d.rstrip("/\\")) or "media")
        e.set_media_location(name, d)
        return name
    # The storage table, when set, says where media goes: nothing to ask.
    if len(locs) > 1 and not e.status().storage:
        return ctx.pick(TX.tr("Ingest"), TX.tr("Make this project's library in the media location:"), sorted(locs))
    return ""


ORIGINALS = "ingest.originals"  # preference: files that can be cut as they are: "ask", "in_place" or "copy"


def ingest_plan(ctx, paths):
    """What the engine says ingesting `paths` would do (PlanIngest), or {} when it can't
    say (a file not to be found, or gone: ingest says so itself)."""
    try:
        return ctx.engine.plan_ingest(paths)
    except Exception:  # noqa: BLE001
        return {}


def copied_first_words(plan):
    """With cut at once on, what to say of long-GOP files that are copied before they can
    be cut all the same ("" when there are none): the wait for their copies is then
    expected, not cut at once failing."""
    n = plan.get("copied_first") or 0
    if not n:
        return ""
    every = n == plan.get("looked_at")
    why = plan.get('copied_first_why')
    return TX.tr("They are copied before they can be cut, not cut at once, because {why}", why=why) if every else TX.tr("Some are copied before they can be cut, not cut at once, because {why}", why=why)


def ask_originals(ctx, paths, plan=None):
    """Before an ingest: when files among `paths` can be cut as they are (DNx, ProRes,
    house-format sound: nothing to encode), whether they are used where they are or copied
    into the library as they are. As Settings ▸ Media and ingest says, or asked. True to
    copy, False to use them where they are (or when none can be), None if the question
    was turned down. Files outside every media location are only ever copied: used where
    they are, the project would lose them when their drive moves."""
    e = ctx.engine
    plan = ingest_plan(ctx, paths) if plan is None else plan
    if not plan.get("as_is"):
        return False
    setting = e.preferences(ORIGINALS).get(ORIGINALS) or "ask"
    inside = bool(plan.get("in_location"))
    if setting == "copy" or (setting == "in_place" and inside):
        return setting == "copy"
    if setting == "in_place":  # set not to ask, and outside every location: copied, and said
        ctx.say(TX.tr("Copied into the library as they are: outside every media location, files used where they are would be lost when their drive moves"))
        return True
    k = (plan.get("kinds") or [{}])[0]
    what = k.get("what") or TX.tr("these files")
    if k.get("width"):
        what = TX.tr("{what}, {width} × {height}", what=what, width=k['width'], height=k['height'])
    every = plan["as_is"] == plan["looked_at"]
    n = plan["files"]
    more = len(plan.get("kinds") or []) > 1
    if every and more:
        text = TX.trn("{n} file is {what} and other kinds and can be cut as it is, with nothing encoded.", "{n} files are {what} and other kinds and can be cut as they are, with nothing encoded.", n, what=what)
    elif every:
        text = TX.trn("{n} file is {what} and can be cut as it is, with nothing encoded.", "{n} files are {what} and can be cut as they are, with nothing encoded.", n, what=what)
    elif more:
        text = TX.tr("Some of the {count} files are {what} and other kinds and can be cut as they are, with nothing encoded.", count=n, what=what)
    else:
        text = TX.tr("Some of the {count} files are {what} and can be cut as they are, with nothing encoded.", count=n, what=what)
    if plan.get("advice"):  # what System analytics measured of this machine
        text += " " + plan["advice"]
    if inside:
        choice = ctx.ask(text, {"in_place": TX.tr("Use where they are") if n != 1 else TX.tr("Use where it is"), "copy": TX.tr("Copy as they are") if n != 1 else TX.tr("Copy as it is")})
    else:
        text += " " + (TX.tr("They are outside every media location: used where they are, the project would lose them when their drive moves or"
                             " another machine opens it. So they are copied into the library as they are.") if n != 1 else
                       TX.tr("It is outside every media location: used where it is, the project would lose it when its drive moves or"
                             " another machine opens it. So it is copied into the library as it is."))
        choice = ctx.ask(text, {"copy": TX.tr("Copy as they are") if n != 1 else TX.tr("Copy as it is")})
    if choice is None:
        return None
    return choice == "copy"


def ask_there(ctx, send):
    """An ingest sent by `send(there=...)` (the engine's Ingest): sent first to ask
    ("ask"); when the library has some of the files already nothing is ingested, the
    person is asked, and it is sent again with the answer ("again", or "use": also when
    the question is put away). The jobs."""
    got = send(there="ask")
    if not isinstance(got, dict):
        return got
    there = got["there"]
    names = ", ".join(os.path.basename(f) for f in there[:3])
    if len(there) > 3:
        names = TX.tr("{names} and {more} more", names=names, more=len(there) - 3)
    one = len(there) == 1
    choice = ctx.ask(TX.tr("{names} is in the library already.", names=names) if one else TX.tr("{names} are in the library already.", names=names),
                     {"use": TX.tr("Use the one there") if one else TX.tr("Use the ones there"),
                      "again": TX.tr("Ingest it again, replacing it") if one else TX.tr("Ingest them again, replacing them")})
    return send(there="again" if choice == "again" else "use")


def ask_resume(ctx):
    """Ingest paused: ask whether to resume it. Whether to: the ingest is then sent
    with resume, and the engine resumes it."""
    try:
        if not ctx.engine.status().ingest_paused:
            return False
    except Exception:  # noqa: BLE001
        return False
    return ctx.ask("Ingest is paused: these files wait until it is resumed.", {"resume": "Resume ingest", "keep": "Keep it paused"}) == "resume"
