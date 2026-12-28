"""Captions in the shell (docs/compositing-audio-spec.md, step 3): the
commands the Captions panel, the timeline and the menus share, and the Make captions,
Export captions and Caption styles dialogs.

A caption track's cues are its items (Source::Caption); a track keeps a broadcast standard
(editbrain.caption_standard: US broadcast by default, UK broadcast, streaming) that says
how its cues read, and a style (editbrain.caption_style) that says how they look. Every
change goes through the engine's commands (MakeCaptions, SetCaption, ConformCaptions and
the rest), each one undo step, so a script does the same with the same calls."""

import os
import sys

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import choosers
from editbrain_shell import controls as CT
from editbrain_shell import menus as M
from editbrain_shell.actions import action

FLICKS = 705600000
STANDARD = "editbrain.caption_standard"
TRACK_STYLE = "editbrain.caption_style"
LANGUAGE = "editbrain.language"
PURPOSE = "editbrain.purpose"
STANDARDS = [("us_broadcast", TX.tr_later("US broadcast")), ("uk_broadcast", TX.tr_later("UK broadcast")), ("streaming", TX.tr_later("Streaming"))]
PURPOSES = [("captions", TX.tr_later("Captions")), ("subtitles", TX.tr_later("Subtitles")), ("forced", TX.tr_later("Forced"))]
FORMATS = [("srt", "SRT"), ("vtt", "WebVTT"), ("scc", "SCC"), ("ttml", "TTML"), ("sbv", "SBV")]
FORMAT_NOTES = {
    "srt": TX.tr_later("SubRip: plain timed text, read nearly everywhere."),
    "vtt": TX.tr_later("WebVTT: for the web, with places, speakers and italics."),
    "scc": TX.tr_later("SCC is CEA-608 for broadcast: 29.97 fps drop-frame, 32 columns, 4 rows, pop-on. Cues re-broken to fit are listed after."),
    "ttml": TX.tr_later("TTML (IMSC1): the broadcast and streaming delivery format."),
    "sbv": TX.tr_later("SBV: plain timed text for video sites."),
}
LANGUAGES = [("en-US", TX.tr_later("English (US)")), ("en-GB", TX.tr_later("English (UK)")), ("fr-FR", TX.tr_later("French")), ("de-DE", TX.tr_later("German")),
             ("es-ES", TX.tr_later("Spanish")), ("it-IT", TX.tr_later("Italian")), ("pt-BR", TX.tr_later("Portuguese (Brazil)")), ("nl-NL", TX.tr_later("Dutch")),
             ("ja-JP", TX.tr_later("Japanese")), ("zh-CN", TX.tr_later("Chinese (simplified)"))]
LAST = "shell.captions"  # what Make and Export used last: {"standard", "speaker", "break_at_cuts", "language", "purpose", "format"}


def shell_of(ctx):
    """The shell, from an action's context, a panel's, or the shell itself."""
    if hasattr(ctx, "monitor_states") and hasattr(ctx, "widgets"):
        return ctx
    return getattr(ctx, "shell", None) or ctx._shell


def language_name(code):
    name = dict(LANGUAGES).get(code)
    return TX.tr(name) if name else code or TX.tr("No language")


def standard_name(sid):
    names = dict(STANDARDS)
    name = names[sid] if sid in names else names["us_broadcast"]
    return TX.tr(name)


def last(e):
    try:
        return dict(e.preferences(LAST).get(LAST) or {})
    except Exception:  # noqa: BLE001
        return {}


def keep_last(e, **values):
    try:
        e.set_preference(LAST, {**last(e), **values})
    except Exception:  # noqa: BLE001
        pass


def record_sequence(ctx):
    seq = shell_of(ctx).monitor_states["record"].sequence
    if not seq:
        try:
            seq = _actx(ctx).monitor("record").sequence
        except Exception:  # noqa: BLE001
            seq = 0
    return seq


def caption_tracks(e, seq):
    """The sequence's caption tracks, the highest first (as the timeline shows them)."""
    if not seq:
        return []
    tracks = [t for t in e.timeline(seq, end=-1)["tracks"] if t["kind"] == "Caption"]
    return sorted(tracks, key=lambda t: -t["number"])


def track_title(t):
    lang = (t.get("props") or {}).get(LANGUAGE)
    return f"{t['label']} · {language_name(lang)}" if lang else t["label"]


def panel(ctx):
    """The Captions panel showing, if one is."""
    sh = shell_of(ctx)
    h = getattr(sh, "widgets", {}).get("captions")
    p = getattr(h, "instance", None)
    return p if p is not None and type(p).__name__ == "CaptionsPanel" else None


def the_track(ctx, track=0):
    """The caption track an action is for: the one given, the panel's, else the record
    sequence's highest."""
    if track:
        return int(track)
    p = panel(ctx)
    if p is not None and p.track:
        return p.track
    tracks = caption_tracks(ctx.engine, record_sequence(ctx))
    if not tracks:
        raise RuntimeError(TX.tr("the sequence has no caption track: Make captions… or New caption track first"))
    return tracks[0]["id"]


def _actx(ctx):
    """An action's context (status, monitor) from a panel's or an action's."""
    if hasattr(ctx, "monitor") and hasattr(ctx, "status"):
        return ctx
    from editbrain_shell import actions as A
    return A.Context(shell_of(ctx))


def record_state(ctx):
    """The record monitor as the shell keeps it (panels.MonitorState)."""
    return shell_of(ctx).monitor_states["record"]


def frame_of(ctx):
    return record_state(ctx).frame_flicks()


def playhead(ctx):
    """The record monitor's playhead in flicks."""
    st = record_state(ctx)
    return int(st.frame) * st.frame_flicks()


def cues(e, track):
    return e.captions(track)["cues"]


def cue_at(e, track, at):
    return next((c for c in cues(e, track) if c["start"] <= at < c["end"]), None)


def selected_cue(ctx, item=0):
    """The cue an action is for: the one given, the panel's selected, else the one under
    the playhead on the track."""
    if item:
        return int(item)
    p = panel(ctx)
    if p is not None and p.selected:
        return p.selected
    c = cue_at(ctx.engine, the_track(ctx), playhead(ctx))
    if c is None:
        raise RuntimeError(TX.tr("no cue chosen, and none at the playhead"))
    return c["item"]


def say_report(ctx, what, report):
    """What a command couldn't keep to: said in the status bar (its first), the rest
    in the panel's banner."""
    if report:
        shell_of(ctx).say(TX.tr("{what}: {count} to look at - {first}", what=what, count=len(report), first=report[0]))
    p = panel(ctx)
    if p is not None:
        p.report = list(report or [])
        p.reload()


# The commands.

@action("captions.make", "Make captions…")
def make(ctx, sequence=0, track=0, range="", language="", purpose="", standard="", speaker="", break_at_cuts=None, ask=True):
    """Make caption cues from the transcript of what is cut into the sequence, kept to a
    broadcast standard (US: FCC, CEA-608; UK: Ofcom; streaming): the record sequence
    between its marks (or all of it), onto a new caption track or one there. Asks first
    (Make captions…); what can't keep to the standard is listed after. One undo step."""
    e = ctx.engine
    seq = sequence or record_sequence(ctx)
    if not seq:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    s = {"range": "marks", "language": "en-US", "purpose": "captions", "standard": "us_broadcast", "speaker": "dash", "break_at_cuts": True, "track": 0}
    s.update({k: v for k, v in last(e).items() if k in s and k != "track"})
    s.update({k: v for k, v in dict(range=range, language=language, purpose=purpose, standard=standard, speaker=speaker, break_at_cuts=break_at_cuts,
                                     track=track).items() if v not in ("", None, 0)})
    if ask:
        got = ask_box(ctx, MakeBox, seq, s)
        if got is None:
            return None
        s.update(got)
    frm, to = 0, 0
    if s["range"] == "marks":
        a, b = e.marks(seq)
        if a is not None and b is not None and b > a:
            frm, to = int(a), int(b)
    rules = {"standard": s["standard"], "speaker": s["speaker"], "break_at_cuts": bool(s["break_at_cuts"])}
    r = e.make_captions(seq, track=int(s["track"] or 0), frm=frm, to=to, rules=rules, language=s["language"], purpose=s["purpose"], label=TX.tr("Make captions"))
    keep_last(e, **{k: s[k] for k in ("range", "language", "purpose", "standard", "speaker", "break_at_cuts")})
    shell_of(ctx).say(TX.tr("{count} caption cues made to {standard}", count=r['cues'], standard=standard_name(r.get('standard'))) + ("; " + TX.tr("{count} to look at", count=len(r['report'])) if r["report"] else ""))
    show(ctx, track=r["track"])
    say_report(ctx, TX.tr("Make captions"), r["report"])
    return r["track"]


@action("captions.new_track", "New caption track")
def new_track(ctx, sequence=0, language="en-US", purpose="captions"):
    """Add a caption track to the record sequence, above its picture tracks, to type cues
    onto or import a file into."""
    e = ctx.engine
    seq = sequence or record_sequence(ctx)
    if not seq:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    tid = e.add_track(seq, "caption", props={LANGUAGE: language, PURPOSE: purpose})
    show(ctx, track=tid)
    return tid


@action("captions.add", "Add cue")
def add(ctx, track=0, at=None, text=""):
    """Add a caption cue at the playhead on the caption track: as long as the standard's
    least, or to the next cue. Type its text in the Captions panel."""
    e = ctx.engine
    tid = the_track(ctx, track)
    at = playhead(ctx) if at is None else int(at)
    f = frame_of(ctx)
    at = at // f * f
    after = [c["start"] for c in cues(e, tid) if c["start"] > at]
    if cue_at(e, tid, at) is not None:
        raise RuntimeError(TX.tr("there is a cue at the playhead already: Split it, or move off it"))
    dur = min(2 * FLICKS, (min(after) - at) if after else 2 * FLICKS)
    dur = max(f, dur // f * f)
    item = e.add_caption(tid, at, dur, text or "…", label=TX.tr("Add cue"))
    p = panel(ctx)
    if p is not None:
        p.selected = item
        p.reload()
        p.edit_selected()
    return item


@action("captions.split", "Split cue at the playhead")
def split(ctx, item=0, at=None):
    """Cut the cue under the playhead in two there, its words shared by time."""
    e = ctx.engine
    tid = the_track(ctx)
    at = playhead(ctx) if at is None else int(at)
    c = next((c for c in cues(e, tid) if c["item"] == int(item)), None) if item else cue_at(e, tid, at)
    if c is None:
        raise RuntimeError(TX.tr("no cue under the playhead to split"))
    second = e.split_caption(c["item"], at, label=TX.tr("Split cue"))
    p = panel(ctx)
    if p is not None:
        p.selected = second
        p.reload()
    return second


@action("captions.join", "Join cue with the next")
def join(ctx, item=0):
    """Make the chosen cue (or the one under the playhead) and the one after it one cue."""
    e = ctx.engine
    tid = the_track(ctx)
    first = selected_cue(ctx, item)
    rows = cues(e, tid)
    k = next((i for i, c in enumerate(rows) if c["item"] == first), None)
    if k is None or k + 1 >= len(rows):
        raise RuntimeError(TX.tr("no cue after this one to join"))
    joined = e.join_captions([first, rows[k + 1]["item"]], label=TX.tr("Join cues"))
    p = panel(ctx)
    if p is not None:
        p.selected = joined
        p.reload()
    return joined


def _nudge(ctx, side, frames, item=0):
    e = ctx.engine
    tid = the_track(ctx)
    cid = selected_cue(ctx, item)
    c = next((c for c in cues(e, tid) if c["item"] == cid), None)
    if c is None:
        raise RuntimeError(TX.tr("no such cue"))
    f = frame_of(ctx)
    at = c["start"] if side == "in" else c["end"]
    e.trim([(tid, at, side)], frames * f, label=TX.tr("Nudge cue"), overwrite=True)
    p = panel(ctx)
    if p is not None:
        p.reload()


@action("captions.in_earlier", "Nudge cue in a frame earlier")
def in_earlier(ctx, item=0):
    """Start the chosen cue a frame sooner."""
    _nudge(ctx, "in", -1, item)


@action("captions.in_later", "Nudge cue in a frame later")
def in_later(ctx, item=0):
    """Start the chosen cue a frame later."""
    _nudge(ctx, "in", 1, item)


@action("captions.out_earlier", "Nudge cue out a frame earlier")
def out_earlier(ctx, item=0):
    """End the chosen cue a frame sooner."""
    _nudge(ctx, "out", -1, item)


@action("captions.out_later", "Nudge cue out a frame later")
def out_later(ctx, item=0):
    """End the chosen cue a frame later."""
    _nudge(ctx, "out", 1, item)


@action("captions.set", "Change cue")
def set_cue(ctx, item=0, **fields):
    """Change a cue: its text, speaker, style, place [x, y] (None: its style's), sound
    description, italics. One undo step."""
    cid = selected_cue(ctx, item)
    what = "text" if set(fields) == {"text"} else next(iter(fields), "cue")  # not text: the field's name
    ctx.engine.set_caption(cid, label=TX.tr("Change cue {what}", what=what), **fields)
    p = panel(ctx)
    if p is not None:
        p.reload()


@action("captions.edit_text", "Edit cue text")
def edit_text(ctx, item=0):
    """Open the chosen cue's text to type into, in the Captions panel (Ctrl+Enter keeps
    it, Esc puts it back)."""
    show(ctx)
    p = panel(ctx)
    if p is not None:
        if item:
            p.selected = int(item)
        elif not p.selected and p.rows:
            at = playhead(ctx)
            p.selected = next((c["item"] for c in p.rows if c["start"] <= at < c["end"]), p.rows[0]["item"])
        p.edit_selected()


@action("captions.remove", "Remove cue")
def remove(ctx, item=0):
    """Take the chosen cue off its track, leaving its time empty. One undo step."""
    e = ctx.engine
    tid = the_track(ctx)
    cid = selected_cue(ctx, item)
    c = next((c for c in cues(e, tid) if c["item"] == cid), None)
    if c is None:
        raise RuntimeError(TX.tr("no such cue"))
    e.lift([tid], c["start"], c["end"], label=TX.tr("Remove cue"))
    p = panel(ctx)
    if p is not None:
        p.selected = 0
        p.reload()


@action("captions.conform", "Conform to the standard")
def conform(ctx, track=0, standard=""):
    """Keep the caption track to its broadcast standard as far as can be without losing a
    word: lines broken again, a cue too long for two lines split, short cues held longer,
    gaps opened, starts and ends put on shot changes. What still breaks it is listed.
    One undo step."""
    tid = the_track(ctx, track)
    r = ctx.engine.conform_captions(tid, standard=standard)
    shell_of(ctx).say((TX.tr("Conformed to {standard}", standard=standard_name(r['standard'])) if r["changed"] else TX.tr("Conformed to {standard}: nothing to change", standard=standard_name(r['standard'])))
                      + ("; " + TX.tr("{count} still to look at", count=len(r['report'])) if r["report"] else ""))
    say_report(ctx, TX.tr("Conform"), r["report"])
    return r


@action("captions.standard", "Caption standard")
def set_standard(ctx, track=0, standard="us_broadcast"):
    """Choose the caption track's broadcast standard (US broadcast, UK broadcast or
    streaming): what its cues are checked against. Nothing is changed until Conform."""
    if standard not in dict(STANDARDS):
        raise RuntimeError(TX.tr("no caption standard {standard}", standard=repr(standard)))
    tid = the_track(ctx, track)
    ctx.engine.set_property(tid, STANDARD, standard)
    p = panel(ctx)
    if p is not None:
        p.reload()


@action("captions.track_style", "Caption track style")
def set_track_style(ctx, track=0, style="default"):
    """Choose the style the caption track's cues are drawn in (a cue's own style wins)."""
    tid = the_track(ctx, track)
    ctx.engine.set_property(tid, TRACK_STYLE, style, remove=style in ("", "default"))
    p = panel(ctx)
    if p is not None:
        p.reload()


@action("captions.language", "Caption track language")
def set_language(ctx, track=0, language="en-US"):
    """Set the caption track's language (a BCP 47 tag, as caption files carry it)."""
    tid = the_track(ctx, track)
    ctx.engine.set_property(tid, LANGUAGE, language)
    p = panel(ctx)
    if p is not None:
        p.reload()


@action("captions.import", "Import captions…")
def import_file(ctx, path="", sequence=0, track=0):
    """Read an SRT, WebVTT, SBV or SCC file onto a new caption track of the record
    sequence (its times converted to the sequence's rate). One undo step."""
    e = ctx.engine
    seq = sequence or record_sequence(ctx)
    if not seq:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    if not path:
        path = choosers.file(ctx, TX.tr("Import captions"), None, TX.tr("Caption files (*.srt *.vtt *.sbv *.scc)"))
        if not path:
            return None
    r = e.import_captions(seq, path, track=int(track or 0), label=TX.tr("Import captions"))
    shell_of(ctx).say(TX.tr("{count} cues read from {file}", count=r['cues'], file=os.path.basename(path)))
    show(ctx, track=r["track"])
    say_report(ctx, TX.tr("Import"), r.get("report") or [])
    return r["track"]


@action("captions.export", "Export captions…")
def export_file(ctx, track=0, path="", format="", speakers=None, styling=None, ask=True):
    """Write a caption track as SRT, WebVTT, SCC (CEA-608 for broadcast), TTML (IMSC1) or
    SBV. Asks first (Export captions…); cues SCC had to break again are listed after."""
    e = ctx.engine
    tid = the_track(ctx, track)
    seq = record_sequence(ctx)
    s = {"format": last(e).get("format", "srt"), "speakers": False, "styling": True, "path": path, "track": tid}
    s.update({k: v for k, v in dict(format=format, speakers=speakers, styling=styling).items() if v not in ("", None)})
    if not s["path"]:
        from editbrain_shell import output as O
        try:
            name = O.sequence_info(e, seq)["name"]
        except Exception:  # noqa: BLE001
            name = "captions"
        s["path"] = os.path.join(_actx(ctx).status().output_folder or os.path.expanduser("~/Movies" if sys.platform == "darwin" else "~/Videos"), f"{name}.{s['format']}")
    if ask:
        got = ask_box(ctx, ExportBox, seq, s)
        if got is None:
            return None
        s.update(got)
    r = e.export_captions(int(s["track"]), s["path"], format=s["format"], strip_styling=not s["styling"], speakers=bool(s["speakers"]))
    keep_last(e, format=s["format"])
    shell_of(ctx).say(TX.tr("{count} cues written to {file}", count=r['cues'], file=os.path.basename(r['path'])) + ("; " + TX.tr("{count} re-broken", count=len(r['report'])) if r["report"] else ""))
    say_report(ctx, TX.tr("Export"), r["report"])
    return r["path"]


@action("captions.styles", "Caption styles…")
def styles(ctx, style=""):
    """Edit the project's caption styles: font, size, color, outline, shadow, box and
    place. How cues read is the track's standard; a style says how they look."""
    box = StylesBox(ctx, style)
    sh = shell_of(ctx)
    if getattr(sh, "answers", None):  # a check: shown, not waited on
        box.show()
        return box
    box.exec()
    p = panel(ctx)
    if p is not None:
        p.reload()
    return None


@action("window.captions", "Captions")
def show(ctx, track=0):
    """Show the Captions panel: a caption track's cues, to read, edit and keep to its
    broadcast standard."""
    sh = shell_of(ctx)
    sh.open_panel({"id": "captions", "kind": "captions", "title": TX.tr_later("Captions"), "args": {}}, next_to="transcript" if "transcript" in getattr(sh, "widgets", {}) else None)
    p = panel(ctx)
    if p is not None and track:
        p.track = int(track)
        p.reload()


# A cue dragged on the record monitor: the Captions panel's chosen
# cue, while the playhead is on it and the picture still, moves where it is dragged (its
# place, editbrain.position: the bottom center of its lines, fractions of the frame), the
# title-safe guide shown meanwhile; one undo step.

_drag = {}


def _canvas(sh):
    from editbrain_shell import actions as A
    m = A.Context(sh).monitor("record")
    return (m.canvas_width or 1920, m.canvas_height or 1080), m.guides_json


def _fraction(w, pos, canvas):
    cw, ch = canvas
    dpr = w.devicePixelRatioF()
    W, H = w.width() * dpr, w.height() * dpr
    s = min(W / cw, H / ch)
    x0, y0 = (W - cw * s) / 2, (H - ch * s) / 2
    return ((pos.x() * dpr - x0) / s / cw, (pos.y() * dpr - y0) / s / ch)


def mouse(sh, w, ev):
    """A mouse event on the record monitor's picture: True if a cue's drag took it."""
    Ty = QtCore.QEvent.Type
    t = ev.type()
    p = panel(sh)
    if p is None or not p.selected or sh.monitor_states["record"].moving:
        return False
    c = p.cue(p.selected)
    at = playhead(sh)
    if c is None or not (c["start"] <= at < c["end"]):
        return False
    if t == Ty.MouseButtonPress and ev.button() == QtCore.Qt.MouseButton.LeftButton:
        canvas, guides = _canvas(sh)
        fx, fy = _fraction(w, ev.position(), canvas)
        style = next((s for s in sh.engine.caption_styles() if s["id"] == (c.get("style") or p.info.get("style") or "default")), {})
        x, y = c.get("position") or (0.5, 1.0 - float(style.get("margin", 0.1)))
        size = float(style.get("size", 0.045))
        # Its lines: about the standard's characters wide, two lines tall, bottom center at (x, y).
        half_w = min(0.45, 0.6 * size * p.standard().get("max_chars", 32) * canvas[1] / canvas[0] / 2 + 0.02)
        if abs(fx - x) <= half_w and y - 2.6 * size <= fy <= y + 0.3 * size:
            _drag.update(item=c["item"], grab=(fx - x, fy - y), canvas=canvas, guides=guides, moved=False)
            return True
        return False
    if not _drag:
        return False
    if t == Ty.MouseMove:
        fx, fy = _fraction(w, ev.position(), _drag["canvas"])
        nx = min(max(fx - _drag["grab"][0], 0.0), 1.0)
        ny = min(max(fy - _drag["grab"][1], 0.0), 1.0)
        if not _drag["moved"]:
            _drag["moved"] = True
            sh.engine.begin(TX.tr("Move cue"), preview=True)
            try:
                sh.engine.set_monitor_guides("record", safe="90/80")
            except Exception:  # noqa: BLE001
                pass
        sh.engine.set_caption(_drag["item"], label=TX.tr("Move cue"), position=[round(nx, 4), round(ny, 4)])
        return True
    if t == Ty.MouseButtonRelease:
        d = dict(_drag)
        _drag.clear()
        if d.get("moved"):
            try:
                sh.engine.commit()
            finally:
                import json as _json
                g = _json.loads(d["guides"]) if d.get("guides") else {}
                try:
                    sh.engine.set_monitor_guides("record", safe=g.get("safe", ""), centre=bool(g.get("centre")), aspect=g.get("aspect", ""), mask=g.get("mask", ""))
                except Exception:  # noqa: BLE001
                    pass
            p.reload()
        return True
    return t == Ty.MouseButtonDblClick


# The dialogs.

def ask_box(ctx, cls, seq, settings):
    """A dialog's answers (its values, or None for Cancel); a check answers it through
    Shell.answers (a dict of values, or None)."""
    sh = shell_of(ctx)
    if getattr(sh, "answers", None):
        got = sh.answers.pop(0)
        return None if got is None else dict(got)
    box = cls(ctx, seq, settings)
    return box.values() if box.exec() == QtWidgets.QDialog.DialogCode.Accepted else None


class Box(QtWidgets.QDialog):
    """A dialog of the guide's: radius_l, space_5 round its content, one primary on the
    right, Cancel left of it."""

    def __init__(self, ctx, title, primary):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx if hasattr(ctx, "theme") else CT.ShellCtx(shell_of(ctx))
        self.setWindowTitle(title)
        t = self.ctx.theme
        self.lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_5"))
        self.lay.setContentsMargins(m, m, m, m)
        self.lay.setSpacing(int(t.size("space_4")))
        head = QtWidgets.QLabel(title.rstrip("…"))
        head.setFont(t.font("heading"))
        self.lay.addWidget(head)
        self.form = QtWidgets.QFormLayout()
        self.form.setSpacing(int(t.size("space_3")))
        self.form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.lay.addLayout(self.form)
        self.lay.addStretch(1)
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(int(t.size("space_2")))
        self.foot_note = CT.dim(QtWidgets.QLabel())
        foot.addWidget(self.foot_note, 1)
        cancel = CT.Button(self.ctx, TX.tr("Cancel"), key=False, on_click=self.reject)
        self.ok = CT.Button(self.ctx, primary, kind="primary", key=False, on_click=self.accept)
        self.ok.setDefault(True)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        self.lay.addLayout(foot)
        self.setMinimumWidth(440)

    def section(self, text):
        self.form.addRow(CT.heading(QtWidgets.QLabel(text), self.ctx.theme))

    def note(self, text=""):
        lab = CT.dim(QtWidgets.QLabel(text))
        lab.setWordWrap(True)
        self.form.addRow(lab)
        return lab

    def chooser(self, items, value):
        """A choice from a list: a button that opens a menu (no combo box in the guide)."""
        b = CT.Button(self.ctx, "", key=False)
        b.items, b.value = list(items), value

        def shown():
            b.setText(dict(b.items).get(b.value, str(b.value)) + "  ▾")

        def open_menu():
            m = M.Menu(self.ctx, "captions", "", help="panel/captions")
            for k, label in b.items:
                m.do(label, lambda k=k: (setattr(b, "value", k), shown(), self.changed()), checked=k == b.value)
            m.exec(b.mapToGlobal(QtCore.QPoint(0, b.height())))

        b.clicked.connect(open_menu)
        shown()
        return b

    def changed(self):
        pass


class MakeBox(Box):
    """Make captions: from where, onto which track, the language and purpose, the standard
    (its rules said under it), and how speakers and shot changes break cues."""

    def __init__(self, ctx, seq, s):
        super().__init__(ctx, TX.tr("Make captions"), TX.tr("Make"))
        e = shell_of(ctx).engine
        self.note(TX.tr("Cues from the transcript of what is cut in, kept to a broadcast standard. What can't keep to it is listed when they're made."))
        self.section(TX.tr("From"))
        self.range = CT.Segmented(self.ctx, [("marks", TX.tr("In to out")), ("whole", TX.tr("Whole sequence"))], s["range"])
        self.form.addRow(TX.tr("Range"), self.range)
        tracks = [(0, TX.tr("A new caption track"))] + [(t["id"], track_title(t)) for t in caption_tracks(e, seq)]
        self.track = self.chooser(tracks, s.get("track") or 0)
        self.form.addRow(TX.tr("Onto"), self.track)
        self.language = self.chooser([(k, TX.tr(n)) for k, n in LANGUAGES], s["language"])
        self.form.addRow(TX.tr("Language"), self.language)
        self.purpose = CT.Segmented(self.ctx, [(k, TX.tr(n)) for k, n in PURPOSES], s["purpose"])
        self.form.addRow(TX.tr("Purpose"), self.purpose)
        self.section(TX.tr("Standard"))
        self.standard = CT.Segmented(self.ctx, [(k, TX.tr(n)) for k, n in STANDARDS], s["standard"], on_change=lambda _k: self.changed())
        self.form.addRow(self.standard)
        self.rules = self.note()
        self.section(TX.tr("Breaking"))
        self.speaker = CT.Segmented(self.ctx, [("dash", TX.tr("Dash")), ("name", TX.tr("Name")), ("none", TX.tr("Nothing"))], s["speaker"])
        self.form.addRow(TX.tr("Speaker change"), self.speaker)
        self.cuts = CT.Toggle(self.ctx, TX.tr("End a cue at a picture edit"), bool(s["break_at_cuts"]))
        self.form.addRow(TX.tr("At shot changes"), self.cuts)
        self.standards = {}
        try:
            got = e.captions(caption_tracks(e, seq)[0]["id"]) if caption_tracks(e, seq) else None
            self.standards = {x["id"]: x for x in (got or {}).get("standards", [])}
        except Exception:  # noqa: BLE001
            pass
        self.changed()

    def changed(self):
        sid = self.standard.value()
        x = self.standards.get(sid)
        if x:
            speed = TX.tr("{count} characters a second", count=f"{x['max_cps']:.0f}") if x.get("max_cps") else TX.tr("{count} words a minute", count=f"{x['max_wpm']:.0f}")
            self.rules.setText(" · ".join([TX.tr("{count} characters a line", count=x['max_chars']), TX.tr("{count} lines", count=x['max_lines']), speed,
                                           TX.tr("{low} to {high} s on screen", low=f"{x['min_seconds']:g}", high=f"{x['max_seconds']:g}"),
                                           TX.tr("{count} frames between cues", count=x['min_gap_frames']),
                                           TX.tr("on shot changes within {count} frames", count=x['snap_frames']), TX.tr("inside title-safe")]))
        else:
            self.rules.setText({"us_broadcast": TX.tr("FCC caption quality, CEA-608: 32 characters a line, 2 lines, 20 characters a second, 1 to 6 s."),
                                "uk_broadcast": TX.tr("Ofcom: 37 characters a line, 2 lines, 180 words a minute, 1 to 7 s."),
                                "streaming": TX.tr("42 characters a line, 2 lines, 20 characters a second, 5/6 to 7 s.")}.get(sid, ""))

    def values(self):
        return {"range": self.range.value(), "track": self.track.value, "language": self.language.value, "purpose": self.purpose.value(),
                "standard": self.standard.value(), "speaker": self.speaker.value(), "break_at_cuts": self.cuts.isChecked()}


class ExportBox(Box):
    """Export captions: the track, the format (what it suits said under it), speakers and
    styling, the file; whether the track keeps to its standard, said before."""

    def __init__(self, ctx, seq, s):
        super().__init__(ctx, TX.tr("Export captions"), TX.tr("Export"))
        self.e = shell_of(ctx).engine
        self.track = self.chooser([(t["id"], track_title(t)) for t in caption_tracks(self.e, seq)], s["track"])
        self.form.addRow(TX.tr("Track"), self.track)
        self.format = CT.Segmented(self.ctx, FORMATS, s["format"], on_change=lambda _k: self.changed())
        self.form.addRow(TX.tr("Format"), self.format)
        self.about = self.note()
        self.speakers = CT.Toggle(self.ctx, TX.tr("Before each change of speaker"), bool(s["speakers"]))
        self.form.addRow(TX.tr("Speaker names"), self.speakers)
        self.styling = CT.Toggle(self.ctx, TX.tr("Keep italics and places"), bool(s["styling"]))
        self.form.addRow(TX.tr("Styling"), self.styling)
        row = QtWidgets.QHBoxLayout()
        self.path = QtWidgets.QLineEdit(s["path"])
        choose = CT.Button(self.ctx, TX.tr("Choose…"), key=False, on_click=self.choose)
        row.addWidget(self.path, 1)
        row.addWidget(choose)
        self.form.addRow(TX.tr("File"), row)
        self.state = CT.Banner(self.ctx, "", "", tone="ok")
        self.state.text.setWordWrap(True)
        self.form.addRow(self.state)
        self.changed()

    def choose(self):
        got = choosers.file(self.ctx, TX.tr("Export captions"), self.path.text(), save=True, over=self)
        if got:
            self.path.setText(got)

    def changed(self):
        fmt = self.format.value()
        note = FORMAT_NOTES.get(fmt)
        self.about.setText(TX.tr(note) if note else "")
        p = self.path.text()
        if p:
            self.path.setText(os.path.splitext(p)[0] + "." + fmt)
        try:
            got = self.e.captions(self.track.value)
            warned = sum(1 for c in got["cues"] if c["warnings"])
            name = standard_name(got.get("standard"))
            if warned:
                self.state.set_tone("warn")
                self.state.set_text(TX.tr("{count} cues break {name}", count=warned, name=name), TX.tr("They are written as they are: Conform first to fix them."))
            else:
                self.state.set_tone("ok")
                self.state.set_text(TX.tr("The track keeps to {name}", name=name), TX.tr("{count} cues, none warned of.", count=len(got['cues'])))
        except Exception:  # noqa: BLE001
            self.state.hide()

    def values(self):
        return {"track": self.track.value, "format": self.format.value(), "speakers": self.speakers.isChecked(), "styling": self.styling.isChecked(),
                "path": self.path.text().strip()}


class StylesBox(QtWidgets.QDialog):
    """The project's caption styles: the list on the left (New style under it), the
    chosen one's look on the right over a preview, its rows the Titler's kind (name ·
    slider · number · unit). Each change is kept at once (SetCaptionStyle)."""

    def __init__(self, ctx, style=""):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx if hasattr(ctx, "theme") else CT.ShellCtx(shell_of(ctx))
        self.e = shell_of(ctx).engine
        self.setWindowTitle(TX.tr("Caption styles"))
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_5"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_4")))
        head = QtWidgets.QLabel(TX.tr("Caption styles"))
        head.setFont(t.font("heading"))
        lay.addWidget(head)
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(int(t.size("space_4")))
        left = QtWidgets.QVBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.setFixedWidth(int(t.size("row_h")) * 6)
        self.list.currentRowChanged.connect(lambda _r: self.show_style())
        left.addWidget(self.list, 1)
        left.addWidget(CT.Button(self.ctx, TX.tr("New style"), key=False, on_click=self.new_style))
        body.addLayout(left)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(int(t.size("space_2")))
        self.preview = Preview(self.ctx)
        right.addWidget(self.preview)
        right.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Text")), t))
        self.font_b = CT.Button(self.ctx, "", key=False, on_click=self.font_menu)
        fr = QtWidgets.QHBoxLayout()
        fr.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Font"))))
        fr.addWidget(self.font_b, 1)
        right.addLayout(fr)
        self.rows = {}
        for key, name, lo, hi, unit, dec, k in (("size", TX.tr("Size"), 2, 15, "%", 1, 100), ("outline", TX.tr("Outline"), 0, 1, "", 2, 1), ("shadow", TX.tr("Shadow"), 0, 1, "", 2, 1)):
            self.rows[key] = (CT.ParamRow(self.ctx, name, lo, hi, lo, lo, unit, dec, on_change=lambda v, f, key=key, k=k: self.set_value(key, v / k, f)), k)
            right.addWidget(self.rows[key][0])
        cr = QtWidgets.QHBoxLayout()
        cr.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Color"))))
        self.colour_b = CT.Button(self.ctx, "", key=False, on_click=lambda: self.pick_colour("colour"))
        cr.addWidget(self.colour_b, 1)
        right.addLayout(cr)
        right.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Box")), t))
        self.box = CT.Toggle(self.ctx, TX.tr("Box behind the text"), True, lambda v: self.set_value("box", bool(v), True))
        right.addWidget(self.box)
        self.rows["box_opacity"] = (CT.ParamRow(self.ctx, TX.tr("Opacity"), 0, 100, 60, 60, "%", 0, on_change=lambda v, f: self.set_value("box_opacity", v / 100, f)), 100)
        right.addWidget(self.rows["box_opacity"][0])
        right.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Place")), t))
        self.rows["margin"] = (CT.ParamRow(self.ctx, TX.tr("From foot"), 0, 40, 10, 10, "%", 0, on_change=lambda v, f: self.set_value("margin", v / 100, f)), 100)
        right.addWidget(self.rows["margin"][0])
        self.safe = CT.dim(QtWidgets.QLabel(TX.tr("Below 10 % is outside title-safe: cues are warned of.")))
        self.safe.setWordWrap(True)
        right.addWidget(self.safe)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)
        foot = QtWidgets.QHBoxLayout()
        self.remove_b = CT.Button(self.ctx, TX.tr("Remove style"), kind="danger", key=False, on_click=self.remove_style)
        foot.addWidget(self.remove_b)
        foot.addStretch(1)
        done = CT.Button(self.ctx, TX.tr("Done"), kind="primary", key=False, on_click=self.accept)
        done.setDefault(True)
        foot.addWidget(done)
        lay.addLayout(foot)
        self.setMinimumSize(600, 560)
        self.filling = False
        self.styles = []
        self.load(style)

    def load(self, choose=""):
        try:
            self.styles = self.e.caption_styles()
        except Exception:  # noqa: BLE001
            self.styles = []
        self.list.blockSignals(True)
        self.list.clear()
        for st in self.styles:
            self.list.addItem(st.get("name") or st.get("id"))
        self.list.blockSignals(False)
        k = next((i for i, st in enumerate(self.styles) if st.get("id") == choose), 0)
        if self.styles:
            self.list.setCurrentRow(k)
        self.show_style()

    def current(self):
        r = self.list.currentRow()
        return self.styles[r] if 0 <= r < len(self.styles) else None

    def show_style(self):
        st = self.current()
        if st is None:
            return
        self.filling = True
        try:
            self.font_b.setText((st.get("font") or "Noto Sans") + "  ▾")  # not text
            for key, (row, k) in self.rows.items():
                row.set_value(float(st.get(key, 0.0)) * k) if hasattr(row, "set_value") else None
            self.colour_b.setText(st.get("colour") or "white")
            self.box.setChecked(bool(st.get("box", True)))
            self.remove_b.setEnabled(st.get("id") != "default")
            self.safe.setVisible(float(st.get("margin", 0.1)) < 0.1 - 1e-6)
        finally:
            self.filling = False
        self.preview.style = st
        self.preview.update()

    def set_value(self, key, value, final=True):
        st = self.current()
        if st is None or self.filling:
            return
        st[key] = value
        self.preview.style = st
        self.preview.update()
        self.safe.setVisible(float(st.get("margin", 0.1)) < 0.1 - 1e-6)
        if final:
            try:
                self.e.set_caption_style({k: v for k, v in st.items()})
            except Exception as ex:  # noqa: BLE001
                shell_of(self.ctx).say(TX.tr("Caption styles: {problem}", problem=ex))

    def font_menu(self):
        m = M.Menu(self.ctx, "captions", TX.tr("Font"), help="panel/captions")
        now = (self.current() or {}).get("font", "Noto Sans")
        for f in ("Noto Sans", "Inter", "Roboto", "Open Sans", "Source Sans 3", "Lato", "Atkinson Hyperlegible"):  # not text
            m.do(f, lambda f=f: (self.set_value("font", f), self.show_style()), checked=f == now)
        m.exec(self.font_b.mapToGlobal(QtCore.QPoint(0, self.font_b.height())))

    def pick_colour(self, key):
        st = self.current() or {}
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(st.get(key) or "white"), self, TX.tr("Caption color"))
        if c.isValid():
            self.set_value(key, c.name())
            self.show_style()

    def new_style(self):
        n = len(self.styles)
        sid = f"style{n}"
        while any(s.get("id") == sid for s in self.styles):
            n += 1
            sid = f"style{n}"
        self.e.set_caption_style({"id": sid, "name": TX.tr("Style {n}", n=n)})
        self.load(sid)

    def remove_style(self):
        """The chosen style taken away (the button, and Delete in the list): asked first,
        since a project's styles are a setting, not an undo step."""
        st = self.current()
        if st is None or st.get("id") == "default":
            return
        if shell_of(self.ctx).ask(f"Remove the style {st.get('name') or st['id']}? Cues set in it show in the default style. This can't be undone.",
                                  {"remove": "Remove"}) != "remove":
            return
        self.e.set_caption_style({"id": st["id"]}, remove=True)
        self.load()

    def keyPressEvent(self, e):
        if e.key() in (QtCore.Qt.Key.Key_Delete, QtCore.Qt.Key.Key_Backspace) and self.list.hasFocus():
            self.remove_style()
            return
        super().keyPressEvent(e)


class Preview(QtWidgets.QWidget):
    """A caption in a style over a gray frame (a picture's own colors: content)."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.style = ctx, {}
        self.setFixedHeight(int(ctx.theme.size("row_h")) * 5)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        g = QtGui.QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, self.ctx.theme.color("line_strong"))  # a stand-in for a picture
        g.setColorAt(1, self.ctx.theme.color("sunken"))
        p.fillRect(self.rect(), g)
        st = self.style or {}
        f = QtGui.QFont(st.get("font") or "Noto Sans")
        f.setPixelSize(max(6, int(self.height() * float(st.get("size", 0.045)) * 1.6)))
        f.setItalic(False)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        text = TX.tr("They said it would open at nine,")
        w, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
        x = (self.width() - w) / 2
        y = self.height() * (1 - float(st.get("margin", 0.1))) - h
        if st.get("box", True):
            c = QtGui.QColor(st.get("box_colour") or "black")
            c.setAlphaF(float(st.get("box_opacity", 0.6)))
            p.fillRect(QtCore.QRectF(x, y, w, h), c)
        p.setPen(QtGui.QColor(st.get("colour") or "white"))
        p.drawText(QtCore.QRectF(x, y, w, h), QtCore.Qt.AlignmentFlag.AlignCenter, text)
