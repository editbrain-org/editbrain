"""Words of what is said, from the transcripts in the libraries (editbrain.transcripts),
and their fixes: a word taken out, typed over or brought back, from the Transcript panel
or a clip's right-click in the timeline. The engine makes a fix (FixWords and the
commands beside it), keeps it in the take's transcript, so every project using the take
sees it, and holds the fixes' own undo (the Transcript panel's Ctrl+Z), apart from the
project's. Naming a speaker, or saying who speaks a word, is a fix like the others.

What a monitor shows, as words in its own time: a clip's from its sound track's
transcript; a sequence's from its first sound track with transcribed clips, in cut
order, each word where the cut plays it."""

from editbrain import runtime
from editbrain.client import FLICKS_PER_SAMPLE, FLICKS_PER_SECOND
from editbrain import text as TX

from . import transcripts as TS
from .actions import action

LISTENERS = []  # called with nothing after any fix, undo or redo


def changed():
    TS.changed()
    for f in list(LISTENERS):
        f()


def fix(engine, words, label):
    """Fix words of transcripts (the engine's FixWords): `words` as Engine.fix_words takes
    them ([{"media", "index", "removed" / "text" / "restore" / "keep"...}]), one undo
    step called `label`. Whether anything changed."""
    made = engine.fix_words(words, label)["label"] is not None
    if made:
        changed()
    return made


def undo(engine):
    """Undo the last fix to the transcripts; its label, or None if there is none."""
    label = engine.undo_word_fix()
    if label is not None:
        changed()
    return label


def redo(engine):
    label = engine.redo_word_fix()
    if label is not None:
        changed()
    return label


def _rows(got):
    rows = []
    for w in got["words"]:
        r = {"media": w["media"], "index": w["index"], "start": w["start"], "end": w["end"], "offset": w["offset"]}
        if "item" in w:
            r["item"], r["bounds"] = w["item"], tuple(w["bounds"])
        rows.append(r)
    return rows


def of_clip(engine, clip):
    """Clip `clip`'s words (GetWords): (media key, transcript, [{"media", "index",
    "start", "end", "offset"}] in the clip's flicks), or None."""
    rows = _rows(engine.words(clip=clip))
    if not rows:
        return None
    media = rows[0]["media"]
    return media, TS.of(engine, media), rows


def item_base(it):
    """Where the file's own time 0 falls on the timeline, for item `it` (as GetTimeline
    gives it, with "plays")."""
    return it["start"] - it["source_in"] - (it.get("plays") or {}).get("offset", 0) - it.get("slip", 0) * FLICKS_PER_SAMPLE


def of_sequence(engine, timeline, within=None):
    """A sequence's words (`timeline`, as GetTimeline gives it; GetWords): (track,
    [{"media", "index", "start", "end", "item", "bounds", "offset"}] in its flicks, in cut
    order), from its first sound track with transcribed clips (with `within`, (from,
    to): the sound track with the most words there); a word is on it if its middle is.
    (None, []) if none."""
    got = engine.words(sequence=timeline["id"], within=within)
    track = next((t for t in timeline["tracks"] if t["id"] == got["track"]), None)
    return (track, _rows(got)) if track is not None else (None, [])


CADENCE = "transcript.cadence"  # preference: the Transcript panel shows pauses by the space between words
EVERY_CLIP = "transcript.every_clip"  # preference: the Transcript panel's search finds words in every clip too
FOLLOW_ON = "transcript.follow_on"  # preference: a clip loaded is searched for the lines after the edit list's last
AUTO_MARK = "transcript.auto_mark"  # preference: choosing words in the Transcript panel marks them at once


def toggle_on(engine, key):
    """A Transcript panel toggle's preference: Cadence (CADENCE) or Follow on (FOLLOW_ON),
    both on unless turned off; Every clip (EVERY_CLIP) and Auto mark (AUTO_MARK), off
    unless turned on."""
    if key == EVERY_CLIP:
        return engine.preferences(EVERY_CLIP).get(EVERY_CLIP) is True
    if key == AUTO_MARK:
        return engine.preferences(AUTO_MARK).get(AUTO_MARK) is True
    p = engine.preferences("transcript.")
    return bool(p.get(CADENCE, True)) if key == CADENCE else bool(p.get(FOLLOW_ON, True))


def set_toggle(engine, key, on):
    if key == AUTO_MARK:
        engine.set_preference(AUTO_MARK, bool(on))
    elif key in (CADENCE, EVERY_CLIP):
        engine.set_preference(key, bool(on))
    else:
        engine.set_preference(FOLLOW_ON, bool(on))


def token(text):
    """A word as searching compares it: lower case, no punctuation."""
    return "".join(ch for ch in text.lower() if ch.isalnum() or ch == "'").strip("'")


def tokens(text):
    return [t for t in (token(w) for w in text.split()) if t]


def find(said, query):
    """Where `query` is said, in `said` ([(row, token)], the words said in order): a list
    of runs of rows, one per match. Its words in order, the last a prefix (it may be
    typed still)."""
    want = tokens(query)
    if not want:
        return []
    out = []
    for k in range(len(said) - len(want) + 1):
        if all(said[k + j][1] == w for j, w in enumerate(want[:-1])) and said[k + len(want) - 1][1].startswith(want[-1]):
            out.append([said[k + j][0] for j in range(len(want))])
    return out


PAD_IN, PAD_OUT = "transcript.pad_in", "transcript.pad_out"  # frames of pause kept before and after words marked
PADS = (3, 5)  # their defaults: the first sound whole, the last's fall away


def bounds(engine, source, a, b):
    """In and out round words a to b of `source` ({"clip": id} or {"sequence": id}), as
    Mark in/out puts them (GetWords): padded by the Settings' frames, each pad stopping at
    the next word's sound if that comes first, on frames, so no word is clipped."""
    got = engine.words(first=a, last=b, **source)
    return got["in"], got["out"]


@action("transcript.remove_word", "Take the word out of the transcript")
def remove_word(ctx, media="", word=-1):
    """Take word `word` of media `media`'s transcript out: noise, or a word never said.
    It keeps its place, struck through in the Transcript panel; nothing reads it as
    said. A clip's right-click in the timeline, on the word under the mouse."""
    if not media or word < 0:
        raise RuntimeError(TX.tr("right-click a word in a transcribed clip"))
    fix(ctx.engine, [{"media": media, "index": word, "removed": True}], TX.tr("Take a word out"))


@action("transcript.restore_word", "Bring the word back as whisper heard it")
def restore_word(ctx, media="", word=-1):
    """Bring word `word` of media `media`'s transcript back: no longer taken out, and as
    whisper heard it."""
    if not media or word < 0:
        raise RuntimeError(TX.tr("right-click a word in a transcribed clip"))
    fix(ctx.engine, [{"media": media, "index": word, "restore": True}], TX.tr("Bring a word back"))


@action("transcript.correct_word", "Correct the word…")
def correct_word(ctx, media="", word=-1, text=None):
    """Type word `word` of media `media`'s transcript over (`text`, else asked): what was
    really said, which may be more than one word ("going to"). Whisper's word is kept,
    to bring back."""
    if not media or word < 0:
        raise RuntimeError(TX.tr("right-click a word in a transcribed clip"))
    if text is None:
        from PySide6 import QtWidgets
        w = TS.of(ctx.engine, media)["words"][word]
        text, ok = QtWidgets.QInputDialog.getText(QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0], TX.tr("Correct the word"),
                                                  TX.tr("What is said here (whisper heard “{heard}”):", heard=w.get('was', w['text'])), text=w["text"])
        if not ok:
            return
    if not text.strip():
        raise RuntimeError(TX.tr("type what is said; to take the word out, use Take the word out"))
    fix(ctx.engine, [{"media": media, "index": word, "text": text}], TX.tr("Correct a word"))


# Transcribing: asked for on the Project media tab (or at ingest), done by the engine.

INGEST_TRANSCRIBE = "ingest.transcribe"  # preference: transcribe what is ingested
TRANSCRIBE_TOOLS = "transcribe.tools"  # preference: the folder the transcriber runs from


def transcribe_on_ingest(engine):
    """Whether ingest transcribes each file once it is in: on until it is turned off."""
    return engine.preferences(INGEST_TRANSCRIBE).get(INGEST_TRANSCRIBE) is not False


TOOLS = "transcribe.tools"  # preference: the transcriber's tools folder (whisper in its venv)


def transcription_tools(engine):
    """(the tools folder, "") if transcription can run, else (None, why): as the engine
    finds it (GetTranscriber)."""
    t = engine.transcriber()
    return (t["folder"], "") if t["folder"] else (None, t["why"])


def ask_transcription(ctx):
    """Before an ingest: with Transcribe when ingesting on and its tools not found, ask,
    never ingesting silently without transcripts (the engine only logging it).
    True to go on ingesting."""
    import os
    e = ctx.engine
    if not transcribe_on_ingest(e):
        return True
    folder, why = transcription_tools(e)
    if folder:
        return True
    sh = ctx._shell if hasattr(ctx, "_shell") else ctx.shell
    from . import transcribe_setup as TSU
    if TSU.STATE["state"] == "running":
        ctx.say(TX.tr("The transcriber is being set up ({step}): these files are transcribed once it is in", step=TSU.STATE['step']))
        return True
    stops = TSU.blockers()
    choices = ({} if stops else {"install": TX.tr("Set it up for me (about 6 GB)")})
    choices.update({"command": TX.tr("Show me the command"), "choose": TX.tr("It's installed elsewhere…"), "without": TX.tr("Ingest without transcribing")})
    choice = sh.ask(TX.tr("Transcribe when ingesting is on, but the transcriber isn't set up on this machine ({why}). "
                          "editbrain can install it in {folder}, or give you the command to run yourself.", why=why, folder=TSU.FOLDER)
                    + (" " + TX.tr("It can't install it now: {reasons}.", reasons='; '.join(stops)) if stops else ""), choices)
    if choice is None:
        return False
    if choice == "install":
        TSU.start(sh, then=lambda: transcribe_ingested(e))
        ctx.say(TX.tr("Setting up transcription in the background: the files come in now and are transcribed once it is in"))
        return True
    if choice == "command":
        TSU.show_command(sh)
        ctx.say(TX.tr("Run the command in a terminal; the files come in now and are transcribed once it is in (Transcribe on the Project media tab)"))
        return True
    if choice == "without":
        e.set_preference(INGEST_TRANSCRIBE, False)
        ctx.say(TX.tr("Ingesting without transcripts: Transcribe when ingesting is off (Settings ▸ Media and ingest)"))
        return True
    from . import choosers
    guess = os.path.expanduser("~/editbrain-test/tools")
    while True:
        d = choosers.folder(ctx, TX.tr("The transcriber's tools folder (whisper in its venv)"), guess if os.path.isdir(guess) else os.path.expanduser("~"))
        if not d:
            return False
        if os.path.exists(runtime.venv_python(os.path.join(d, "venv"))):
            e.set_preference(TOOLS, d)
            ctx.say(TX.tr("Transcribing with the tools in {d}", d=d))
            return True
        if sh.ask(f"{d} has no transcriber in it ({runtime.venv_python('venv')}).", {"again": "Choose another"}) is None:
            return False


def transcribe_ingested(engine):
    """Transcribe what this engine ingested and isn't transcribed (once the transcriber is
    set up, for the files that came in meanwhile)."""
    keys = [j.key for j in engine.status().ingest if j.state == "done" and j.key]
    if keys:
        engine.transcribe(keys)
    return len(keys)


def chosen_clips_media(shell):
    """The files of the clips chosen in a bin (the bin used last first): their media
    keys, each once; [] with no clip chosen in any bin."""
    last = shell.last_focused.get("bin")
    bins = ([last] if last else []) + [pid for pid, h in shell.widgets.items() if h.panel["kind"] == "bin" and pid != last]
    for pid in bins:
        inst = getattr(shell.widgets.get(pid), "instance", None)
        try:
            ids = [i for i in inst.chosen() if (inst.by_id.get(i) or {}).get("kind") == "editbrain.clip"] if inst is not None else []
        except Exception:  # noqa: BLE001  (a bin going)
            ids = []
        if ids:
            keys = []
            for o in shell.engine.objects(ids=ids):
                for t in (o.get("props") or {}).get("editbrain.tracks") or []:
                    k = t.get("media") or ""
                    if "#" in k and k not in keys:
                        keys.append(k)
            return keys
    return []


def chosen_media(ctx):
    """The files a transcript or faces command works on: those chosen on the Project media
    tab when run from it; else the files of the clips chosen in a bin."""
    from . import deletes
    panel = getattr(ctx, "panel", None) or {}
    if panel.get("kind") != "project_media":
        keys = chosen_clips_media(ctx.shell)
        if keys:
            return keys
    try:
        return deletes.chosen_media(ctx)
    except RuntimeError:
        raise RuntimeError(TX.tr("choose clips in a bin, or files on the Project media tab")) from None


@action("media.transcribe", "Transcribe…")
def transcribe(ctx, keys=None, again=None):
    """Transcribe the speech of the clips chosen in a bin, or of the files chosen on the
    Project media tab (or `keys`), in the
    background, one at a time: for word tips, the Transcript panel and cutting by text.
    Files with a transcript already are asked about first: transcribed again, their
    fixes (words taken out or typed over) are lost (`again` answers: True or False)."""
    keys = keys or chosen_media(ctx)
    e = ctx.engine
    libs = {k.rpartition("#")[0] for k in keys}
    info = {m.key: m for lib in libs for m in e.list_media(lib, as_kept=True)}
    done = [k for k in keys if k in info and info[k].transcribed]
    new = [k for k in keys if k not in done]
    if done and again is None:
        fixed = [k for k in done if info[k].transcript_fixed]
        n = len(done)
        text = (TX.trn("{n} of the {total} chosen has a transcript already.", "{n} of the {total} chosen have a transcript already.", n, total=len(keys)) if len(keys) > 1 else TX.tr("It has a transcript already."))
        if fixed:
            words = sum(info[k].transcript_fixed for k in fixed)
            if len(done) == 1:
                text += " " + TX.trn("Transcribed again, it loses its fixes: {n} word taken out or typed over.", "Transcribed again, it loses its fixes: {n} words taken out or typed over.", words)
            elif len(fixed) == 1:
                text += " " + TX.trn("Transcribed again, {count} of them loses their fixes: {n} word taken out or typed over.",
                                     "Transcribed again, {count} of them loses their fixes: {n} words taken out or typed over.", words, count=len(fixed))
            else:
                text += " " + TX.trn("Transcribed again, {count} of them lose their fixes: {n} word taken out or typed over.",
                                     "Transcribed again, {count} of them lose their fixes: {n} words taken out or typed over.", words, count=len(fixed))
        else:
            text += " " + TX.tr("Transcribed again, the new transcript replaces it.")
        choices = {"again": TX.tr("Transcribe again")}
        if new:
            choices["new"] = TX.tr("Only the {count} without", count=len(new))
        answer = ctx.shell.ask(text, choices)
        if answer is None:
            return None
        again = answer == "again"
    # One command: those with none, and with them those to transcribe again (again only
    # says what is done with one that has a transcript).
    again = bool(done and again)
    keys = new + (done if again else [])
    try:
        jobs = e.transcribe(keys, again=again) if keys else []
    except Exception as ex:  # noqa: BLE001
        if "tools folder" not in str(ex) or not choose_tools(ctx, str(ex)):
            raise
        jobs = e.transcribe(keys, again=again)
    queued = sum(1 for j in jobs if j["state"] in ("queued", "running"))
    ctx.shell.say(TX.trn("Transcribing {n} file", "Transcribing {n} files", queued) if queued else TX.tr("Nothing to transcribe"))
    return jobs


@action("media.transcribe_not_done", "Transcribe all not done")
def transcribe_not_done(ctx):
    """Transcribe every file with sound in the open project's libraries that has no
    transcript yet, in the background (Transcribe with no media: the engine finds them)."""
    try:
        jobs = ctx.engine.transcribe()
    except Exception as ex:  # noqa: BLE001
        if "tools folder" not in str(ex) or not choose_tools(ctx, str(ex)):
            raise
        jobs = ctx.engine.transcribe()
    queued = sum(1 for j in jobs if j["state"] in ("queued", "running"))
    ctx.shell.say(TX.trn("Transcribing {n} file", "Transcribing {n} files", queued) if queued else TX.tr("Every file with sound is transcribed"))
    return jobs


def choose_tools(ctx, why):
    """No transcriber where the engine looked: offer to choose the tools folder (the one
    whose venv has whisper in it). Whether one was chosen."""
    if ctx.shell.ask(f"{why}.\n\nChoose the tools folder the transcriber is in?", {"choose": "Choose…"}) != "choose":
        return False
    from PySide6 import QtWidgets
    from . import choosers as CH
    d = CH.folder(ctx, TX.tr("The transcription tools folder (with {python} in it)", python=runtime.venv_python('venv')), over=QtWidgets.QApplication.activeWindow())
    if not d:
        return False
    ctx.engine.set_preference(TRANSCRIBE_TOOLS, d)
    return True


@action("media.cancel_transcribe", "Cancel transcribing")
def cancel_transcribe(ctx, keys=None):
    """Stop transcribing the files chosen on the Project media tab (or `keys`); none chosen:
    every file waiting or being transcribed. A transcript there was is kept."""
    if keys is None:
        from . import project_media as PM
        tab = PM.tab(ctx)
        keys = tab.chosen_keys() if tab is not None else []
    n = ctx.engine.cancel_transcribe(keys)["cancelled"]
    ctx.shell.say(TX.trn("Stopped transcribing {n} file", "Stopped transcribing {n} files", n) if n else TX.tr("Nothing was being transcribed"))


@action("media.delete_transcript", "Delete transcript…")
def delete_transcript(ctx, keys=None, sure=False):
    """Delete the transcripts of the files chosen on the Project media tab (or `keys`), after
    asking: the question names the fixes lost with them (`sure`: no question). Word tips,
    the Transcript panel and cutting by text then have nothing for them; Transcribe
    makes one again."""
    keys = keys or chosen_media(ctx)
    e = ctx.engine
    libs = {k.rpartition("#")[0] for k in keys}
    info = {m.key: m for lib in libs for m in e.list_media(lib, as_kept=True)}
    have = [k for k in keys if k in info and info[k].transcribed]
    if not have:
        raise RuntimeError(TX.tr("none of them has a transcript"))
    n = len(have)
    text = TX.trn("Delete the transcript of {n} file?", "Delete the transcripts of {n} files?", n)
    fixed = sum(info[k].transcript_fixed for k in have)
    if fixed:
        text += " " + (TX.trn("The fixes go with it: {n} word taken out or typed over.", "The fixes go with it: {n} words taken out or typed over.", fixed) if n == 1 else
                       TX.trn("The fixes go with them: {n} word taken out or typed over.", "The fixes go with them: {n} words taken out or typed over.", fixed))
    text += " " + TX.tr("Transcribe makes one again.")
    if not sure and ctx.shell.ask(text, {"delete": TX.tr("Delete")}) != "delete":
        return None
    got = e.delete_transcript(have)
    ctx.shell.say(TX.trn("Deleted {n} transcript", "Deleted {n} transcripts", got['deleted']))
    from . import project_media as PM
    PM.refresh(ctx.shell)
    changed()
    return got


@action("media.transcribe_on_ingest", "Transcribe when ingesting")
def toggle_transcribe_on_ingest(ctx, on=None):
    """Transcribe each file's speech once ingest has it in, or not (`on`; else the other
    way). Settings ▸ Media and ingest has it too."""
    on = not transcribe_on_ingest(ctx.engine) if on is None else bool(on)
    ctx.engine.set_preference(INGEST_TRANSCRIBE, on)
    ctx.shell.say(TX.tr("Ingest transcribes each file") if on else TX.tr("Ingest does not transcribe"))


# Speakers: found by the transcriber (who speaks each word), named by the user.

@action("media.find_speakers", "Find speakers…")
def find_speakers(ctx, keys=None, again=None):
    """Find who speaks in the transcripts of the files chosen on the Project media tab (or
    `keys`), in the background: the voices are heard again, not the words, so the words
    and every fix are kept. Speakers come as Speaker 1, Speaker 2…, per clip; rename them
    in the Transcript panel. Files whose speakers were found already are asked about
    first: found again, the names given to them are lost (`again` answers). Files with no
    transcript are transcribed, which finds their speakers too."""
    keys = keys or chosen_media(ctx)
    e = ctx.engine
    libs = {k.rpartition("#")[0] for k in keys}
    info = {m.key: m for lib in libs for m in e.list_media(lib, as_kept=True)}
    have = [k for k in keys if k in info and info[k].transcript_speakers]
    if have and again is None:
        n = len(have)
        text = (TX.trn("{n} of the {total} chosen has speakers found already.", "{n} of the {total} chosen have speakers found already.", n, total=len(keys)) if len(keys) > 1 else TX.tr("Its speakers were found already."))
        text += " " + TX.tr("Found again, the names given to them are lost; the words and fixes are kept.")
        choices = {"again": TX.tr("Find them again")}
        if len(have) < len(keys):
            choices["new"] = TX.tr("Only the {count} without", count=len(keys) - len(have))
        answer = ctx.shell.ask(text, choices)
        if answer is None:
            return None
        again = answer == "again"
    todo = keys if again or not have else [k for k in keys if k not in have]
    if not todo:
        ctx.shell.say(TX.tr("Nothing to find"))
        return []
    try:
        jobs = e.transcribe(todo, speakers=True)
    except Exception as ex:  # noqa: BLE001
        if "tools folder" not in str(ex) or not choose_tools(ctx, str(ex)):
            raise
        jobs = e.transcribe(todo, speakers=True)
    queued = sum(1 for j in jobs if j["state"] in ("queued", "running"))
    ctx.shell.say(TX.trn("Finding the speakers of {n} file", "Finding the speakers of {n} files", queued) if queued else TX.tr("Nothing to find"))
    return jobs


def rename_speaker(engine, media, index, name):
    """Name speaker `index` of media key `media`'s transcript (the engine's
    RenameSpeaker, one undo step with the fixes): the name it had."""
    got = engine.rename_speaker(media, index, name or "")
    if got["label"] is not None:
        changed()
    return got["was"]


def set_speaker(engine, rows_by_media, name):
    """Say who speaks words: {media key: [word index]}, all by the speaker called `name`
    in each transcript (the engine's SetWordSpeaker). One undo step."""
    engine.set_word_speaker([(m, i) for m, idx in rows_by_media.items() for i in idx], name or "")
    changed()
