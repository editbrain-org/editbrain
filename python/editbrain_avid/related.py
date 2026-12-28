"""Bringing in a bin (docs/avid-conversion.md, Bringing in a bin): a bin, the bins related
to it, and the clips they need, chosen from a project's bin index.

The bin index records, for every bin in the project, the clips and sequences it shows and
what each clip and sequence in it refers to directly. It is kept in the work folder by
path, size and modified time, so only bins changed since are read again.

A selection is:
- the chosen bins, whole;
- the related bins, whole: every bin that shows a clip the chosen bins' items refer to
  directly (a sequence's cuts, every angle of a group, a subclip's master clip);
- the clips those bins' clips need to play and that none of them shows (a group's
  subclips from a dailies bin, say): each brought in alone, into the bin that shows it,
  which is not brought in whole.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import editbrain_avid as TX

from .bins import read_bin
from .model import Bin, Clip, Cut, Effect, Event, Group, Nested, Sequence
from .project import find_bins
from .types import ClipId

VERSION = 2  # 2: a group refers to its angles' clips


@dataclass
class BinEntry:
    path: str
    size: int
    mtime_ns: int
    shown: list[ClipId] = field(default_factory=list)
    names: dict[ClipId, str] = field(default_factory=dict)  # shown items' names
    refs: dict[ClipId, list[ClipId]] = field(default_factory=dict)  # every item's direct references
    error: str | None = None


def clip_refs(c: Clip) -> list[ClipId]:
    return sorted({t.source for t in c.tracks if t.source is not None} | {a.clip for a in c.angles})


def sequence_refs(s: Sequence) -> list[ClipId]:
    out: set[ClipId] = set()

    def walk(events: tuple[Event, ...]) -> None:
        for e in events:
            if isinstance(e, Cut) and e.clip is not None:
                out.add(e.clip)
            elif isinstance(e, Effect):
                walk(e.inputs)
            elif isinstance(e, Group):
                walk(e.angles)
            elif isinstance(e, Nested):
                walk(e.events)

    for t in s.tracks:
        walk(t.events)
    return sorted(out)


def entry_of(b: Bin, size: int, mtime_ns: int) -> BinEntry:
    e = BinEntry(b.path, size, mtime_ns, error=b.error)
    for c in b.clips.values():
        e.refs[c.clip_id] = clip_refs(c)
        if c.shown:
            e.shown.append(c.clip_id)
            e.names[c.clip_id] = c.name
    for s in b.sequences.values():
        e.refs[s.clip_id] = sequence_refs(s)
        if s.shown:
            e.shown.append(s.clip_id)
            e.names[s.clip_id] = s.name
    return e


def _read_entry(args: tuple[str, str, int, int]) -> BinEntry:
    full, name, size, mtime = args
    return entry_of(read_bin(full, name), size, mtime)


@dataclass
class BinIndex:
    path: str
    project: str
    bins: dict[str, BinEntry] = field(default_factory=dict)

    @staticmethod
    def load(path: str, project: str) -> BinIndex:
        idx = BinIndex(path, project)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return idx
        if data.get("version") != VERSION or data.get("project") != os.path.realpath(project):
            return idx
        for d in data["bins"]:
            e = BinEntry(d["path"], d["size"], d["mtime_ns"],
                         [ClipId(x) for x in d["shown"]],
                         {ClipId(k): v for k, v in d["names"].items()},
                         {ClipId(k): [ClipId(x) for x in v] for k, v in d["refs"].items()},
                         d.get("error"))
            idx.bins[e.path] = e
        return idx

    def save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "project": os.path.realpath(self.project),
                       "bins": [e.__dict__ for e in self.bins.values()]}, f)
        os.replace(tmp, self.path)

    def scan(self, progress: Callable[[str], None] | None = None, workers: int = 8) -> tuple[int, int]:
        """Read the bins new or changed since the last scan; drop those gone. Returns
        (bins read, bins kept)."""
        names = find_bins(self.project)
        todo: list[tuple[str, str, int, int]] = []
        kept = 0
        for name in names:
            full = os.path.join(self.project, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            old = self.bins.get(name)
            if old is not None and old.size == st.st_size and old.mtime_ns == st.st_mtime_ns and old.error is None:
                kept += 1
            else:
                todo.append((full, name, st.st_size, st.st_mtime_ns))
        for gone in set(self.bins) - set(names):
            del self.bins[gone]
        # Parsing a bin is Python work, so bins are read in processes of their own.
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for i, e in enumerate(pool.map(_read_entry, todo, chunksize=4), 1):
                self.bins[e.path] = e
                if progress is not None and (i % 100 == 0 or i == len(todo)):
                    progress(TX.tr("indexed {n} of {total} bins", n=i, total=len(todo)))
                if i % 500 == 0:
                    self.save()
        self.save()
        return len(todo), kept

    def homes(self) -> dict[ClipId, list[str]]:
        """Each clip or sequence: the bins that show it."""
        out: dict[ClipId, list[str]] = {}
        for e in self.bins.values():
            for c in e.shown:
                out.setdefault(c, []).append(e.path)
        return out


@dataclass
class Selection:
    chosen: list[str]
    related: dict[str, int]  # bin: how many of the chosen bins' references it shows
    partial: dict[str, set[ClipId]]  # bin: the clips brought in alone from it
    homeless: set[ClipId]  # needed, shown in no bin (kept only inside other bins)
    not_whole: tuple[str, ...] = ()

    def whole(self) -> list[str]:
        return self.chosen + sorted(self.related)


# Never brought in whole, in any project: what the editors threw away.
NEVER_WHOLE = ("Trash",)  # not text


def held_back(path: str, not_whole: tuple[str, ...]) -> bool:
    """A bin under one of these folders is never brought in whole (copies, libraries)."""
    parts = path.split("/")[:-1]
    for folder in NEVER_WHOLE + not_whole:
        f = folder.strip("/").split("/")
        if parts[: len(f)] == f or (len(f) == 1 and f[0] in parts):
            return True
    return False


def select(index: BinIndex, chosen: list[str], not_whole: tuple[str, ...] = ()) -> Selection:
    """`not_whole`: folders whose bins are never brought in whole (but give the clips
    needed), relative to the project; a one-word folder matches at any depth."""
    homes = index.homes()
    refs: dict[ClipId, list[ClipId]] = {}
    for e in index.bins.values():
        for k, v in e.refs.items():
            refs.setdefault(k, v)
    direct: set[ClipId] = set()
    for b in chosen:
        e = index.bins[b]
        for c in e.shown:
            direct.update(e.refs.get(c, []))
    related: dict[str, int] = {}
    for c in direct:
        for b in homes.get(c, []):
            if b not in chosen and not held_back(b, not_whole):
                related[b] = related.get(b, 0) + 1
    whole = set(chosen) | set(related)
    # The clips the chosen bins use themselves, shown only in bins held back, are needed
    # like any other.
    need_direct = {c for c in direct if not any(b in whole for b in homes.get(c, []))}
    have: set[ClipId] = {c for b in whole for c in index.bins[b].shown}
    # What the whole bins' items need to play, followed all the way down.
    need: set[ClipId] = set()
    todo = [r for c in have for r in refs.get(c, [])] + sorted(need_direct)
    while todo:
        c = todo.pop()
        if c in need or c in have:
            continue
        need.add(c)
        todo.extend(refs.get(c, []))
    partial: dict[str, set[ClipId]] = {}
    homeless: set[ClipId] = set()
    for c in need:
        hs = homes.get(c)
        if hs:
            # From the original before a copy or the Trash.
            home = sorted(hs, key=lambda b: (held_back(b, not_whole), b))[0]
            partial.setdefault(home, set()).add(c)
        else:
            homeless.add(c)
    return Selection(list(chosen), related, partial, homeless, NEVER_WHOLE + not_whole)
