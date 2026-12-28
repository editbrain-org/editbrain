"""An Avid project folder: its bins, read into one model (docs/avid-conversion.md, Project
reader). The Attic (Avid's automatic bin backups), the trash's copies and the NAS's
snapshots are left out; nothing in the folder is written.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import editbrain_avid as TX

from .bins import read_bin
from .model import Bin, Project
from .types import ClipId

# Kept the same in editbrain_shell/avid_convert.py (its bin list).
SKIP_DIRS = {"Attic", "Unity Attic", "Avid Attic", "@Recently-Snapshot", "@Recycle",  # not text
             "$RECYCLE.BIN", "System Volume Information", "SearchData", "Statistics"}  # not text


def find_bins(folder: str, only: list[str] | None = None) -> list[str]:
    """The project's bins, relative to its folder and /-separated on every system (as
    reports and plans name them), in folder order. `only` keeps the bins
    whose relative path or name matches one of them (Converting some bins)."""
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and "Attic" not in d
                             and not d.startswith("@"))
        for n in sorted(filenames):
            if n.lower().endswith(".avb") and not n.startswith("._"):
                out.append(os.path.relpath(os.path.join(dirpath, n), folder).replace(os.sep, "/"))
    if only:
        wanted = [w.lower() for w in only]
        out = [b for b in out if any(w == b.lower() or w == os.path.basename(b).lower()
                                     or w == os.path.splitext(os.path.basename(b))[0].lower()
                                     or b.lower().startswith(w.rstrip("/") + "/")
                                     for w in wanted)]
    return out


def read_project(folder: str, only: list[str] | None = None,
                 progress: Callable[[str], None] | None = None, threads: int = 4,
                 names: list[str] | None = None,
                 partial: dict[str, set[ClipId]] | None = None) -> Project:
    """The bins `only` matches (all of them without it), or exactly `names`, and with
    them `partial`'s bins, keeping only the clips given for each."""
    p = Project(folder=folder)
    partial = {k: v for k, v in (partial or {}).items() if names is None or k not in names}
    if names is None:
        names = find_bins(folder, only)
    whole = set(names)
    names = names + sorted(partial)

    def one(name: str) -> Bin:
        return read_bin(os.path.join(folder, name), name)

    with ThreadPoolExecutor(max_workers=threads) as pool:
        for i, b in enumerate(pool.map(one, names), 1):
            keep = partial.get(b.path)
            if keep is not None and b.path not in whole:
                b.partial = True
                b.clips = {k: v for k, v in b.clips.items() if k in keep}
                b.sequences = {k: v for k, v in b.sequences.items() if k in keep}
            p.bins.append(b)
            if progress is not None and (i % 100 == 0 or i == len(names)):
                progress(TX.tr("read {n} of {total} bins", n=i, total=len(names)))
    return p
