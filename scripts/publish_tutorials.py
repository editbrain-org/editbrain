#!/usr/bin/env python3
"""Publish the tutorial videos made (~/editbrain-tutorials/out/<name>.mp4, by
scripts/make_tutorial.py): each uploaded to the GitHub release "tutorials" (made if it
isn't there), and docs/help/tutorials.json written, the list Help links each page's
tutorials from (editbrain_shell/help.py).

    python3 scripts/publish_tutorials.py              # every video made
    python3 scripts/publish_tutorials.py basic_edits  # just these (the list keeps the rest)
    python3 scripts/publish_tutorials.py --list-only  # the list, nothing uploaded

The videos are H.264 and AAC, 1080p, the index first (they play on a phone as they
download). An install puts them in tutorials/ beside docs/, and Help plays those instead.
"""

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
OUT = os.path.join(os.environ.get("EDITBRAIN_TUTORIALS", os.path.expanduser("~/editbrain-tutorials")), "out")
LIST = os.path.join(ROOT, "docs", "help", "tutorials.json")
TAG = "tutorials"


def seconds(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return round(float(r.stdout))


def repo():
    r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                       cwd=ROOT, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="tutorials to upload (all made, when none)")
    ap.add_argument("--list-only", action="store_true", help="write the list, upload nothing")
    a = ap.parse_args()
    import tutorials
    every = tutorials.all_tutorials()
    made = {n for n in every if os.path.exists(os.path.join(OUT, f"{n}.mp4"))}
    names = a.names or sorted(made)
    for n in names:
        if n not in made:
            sys.exit(f"{n}: no video made ({os.path.join(OUT, n + '.mp4')})")
    base = f"https://github.com/{repo()}/releases/download/{TAG}"
    try:
        with open(LIST, encoding="utf-8") as f:
            videos = json.load(f).get("videos") or {}
    except (OSError, ValueError):
        videos = {}
    if not a.list_only:
        have = subprocess.run(["gh", "release", "view", TAG], cwd=ROOT, capture_output=True).returncode == 0
        if not have:
            subprocess.run(["gh", "release", "create", TAG, "--title", "Tutorials", "--prerelease", "--notes",
                            "The tutorial videos (docs/tutorials.md), linked from Help. Footage: Tears of Steel "
                            "(CC-BY 3.0, Blender Foundation, mango.blender.org)."], cwd=ROOT, check=True)
        files = [os.path.join(OUT, f"{n}.mp4") for n in names]
        subprocess.run(["gh", "release", "upload", TAG, "--clobber", *files], cwd=ROOT, check=True)
    for n in names:
        t = every[n]
        videos[n] = {"title": t.TITLE, "help": getattr(t, "HELP", ""), "order": getattr(t, "ORDER", 99),
                     "seconds": seconds(os.path.join(OUT, f"{n}.mp4")), "url": f"{base}/{n}.mp4"}
    videos = dict(sorted(videos.items(), key=lambda kv: kv[1]["order"]))
    with open(LIST, "w", encoding="utf-8") as f:
        json.dump({"release": base, "videos": videos}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{len(names)} {'listed' if a.list_only else 'published'}; {len(videos)} in {os.path.relpath(LIST, ROOT)}")


if __name__ == "__main__":
    main()
