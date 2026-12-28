"""Edits through the engine's sync rules, with what each did reported back.

The sync rules (sync locks, sync points, the conflict choice, linked pieces flagged when
they come apart, and sound joined to the sample) live in the engine and apply to every
client's edits; see docs/engine.md, Sync rules. Engine.insert, cut and the rest already
go through them. An Editor runs the same edits and returns an Outcome saying what they
did: warnings, and with preview=True every change the edit would make, or why it
would be refused, with nothing changed.

    from editbrain.sync import Editor
    ed = Editor(engine, sequence)
    ed.cut([v1, a1], start, end)           # sync locks keep the other tracks in step
    p = ed.insert(v1, at, media, source_in, dur, preview=True)
    p.changes, p.warnings, p.refused

A sync point ties a point on one track to a point on a reference track:
the engine's SetSyncPoint (Engine.set_sync_point, which Editor.set_sync_point sends) adds
the pair of "editbrain.sync_point" annotations, the point's "against" naming the
reference's id.
"""

import json
from dataclasses import dataclass, field

from editbrain import text as TX
from editbrain.client import Refused  # noqa: F401  (raised by the engine's refusals)
from editbrain.client import cmd

LINK = "editbrain.link"
OUT_OF_SYNC = "editbrain.out_of_sync"
LOCK = "editbrain.sync_lock"
CONFLICT = "editbrain.sync_conflict"
POINT = "editbrain.sync_point"
RULES = "editbrain.sync_rules"
CHOICES = ("refuse", "cut_through", "skip")


@dataclass
class Outcome:
    """What an edit did, or with preview=True would do."""
    changes: list = field(default_factory=list)  # the timeline changes (preview only)
    warnings: list = field(default_factory=list)
    refused: str = None
    result: object = None
    applied: bool = False


class Editor:
    """Ordinary edits of one sequence, reporting what the sync rules did."""

    def __init__(self, engine, sequence):
        self.engine = engine
        self.sequence = sequence

    def _run(self, preview, on_conflict, literal, **kind):
        name, msg = next(iter(kind.items()))
        msg.rules.CopyFrom(cmd.EditRules(preview=preview, on_conflict=on_conflict or "", literal=literal))
        r = self.engine.command(**kind)
        j = json.loads(r.result_json or "{}")
        result = j.get("source") or (r.created or j.get("created") or None)
        return Outcome(changes=j.get("changes", []), warnings=j.get("warnings", []), refused=j.get("refused"), result=result,
                       applied=not preview)

    def insert(self, track, at, media, source_in, dur, channel=0, props=None, label="insert", preview=False, on_conflict=None, literal=False):
        what = self.engine._placed(media, source_in, dur, channel, props)
        return self._run(preview, on_conflict, literal, insert=cmd.Insert(track=track, at=at, what=what, label=label))

    def overwrite(self, track, at, media, source_in, dur, channel=0, props=None, label="overwrite", preview=False, on_conflict=None, literal=False):
        what = self.engine._placed(media, source_in, dur, channel, props)
        return self._run(preview, on_conflict, literal, overwrite=cmd.Overwrite(track=track, at=at, what=what, label=label))

    def lift(self, tracks, start, end, label="lift", preview=False, on_conflict=None, sound=None, literal=False):
        """Lift [start, end) out of the tracks, leaving filler; sound tracks lift exactly
        sound=(start, end) if given."""
        e = self.engine
        return self._run(preview, on_conflict, literal, lift=cmd.Lift(to=end, label=label, **e._tracks(list(tracks)), **e._sound(sound), **{"from": start}))

    def cut(self, tracks, start, end, label="cut", preview=False, on_conflict=None, sound=None, literal=False):
        """Cut [start, end) out of the tracks and close up. With sound=(a, b), sound
        tracks join a to b to the sample."""
        e = self.engine
        return self._run(preview, on_conflict, literal, cut=cmd.Cut(to=end, label=label, **e._tracks(list(tracks)), **e._sound(sound), **{"from": start}))

    def edit_source(self, kind, media, tracks, source_in, dur, at, patch=None, precision=None, props=None, label=None,
                    preview=False, on_conflict=None, literal=False):
        """An insert or overwrite from a source through a patch (see Engine.edit_source).
        The result is {"placed", "left_out"}."""
        edit = dict(kind=kind, sequence=self.sequence, media=str(media), tracks=list(tracks), source_in=source_in, dur=dur, at=at,
                    patch=patch or {}, precision=precision, props=props or {})
        return self._run(preview, on_conflict, literal, edit_source=cmd.EditSource(edit_json=json.dumps(edit), label=label or self._from_source(kind)))

    @staticmethod
    def _from_source(kind):
        """The undo step's name when none is given."""
        if kind == "insert":
            return TX.tr("insert from source")
        if kind == "overwrite":
            return TX.tr("overwrite from source")
        return f"{kind} from source"  # not text: a kind there is no sentence for

    def set_sync_point(self, track, at, reference=None, label=None):
        """Tie time `at` on `track` to the same time on `reference` (by default the
        sequence's first video track), so it stays in line with it through edits.
        Returns the point's annotation id."""
        return self.engine.set_sync_point(track, at, reference or 0, label or TX.tr("set sync point"))

    def remove_sync_point(self, point, label=None):
        self.engine.remove_sync_point(point, label or TX.tr("remove sync point"))
