"""editbrain-avid: converting an Avid Media Composer project (docs/avid-conversion.md).

    python -m editbrain_avid survey <project folder> [--bin <bin> ...] [--media <folder> ...]
    python -m editbrain_avid plan <project folder> [--bin <bin> ...] --media <folder> ...
    python -m editbrain_avid index <folder> ...

Built so far: step 1, the survey, and the media index. Both only read the Avid project
and media; the index, reports and everything else go in the converter's own folder.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from fractions import Fraction

import editbrain_avid as TX

from .index import MediaIndex
from .project import find_bins, read_project
from .related import BinIndex, select
from .plan import make_plan, summary, write_plan
from .survey import machine_copy_speed, report, survey
from .folders import data_home

DEFAULT_WORK = os.path.join(data_home(), "editbrain", "avid")


def _inside(path: str, folder: str) -> bool:
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(os.path.join(folder, ""))


def _slug(path: str) -> str:
    name = os.path.basename(os.path.normpath(path))
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)[:80]


def _settings_path(work: str, project: str) -> str:
    return os.path.join(work, f"settings-{_slug(project)}.json")


def _settings(work: str, project: str) -> dict[str, list[str]]:
    try:
        with open(_settings_path(work, project), encoding="utf-8") as f:
            d = json.load(f)
        return {k: [str(x) for x in v] for k, v in d.items() if isinstance(v, list)}
    except (OSError, ValueError):
        return {}


def _save_settings(work: str, project: str, settings: dict[str, list[str]]) -> None:
    with open(_settings_path(work, project), "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=1)


_JSON = False  # --json: each line said, and each event, a line of JSON on stdout (for the shell)


def _say(msg: str) -> None:
    if _JSON:
        _event(say=msg)
    else:
        print(msg, file=sys.stderr, flush=True)


def _event(**what: object) -> None:
    """A line of JSON on stdout, with --json (the shell's Convert an Avid project reads it):
    {"say": text}, {"media": [done, total], "keys": [media keys ingested]},
    {"stage": ["clips" | "sequences" | "bins", done, total]}, {"done": step, ...}."""
    if _JSON:
        print(json.dumps(what), flush=True)


def _check_heads(idx: MediaIndex, roots: list[str]) -> None:
    """The files under these roots indexed before damaged files were told apart: looked at
    once (a plan looks at the others it needs)."""
    tops = tuple(os.path.join(os.path.abspath(r), "") for r in roots)  # by name: no stat on the NAS
    under = [p for p in idx.unchecked if p.startswith(tops)]
    if under:
        _say(TX.tr("looking at the start of {n} files indexed before damaged files were told apart (once)", n=len(under)))
        _say(TX.tr("{n} found damaged", n=idx.check_heads(under, progress=_say, threads=16)))


def main(argv: list[str] | None = None) -> int:
    from . import convert as _convert  # noqa: F401  (puts the client on the path)
    from editbrain import runtime as _rt  # type: ignore[import-not-found,import-untyped,unused-ignore]  # as in convert
    _rt.plain_output(utf8=False)
    TX.set_language()  # whoever started it says which (docs/text.md)
    ap = argparse.ArgumentParser(prog="editbrain-avid", description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", default=DEFAULT_WORK, help="the converter's own folder: index, reports (default %(default)s)")
    ap.add_argument("--json", action="store_true", help="say what is going on as lines of JSON on stdout (for the shell)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _bin_args(sub.add_parser("survey", help="report what an Avid project holds; reads only"))  # not text
    _bin_args(sub.add_parser("plan", help="list every action a conversion will take, for review; reads only"))  # not text
    c = sub.add_parser("convert", help="make a plan into an editbrain project through the running engine; reads the Avid media only")  # not text
    c.add_argument("plan", help="the plan's .json, from the plan command")
    c.add_argument("--project", required=True, help="the editbrain project file to make or add to")
    c.add_argument("--socket", help="the engine's socket (default: the engine's own)")
    c.add_argument("--sequence", action="append", default=[], help="only this sequence (by name), the clips it cuts from and their media; more than one may be given")
    c.add_argument("--location", default="", help="the media location for the project's library (needed only if there are several)")
    c.add_argument("--copy", action="store_true",
                   help="copy the media editbrain plays as it is (Avid's DNx and sound) into the library unchanged; without it, it is used where it is")
    c.add_argument("--transcribe", choices=("yes", "no", "setting"), default="setting",
                   help="transcribe each file once it is in: yes, no, or as the engine's Transcribe when ingesting says (default)")
    c.add_argument("--faces", choices=("yes", "no", "setting"), default="setting",
                   help="find the faces in each picture file once it is in: yes, no, or as the engine's Find faces when ingesting says (default)")
    i = sub.add_parser("index", help="read the media headers under these folders into the index")  # not text
    i.add_argument("roots", nargs="+")
    a = ap.parse_args(argv)
    global _JSON
    _JSON = a.json
    return _run(a)


def _bin_args(s: argparse.ArgumentParser) -> None:
    s.add_argument("project", help="the Avid project folder (with its .avp and bins)")
    s.add_argument("--media", action="append", default=[], help="a folder to look for its media in (more than one in priority order)")
    s.add_argument("--bin", action="append", default=[], help="bring in this bin, the bins related to it whole, and the clips they need (Bringing in a bin); without it, the whole project")
    s.add_argument("--not-whole", action="append", default=None, metavar="FOLDER",
                   help="a folder whose bins a chosen bin never brings in whole (copies, libraries); remembered for the project")
    s.add_argument("--search", action="store_true",
                   help="search the media folders again for new files (otherwise only a folder new to the index is searched, and the files needed checked)")
    s.add_argument("--only", nargs="+", help="read only these bins or bin folders, nothing related (for testing)")
    s.add_argument("--handles", type=float, default=1.0, help="seconds of handle on each cut, for what the cuts use")
    s.add_argument("--out", help="the report or plan's file (default: in the work folder)")


def _run(a: argparse.Namespace) -> int:

    if a.cmd == "convert":
        return _convert(a)
    roots = list(a.roots if a.cmd == "index" else a.media)
    guarded = roots + ([a.project] if a.cmd in ("survey", "plan") else [])
    for g in guarded:
        if _inside(a.work, g):
            _say(TX.tr("the work folder {work} is inside {folder}: nothing is written beside the Avid project or media", work=a.work, folder=g))
            return 2
    os.makedirs(a.work, exist_ok=True)
    idx_path = os.path.join(a.work, "media-index.json")

    if a.cmd == "index":
        t = time.monotonic()
        idx = MediaIndex.load(idx_path)
        _check_heads(idx, roots)
        read, kept = idx.scan(roots, progress=_say)
        bad = sum(1 for m in idx.files.values() if m.error)
        _say(TX.tr("{read} read, {kept} unchanged, {files} in the index ({bad} unreadable), {seconds} s", read=read, kept=kept, files=len(idx.files), bad=bad, seconds=f"{time.monotonic() - t:.0f}"))
        return 0

    t = time.monotonic()
    selection = None
    if a.bin:
        chosen = find_bins(a.project, a.bin)
        if not chosen:
            _say(TX.tr("no bin in {project} matches {bins}", project=a.project, bins=', '.join(a.bin)))
            return 1
        bindex = BinIndex.load(os.path.join(a.work, f"bin-index-{_slug(a.project)}.json"), a.project)
        read, kept = bindex.scan(progress=_say)
        _say(TX.tr("bin index: {read} read, {kept} unchanged", read=read, kept=kept))
        settings = _settings(a.work, a.project)
        if a.not_whole is not None:
            settings["not_whole"] = [f for f in a.not_whole if f]
            _save_settings(a.work, a.project, settings)
        selection = select(bindex, chosen, tuple(settings.get("not_whole", [])))
        project = read_project(a.project, names=selection.whole(), partial=selection.partial, progress=_say)
    else:
        project = read_project(a.project, a.only, progress=_say)
    if not project.bins:
        _say(TX.tr("no bins found in {project} matching --only", project=a.project) if a.only else TX.tr("no bins found in {project}", project=a.project))
        return 1
    index = None
    if roots:
        index = MediaIndex.load(idx_path)
        todo = roots if a.search else index.unsearched(roots)
        if todo:
            _say(TX.tr("searching {folders} for media", folders=', '.join(todo)))
            index.scan(todo, progress=_say)
        by_id = index.by_file_id()
        wanted = {f for b in project.bins for c in b.clips.values() for t in c.tracks for f in (t.media, t.alpha) if f is not None}
        checked, again = index.refresh([m.path for f in wanted for m in by_id.get(f, [])], threads=16)
        _say(TX.tr("media: {checked} files checked, {again} changed, gone or found damaged", checked=checked, again=again))
    what = _slug(a.project) + ("-" + _slug(os.path.splitext(os.path.basename(chosen[0]))[0]) if a.bin else "")
    if a.cmd == "plan":
        if index is None:
            _say(TX.tr("a plan needs the media: give --media"))
            return 1
        plan = make_plan(project, index, roots, selection)
        base = a.out or os.path.join(a.work, f"plan-{what}")
        if any(_inside(base, g) for g in guarded):
            _say(TX.tr("the plan {plan} would be inside the Avid project or media: not written", plan=base))
            return 2
        write_plan(plan, base + ".json")
        with open(base + ".md", "w", encoding="utf-8") as f:
            f.write(summary(plan, machine_copy_speed()))
        _say(TX.tr("plan written to {plan}.json and .md: {files} files, {gb} GB, "
                   "{missing} missing, {clips} clips, {sequences} sequences ({seconds} s)", plan=base, files=len(plan.media), gb=f"{plan.bytes() / 1e9:.1f}",
                   missing=len(plan.missing), clips=len(plan.clips), sequences=len(plan.sequences), seconds=f"{time.monotonic() - t:.0f}"))
        _event(done="plan", plan=base + ".json", summary=base + ".md", files=len(plan.media), bytes=plan.bytes(),
               missing=len(plan.missing), clips=len(plan.clips), sequences=len(plan.sequences), bins=len(project.bins))
        return 0
    sv = survey(project, index, handles_s=Fraction(a.handles).limit_denominator(1000))
    out = a.out or os.path.join(a.work, f"survey-{what}.md")
    if any(_inside(out, g) for g in guarded):
        _say(TX.tr("the report {report} would be inside the Avid project or media: not written", report=out))
        return 2
    with open(out, "w", encoding="utf-8") as f:
        f.write(report(sv, machine_copy_speed(), selection))
    _say(TX.tr("survey written to {report} ({seconds} s)", report=out, seconds=f"{time.monotonic() - t:.0f}"))
    return 0


def _convert(a: argparse.Namespace) -> int:
    from .convert import connect, convert, load_plan, narrow, report
    try:
        plan = load_plan(a.plan)
    except (OSError, ValueError) as e:
        _say(str(e))
        return 1
    if a.sequence:
        missing = [n for n in a.sequence if n not in {q["name"] for q in plan["sequences"]}]
        if missing:
            _say(TX.tr("no sequence {names} in the plan", names=', '.join(missing)))
            return 1
        plan = narrow(plan, a.sequence)
        _say(TX.tr("only {names}: {clips} clips, {files} media files, {gb} GB", names=', '.join(a.sequence), clips=len(plan['clips']),
                   files=len(plan['media']), gb=f"{sum(m['size'] for m in plan['media']) / 1e9:.1f}"))
    for g in [plan["project"], *plan["roots"]]:
        if _inside(a.project, g) or _inside(a.work, g):
            _say(TX.tr("{path} is inside {folder}: nothing is written beside the Avid project or media", path=a.project if _inside(a.project, g) else a.work, folder=g))
            return 2
    t = time.monotonic()
    transcribe = {"yes": True, "no": False}.get(a.transcribe)
    faces = {"yes": True, "no": False}.get(a.faces)
    res = convert(plan, os.path.abspath(a.project), connect(a.socket), a.location, progress=_say, work=a.work,
                  transcribe=transcribe, ingested=lambda done, total, keys: _event(media=[done, total], keys=keys), copy=a.copy,
                  stage=lambda name, done, total: _event(stage=[name, done, total]), faces=faces)
    base = os.path.splitext(os.path.basename(a.plan))[0]
    # Beside the plan, unless that is inside the Avid project or media (never written to):
    # then beside the converted project.
    where = os.path.dirname(os.path.abspath(a.plan))
    if any(_inside(where, g) for g in [plan["project"], *plan["roots"]]):
        where = os.path.dirname(os.path.abspath(a.project))
    out = os.path.join(where, (base.replace("plan-", "converted-", 1) if base.startswith("plan-") else "converted-" + base) + ".md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report(plan, a.project, res))
    _say(TX.tr("converted into {project} ({seconds} s); report {report}", project=a.project, seconds=f"{time.monotonic() - t:.0f}", report=out))
    _event(done="convert", project=a.project, report=out, ingested=res.ingested, already=res.already, failed=len(res.failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
