"""Performance search: the words marked in the cut found in every take that says them,
heard, chosen and cut in stacked, so readings can be played against each other.

    got = marked(engine, sequence)                 # the words between the record marks
    got = engine.find_readings(sequence, scope="none", within=(a, b))["marked"]  # or between two places
    found, unread = search(engine, got, scope)     # every take saying them
    cut_in(engine, sequence, got, chosen)          # stacked on tracks of their own

The engine does all of it (crates/engine/src/performances.rs; FindReadings and
CutReadings): it looks in this setup, this scene (to start) or the whole project, close
readings too, says which readings the filters keep (on camera or off, the kind of shot,
who is in it), and cuts each chosen reading in on tracks of its own above the cut, lined
up with the cut's reading by its sound. Here are the calls the panels make and the
scopes' names as they show them.
"""

from editbrain import text as TX

F = 705_600_000  # flicks a second
SCOPES = ("setup", "scene", "project")
AS_WRITTEN = "as written"  # not text
HANDLES = (3, 3)  # frames before the first word and after the last, until the panel's are set


def scope_label(scope, scene, setup):
    return {"setup": lambda: TX.tr("This setup · {setup}", setup=setup), "scene": lambda: TX.tr("This scene · {scene}", scene=scene), "project": lambda: TX.tr("Whole project")}[scope]()


def scope_short(scope, scene, setup):
    """A scope's name on its button, which is beside two others in a panel that narrows
    to 400 px: the setup's or scene's name cut at eight letters (its tooltip and the
    menu say it whole, scope_label)."""
    def cut(name):
        return name if len(name) <= 8 else name[:7] + "…"
    return {"setup": lambda: TX.tr("Setup {setup}", setup=cut(setup)), "scene": lambda: TX.tr("Scene {scene}", scene=cut(scene)), "project": lambda: TX.tr("Project")}[scope]()


def marked(engine, sequence):
    """The words between `sequence`'s marks, from the sound track with the most words
    there: {"sequence", "in", "out", "text", "tokens", "start" (the first word's start,
    sequence flicks), "end", "clip" (the take it is cut from), "name", "scene", "setup",
    "track" (the sound track), "source_tracks" (that take's tracks the cut uses there),
    "speaker", "rows"}. A ValueError says what is missing."""
    try:
        return engine.find_readings(sequence, scope="none")["marked"]
    except Exception as ex:  # noqa: BLE001  (no marks, no words: the engine says which)
        raise ValueError(str(ex)) from ex


def search(engine, got, scope="scene", close=True, camera="both", shots=(), who=""):
    """Every take in `scope` saying `got`'s words (marked()), best first: ([{"clip",
    "name", "setup", "take", "first", "last", "start", "end" (clip flicks), "said",
    "exact", "extra", "score", "status", "n", "media", "speaker", "says", "says_by",
    "camera" (True on, False off, None not known), "camera_why", "people", "kept"
    (whether the filters keep it)}],
    (how many couldn't be judged, how many of those for want of knowing who speaks))."""
    r = engine.find_readings(got["sequence"], scope=scope, close=close, camera=camera, shots=list(shots), who=who, marked=got)
    return r["readings"], (r["unread"], r.get("unread_speaker", 0))


CAMERA_TIP = TX.tr_later("On camera: the character who says the line is seen saying it. Off camera: they are not, or no character is seen at all. "
              "Who says a line comes from the script, in a take lined up with its scene (the Page panel), the script's character being the face "
              "of the same name; else from a voice named as its character is (the Characters panel: Name their voice). "
              "With neither, a reading with a character in the shot is not known, and neither filter shows it.")


def camera_words(rd):
    """A reading's "on camera", "off camera" or why it is not known, in words; "" when
    its take was not read for faces."""
    if rd.get("camera") is not None:
        return TX.tr("on camera") if rd["camera"] else TX.tr("off camera")
    if rd.get("camera_why") == "speaker":
        return TX.tr("on or off camera not known (not lined up with the script, and {speaker} is not named)", speaker=rd.get("speaker") or TX.tr("the speaker"))
    return ""


def unread_words(unread):
    """Why some readings are not shown by the filters, in words; "" when all are."""
    n, unsaid = unread if isinstance(unread, tuple) else (unread, 0)
    said = []
    if unsaid:
        said.append(TX.trn("{n} not shown: who speaks it isn't known (add the takes to their scene on the Page, or name the voice in the Characters panel)",
                           "{n} not shown: who speaks them isn't known (add the takes to their scene on the Page, or name the voice in the Characters panel)", unsaid))
    if n - unsaid:
        said.append(TX.tr("{count} not shown: their takes weren't read for faces yet (the Characters panel)", count=n - unsaid))
    return "".join(" · " + t for t in said)


def left_out_words(found, unread):
    """How many readings the camera, shot and character filters leave out, in words
    (those unread_words speaks of apart); "" when none."""
    n = sum(1 for rd in found if not rd.get("kept")) - (unread[0] if isinstance(unread, tuple) else unread)
    return " · " + TX.tr("{count} more not shown by the filters (On or Off camera, Shot, the character)", count=n) if n > 0 else ""


def by_setup(found):
    """The readings the filters keep, grouped by setup in the order first met: {setup:
    [(index in found, reading)]}."""
    by = {}
    for k, rd in enumerate(found):
        if rd.get("kept"):
            by.setdefault(rd["setup"], []).append((k, rd))
    return by


def cut_in(engine, sequence, got, chosen, what="both", waveforms=True, head=HANDLES[0], tail=HANDLES[1]):
    """The `chosen` readings (search()'s, best first) cut in stacked on tracks of their own
    above the cut, the best lowest, each lined up with the cut's reading by its sound
    (CutReadings). One undo step; gives [{"name", "tracks", "by": "waveform" | "words",
    "match", "head", "tail"}]."""
    if not chosen:
        raise ValueError(TX.tr("Choose the takes to cut in"))
    return engine.cut_readings(chosen, sequence, what=what, waveforms=waveforms, head=int(head), tail=int(tail), marked=got)


CAMERA_PREF = "performances.camera"  # both, on (a face seen most of the reading) or off
SHOTS_PREF = "performances.shots"  # only readings in these kinds of shot (characters.py's keys); none: any
WHO_PREF = "performances.who"  # only readings with this character in the shot (their name); "": anyone


def filters(engine):
    """The readings filters as the Performances panel last left them: (camera, shots,
    who): "both", "on" or "off"; characters.py's shot keys; a character's name or ""."""
    from . import characters as CH
    try:
        prefs = engine.preferences("performances.")
    except Exception:  # noqa: BLE001
        prefs = {}
    return (prefs.get(CAMERA_PREF) if prefs.get(CAMERA_PREF) in ("both", "on", "off") else "both",
            [x for x in prefs.get(SHOTS_PREF) or [] if x in CH.SHOT_NAMES], prefs.get(WHO_PREF) or "")
