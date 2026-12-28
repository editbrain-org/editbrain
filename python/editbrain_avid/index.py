"""The media index (docs/avid-conversion.md, Media index): every MXF under the search roots,
read once and kept, keyed by path, size and modified time, so a rescan reads only new or
changed files.

Searching the roots for new files walks every folder on them (over 200,000 files on the
NAS, half an hour), so it is done when a root is new to the index or when asked. A survey
or plan otherwise checks only the files it needs (refresh): each still there, the same
size and modified time, or read again.

It is saved in the converter's own folder, never beside the media, and saved as it goes,
so a crawl stopped part way keeps what it read.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from fractions import Fraction

import editbrain_avid as TX

from .mxf import MediaFile, head_error, read_mxf
from .types import ClipId, EditRate, FileId, Kind, Units

# Not media: the NAS's snapshots and recycle bins (a snapshot holds a copy of every file
# under the same IDs), Windows' folders, Avid's own databases' folder bits.
SKIP_DIRS = {"@Recently-Snapshot", "@Recycle", "$RECYCLE.BIN", "System Volume Information",  # not text
             ".snapshot", "#recycle", ".Trashes", ".Spotlight-V100", ".fseventsd"}

VERSION = 2  # 2: damaged files told by their first bytes
SAVE_EVERY_S = 20.0


@dataclass
class MediaIndex:
    path: str  # where the index is kept
    files: dict[str, MediaFile] = field(default_factory=dict)  # by path
    searched: dict[str, str] = field(default_factory=dict)  # root: when last searched
    unchecked: set[str] = field(default_factory=set)  # read before damaged files were told

    @staticmethod
    def load(path: str) -> MediaIndex:
        idx = MediaIndex(path)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return idx
        if data.get("version") not in (1, VERSION):
            return idx
        idx.searched = {str(k): str(v) for k, v in (data.get("searched") or {}).items()}
        for d in data["files"]:
            m = _from_json(d)
            idx.files[m.path] = m
            if data["version"] == 1 and m.error is None:
                idx.unchecked.add(m.path)
        idx.unchecked |= {str(p) for p in data.get("unchecked") or [] if p in idx.files}
        return idx

    def check_heads(self, paths: Iterable[str] | None = None,
                    progress: Callable[[str], None] | None = None, threads: int = 8) -> int:
        """For files indexed before damaged files were told apart (version 1): look at the
        first bytes of each (of `paths` only, if given), and read again those damaged. On
        the NAS a file takes a fifth of a second however many are asked at once, so a plan
        looks only at the files it needs; the index command, at all. Returns how many were
        found damaged."""
        todo = sorted(self.unchecked if paths is None else self.unchecked & set(paths))
        found = 0
        last = time.monotonic()

        def look(p: str) -> MediaFile | None:
            old = self.files[p]
            # Version 2 also names alpha mattes and ProRes, which version 1 didn't.
            renamed = old.codec == "uncompressed" or old.codec.startswith("Avid resolution")
            if head_error(p, old.size) is not None or renamed:
                return read_mxf(p, old.size, old.mtime_ns)
            return None

        with ThreadPoolExecutor(max_workers=threads) as pool:
            for i, (p, m) in enumerate(zip(todo, pool.map(look, todo)), 1):
                if m is not None:
                    self.files[p] = m
                    found += m.error is not None
                self.unchecked.discard(p)
                if progress is not None and (i % 2000 == 0 or i == len(todo)):
                    progress(TX.tr("looked at the start of {n} of {total} media files", n=i, total=len(todo)))
                if time.monotonic() - last > SAVE_EVERY_S:
                    self.save()
                    last = time.monotonic()
        if todo:
            self.save()
        return found

    def save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "searched": self.searched, "unchecked": sorted(self.unchecked), "files": [_to_json(m) for m in self.files.values()]}, f)
        os.replace(tmp, self.path)

    def by_file_id(self) -> dict[FileId, list[MediaFile]]:
        out: dict[FileId, list[MediaFile]] = {}
        for m in self.files.values():
            if m.file_id is not None:
                out.setdefault(m.file_id, []).append(m)
        return out

    def scan(self, roots: list[str], progress: Callable[[str], None] | None = None,
             threads: int = 8) -> tuple[int, int]:
        """Read the MXFs under `roots` that are new or changed since the last scan; drop
        those gone. Returns (files read, files kept from before)."""
        seen: set[str] = set()
        todo: list[tuple[str, int, int]] = []
        kept = 0
        for path, size, mtime in _walk(roots):
            seen.add(path)
            old = self.files.get(path)
            if old is not None and old.size == size and old.mtime_ns == mtime and old.error is None:
                kept += 1
            else:
                todo.append((path, size, mtime))
        for path in [p for p in self.files if p not in seen and any(_under(p, r) for r in roots)]:
            del self.files[path]
        last = time.monotonic()
        done = 0
        with ThreadPoolExecutor(max_workers=threads) as pool:
            for m in pool.map(lambda t: read_mxf(*t), todo):
                self.files[m.path] = m
                self.unchecked.discard(m.path)
                done += 1
                if progress is not None and (done % 200 == 0 or done == len(todo)):
                    progress(TX.tr("read {n} of {total} media files", n=done, total=len(todo)))
                if time.monotonic() - last > SAVE_EVERY_S:
                    self.save()
                    last = time.monotonic()
        for r in roots:
            self.searched[os.path.abspath(r)] = time.strftime("%Y-%m-%d %H:%M")
        self.save()
        return done, kept

    def unsearched(self, roots: list[str]) -> list[str]:
        return [r for r in roots if os.path.abspath(r) not in self.searched]

    def refresh(self, paths: list[str], threads: int = 8) -> tuple[int, int]:
        """Check only these files: drop those gone, read again those changed (and those
        that couldn't be read before). Returns (files checked, files read again or gone)."""
        def look(p: str) -> tuple[str, os.stat_result | None]:
            try:
                return p, os.stat(p)
            except OSError:
                return p, None

        changed: list[tuple[str, int, int]] = []
        gone = 0
        with ThreadPoolExecutor(max_workers=threads) as pool:
            for p, st in pool.map(look, sorted(set(paths))):
                old = self.files.get(p)
                if st is None:
                    if old is not None:
                        del self.files[p]
                        gone += 1
                elif old is None or old.size != st.st_size or old.mtime_ns != st.st_mtime_ns or old.error is not None:
                    changed.append((p, st.st_size, st.st_mtime_ns))
            for m in pool.map(lambda t: read_mxf(*t), changed):
                self.files[m.path] = m
                self.unchecked.discard(m.path)
        n = len(changed)
        if n or gone:
            self.save()
        n += self.check_heads([p for p in paths if p in self.files], threads=threads)
        return len(set(paths)), n + gone


def _under(path: str, root: str) -> bool:
    root = os.path.join(os.path.abspath(root), "")
    return os.path.abspath(path).startswith(root)


def _walk(roots: list[str]) -> Iterator[tuple[str, int, int]]:
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("@"))
            for n in sorted(filenames):
                if not n.lower().endswith(".mxf"):
                    continue
                p = os.path.join(dirpath, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                yield p, st.st_size, st.st_mtime_ns


def _to_json(m: MediaFile) -> dict[str, object]:
    d = asdict(m)
    d["kind"] = m.kind.value
    d["rate"] = None if m.rate is None else f"{m.rate.rate.numerator}/{m.rate.rate.denominator}"
    return d


def _from_json(d: dict[str, object]) -> MediaFile:
    rate = d.get("rate")

    def opt_int(k: str) -> int | None:
        v = d.get(k)
        return v if isinstance(v, int) else None

    file_id = d.get("file_id")
    clip_id = d.get("clip_id")
    error = d.get("error")
    return MediaFile(
        path=str(d["path"]), size=int(str(d["size"])), mtime_ns=int(str(d["mtime_ns"])),
        file_id=FileId(file_id) if isinstance(file_id, str) else None,
        clip_id=ClipId(clip_id) if isinstance(clip_id, str) else None,
        name=str(d.get("name") or ""), kind=Kind(str(d.get("kind") or "other")),
        rate=EditRate(Fraction(rate)) if isinstance(rate, str) else None,
        length=Units(int(str(d.get("length") or 0))), codec=str(d.get("codec") or ""),
        width=opt_int("width"), height=opt_int("height"), channels=opt_int("channels"),
        track=opt_int("track"), error=error if isinstance(error, str) else None,
    )
