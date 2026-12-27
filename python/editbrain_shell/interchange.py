"""Edit interchange's actions: a sequence sent to another edit system as OTIO, EDLs, FCP 7
XML or AAF, and another system's cut brought in as a sequence (the engine's
ExportInterchange and ImportInterchange). The Interchange panel (kinds/interchange.py) is their form; scripts
and the Assistant call them as they are."""

import os

from editbrain import text as TX
from .actions import action


def report_lines(report):
    """[(what, count, examples)] of a report as the engine gives it."""
    return [(n["what"], n.get("count", 1), n.get("examples") or []) for n in (report or {}).get("notes") or []]


def files_text(files):
    """The files written, short: the first few by name, then how many more."""
    names = [os.path.basename(f) for f in files]
    if len(names) <= 3:
        return ", ".join(names)
    return TX.tr("{first} and {count} sound files", first=names[0], count=len(names) - 1)


@action("interchange.export", "Send a sequence to another edit system")
def export(ctx, sequence=0, path="", format="", start_timecode="", drop_frame=False, tracks=(), sound="", handles=0.0):
    """Write `sequence` (the record monitor's if 0) to `path` as `format` ("otio", "edl",
    "xml" or "aaf"; by the extension if not given), its first frame at `start_timecode`
    (01:00:00:00 if not given), only `tracks` ("V1", "A2"...) if given. An AAF's `sound`
    is "embed" (inside it, the default), "beside" (WAV files in a folder next to it) or
    "link" (not carried), with `handles` seconds either side of each sound clip (2 if 0).
    Returns the engine's answer: the files and the report of what the format couldn't
    carry."""
    seq = sequence or ctx.shell.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("no sequence to send: put one in the record monitor, or give one"))
    if not path:
        raise RuntimeError(TX.tr("say where to write it"))
    from editbrain_shell import dialogue_hooks

    def ask(choice=""):
        return ctx.engine.export_interchange(seq, path, format=format, start_timecode=start_timecode, drop_frame=drop_frame, tracks=tracks,
                                             sound=sound, handles=float(handles or 0), unagreed_voices=choice)
    got = ask()
    go = dialogue_hooks.go_anyway(ctx, got, "Send it")  # not text: which button; synthetic speech in voices not agreed to: asked about first
    if go is False:
        return None
    if go:
        got = ask("go")
    notes = len(report_lines(got.get("report")))
    files = got.get("files") or []
    ctx.shell.say(TX.trn("Sent as {format}: {files} ({n} note in the Interchange panel)", "Sent as {format}: {files} ({n} notes in the Interchange panel)", notes, format=got.get('format', '').upper(), files=files_text(files))
                  if notes else TX.tr("Sent as {format}: {files}", format=got.get('format', '').upper(), files=files_text(files)))
    return got


@action("interchange.import", "Bring in a cut from another edit system")
def import_(ctx, path="", format="", rate=None, name="", bin=0, open=True):
    """Make the OTIO, EDL, FCP 7 XML or AAF at `path` into a new sequence of the project's
    clips (one undo step), named `name` (the file's own if not given), put in `bin` if
    given; an EDL needs its `rate` ([num, den]). With `open`, it goes in the record
    monitor. Returns the engine's answer: the sequence, how many placed, the clips missing
    and the report."""
    if not path:
        raise RuntimeError(TX.tr("say which file to bring in"))
    got = ctx.engine.import_interchange(path, format=format, rate=tuple(rate) if rate else None, name=name, bin=bin)
    seq = got.get("sequence")
    if open and seq:
        ctx.engine.set_monitor("record")
        ctx.engine.play_sequence(seq)
        ctx.engine.pause()
    missing = len(got.get("missing") or [])
    ctx.shell.say(TX.tr("Brought in {file}: {placed} placed, {missing} missing (red markers)", file=os.path.basename(path), placed=got.get('placed', 0), missing=missing) if missing else
                  TX.tr("Brought in {file}: {placed} placed", file=os.path.basename(path), placed=got.get('placed', 0)))
    return got

