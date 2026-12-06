"""The recipes of docs/api-start.md: the lines on the page are the scripts' own, and the scripts run.

    .venv/bin/python python/recipes_check.py --dir /tmp/recipes
    .venv/bin/python python/recipes_check.py --write      # the page's blocks made again from the scripts

Each recipe is a script in python/recipes/ that does one job with the engine alone
(`editbrain.client.Engine`; no shell). The part of each between "# recipe" and "# end"
is shown in docs/api-start.md.

- The page: each of its blocks is a recipe's part as the script has it, every recipe is
  on the page, and the page is linked from the README, docs/api.md, the help and
  AGENTS.md.
- Each recipe says how it is used (--help), with no engine.
- Run, each as a process of its own, in order, on the checks' engine: an engine started
  alone on a socket and settings of its own, asked, and stopped; a project made and a
  bin; a folder of two takes ingested with transcripts (a stand-in transcriber, in a
  tools folder of the check's own, that says a scene's lines) and faces (the suite's
  stand-in), waited for, their clips in the bin; a sequence cut from their marks; a cut
  built from words they say; a script loaded and the takes lined up with its scene; the
  cut rendered to a file; the project closed.
- No recipe imports anything of the shell or PySide6.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]

RECIPES = os.path.join(HERE, "recipes")
PAGE = os.path.join(ROOT, "docs", "api-start.md")
BLOCK = re.compile(r"<!-- recipe: (\S+) -->\n```python\n(.*?)```\n", re.S)
LINKED_FROM = ("README.md", "docs/api.md", "docs/help/tasks/scripting.md", "AGENTS.md")

# A recipe run as a script, its arguments after it; exit 97 if it imported the shell.
RUN = """import runpy, sys
path = sys.argv[1]
sys.argv = sys.argv[1:]
code = 0
try:
    runpy.run_path(path, run_name="__main__")
except SystemExit as e:
    code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
    if e.code and not isinstance(e.code, int):
        print(e.code, file=sys.stderr)
shell = sorted(m for m in sys.modules if m.split(".")[0] in ("editbrain_shell", "PySide6"))
if shell:
    print("imported:", shell[:3], file=sys.stderr)
    code = 97
sys.exit(code)
"""

SAID = "scene thirty six take one action I'm on my way. You said you'd be home by nine. Traffic."

# The stand-in transcriber (a tools folder's venv/bin/python, as the engine runs one:
# script --serve, a job a line of JSON): every file says the scene's lines.
TRANSCRIBER = r'''#!/usr/bin/env python3
import json, sys
SAID = %r.split()


def one(media, out):
    words = [{"text": w, "start": 1 + k / 3, "end": 1 + (k + 1) / 3, "p": 0.9, "heard": [1 + k / 3, 1 + (k + 1) / 3], "aligned": True} for k, w in enumerate(SAID)]
    json.dump({"media": media, "model": "stand-in", "language": "en", "words": words, "sentences": [[0, len(words) - 1]], "pauses": []}, open(out, "w"))


if "--serve" in sys.argv:
    for line in sys.stdin:
        j = json.loads(line)
        try:
            one(j["media"], j["out"])
            print("job done", flush=True)
        except Exception as e:
            print(f"job failed {e}", flush=True)
    sys.exit(0)
one(sys.argv[2], sys.argv[3])
''' % SAID

FOUNTAIN = """Title: The Kitchen

INT. KITCHEN - NIGHT #36#

Rain on the window.

TOM (V.O.)
I'm on my way.

JANE
You said you'd be home by nine.

TOM
Traffic.
"""


def part(name):
    """A recipe's lines for the page: between "# recipe" and "# end"."""
    with open(os.path.join(RECIPES, name), encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^# recipe\n(.*?)^# end\n", text, re.S | re.M)
    return m.group(1) if m else None


def names():
    return sorted(f for f in os.listdir(RECIPES) if f.endswith(".py"))


def write_page():
    with open(PAGE, encoding="utf-8") as f:
        page = f.read()
    made = BLOCK.sub(lambda m: f"<!-- recipe: {m.group(1)} -->\n```python\n{part(m.group(1)) or m.group(2)}```\n", page)
    if made != page:
        with open(PAGE, "w", encoding="utf-8") as f:
            f.write(made)
    print(f"{os.path.relpath(PAGE, ROOT)}: {'written' if made != page else 'as it was'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--socket")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if a.write:
        return write_page()
    if not a.dir:
        ap.error("--dir is needed")
    from check_media import stand_in_python
    from editbrain.client import Engine, test_media
    from m7_api_check import Check

    c = Check()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)

    print("== the page")
    with open(PAGE, encoding="utf-8") as f:
        page = f.read()
    blocks = dict(BLOCK.findall(page))
    apart = [n for n, text in blocks.items() if part(n) != text]
    c.expect(not apart, f"each block of docs/api-start.md is its recipe's own lines (not so: {apart}; recipes_check.py --write makes them again)")
    c.expect(sorted(blocks) == names() and all(part(n) for n in names()), f"every recipe is on the page, each with its part marked ({sorted(set(names()) ^ set(blocks))})")
    unlinked = [f for f in LINKED_FROM if "api-start.md" not in open(os.path.join(ROOT, f), encoding="utf-8").read()]
    c.expect(not unlinked, f"the page is linked from the README, the API page, the help and AGENTS.md ({unlinked})")

    ran = []

    def run(name, *args, timeout=600):
        r = subprocess.run([sys.executable, "-c", RUN, os.path.join(RECIPES, name), *map(str, args)], capture_output=True, text=True, timeout=timeout, cwd=d)
        if r.returncode:
            print(f"  ({name}: exit {r.returncode}: {r.stderr.strip()[-400:]})")
        ran.append((name, r.returncode))
        return r

    print("== each says how it is used")
    helps = {n: run(n, "--help") for n in names()}
    c.expect(all(h.returncode == 0 and "usage:" in h.stdout and n in h.stdout for n, h in helps.items()),
             f"--help, with no engine asked ({[n for n, h in helps.items() if h.returncode or n not in h.stdout]})")

    e = Engine(a.socket)
    sock = ["--socket", a.socket] if a.socket else []
    kept = {k: e.preferences(k).get(k) for k in ("transcribe.tools", "ingest.transcribe", "faces.on_ingest")}
    out = os.path.join(d, "scene 36.mp4")
    try:
        e.close_project()
        print("== an engine alone")
        r = run("01_start_engine.py", "--dir", os.path.join(d, "alone"))
        c.expect(r.returncode == 0 and "an engine alone on" in r.stdout and r.stdout.strip().endswith("stopped") and os.path.isdir(os.path.join(d, "alone", "config")),
                 f"started on a socket and settings of its own, asked, stopped ({r.stdout.strip()!r})")

        print("== a project and a bin")
        project = os.path.join(d, "MyFilm.ebp")
        r = run("02_project_and_bin.py", "--project", project, "--bin", "Dailies", *sock)
        the_bin = int(r.stdout.strip() or 0)
        c.expect(r.returncode == 0 and os.path.exists(project) and e.project(header=True).get("path") == project and e.object(the_bin)["props"]["editbrain.name"] == "Dailies",
                 f"the project made and open, the bin in it ({the_bin})")
        again = run("02_project_and_bin.py", "--project", project, "--bin", "Dailies", *sock)
        c.expect(again.stdout.strip() == str(the_bin), "run again: the same project, the same bin")

        print("== footage ingested, with transcripts and faces")
        tools = os.path.join(d, "tools")
        stand_in_python(os.path.join(tools, "venv"), TRANSCRIBER)
        e.set_preference("transcribe.tools", tools)
        footage = os.path.join(d, "footage")
        os.makedirs(footage)
        src = test_media("m7i/src", a.socket)
        for name, file in (("36A-1.mov", "tone.mov"), ("36A-2.mov", "claps.mov")):
            os.symlink(os.path.join(src, file), os.path.join(footage, name))
        r = run("03_ingest.py", "--folder", footage, "--bin", the_bin, "--library", os.path.join(d, "library"), "--transcribe", "--faces", *sock)
        clips = [int(x) for x in r.stdout.split()]
        listed = e.object(the_bin)["props"]["editbrain.contents"] if the_bin else []
        called = sorted(o["props"]["editbrain.name"] for o in e.objects(ids=clips)) if clips else []
        c.expect(r.returncode == 0 and len(clips) == 2 and listed == clips and called == ["36A-1", "36A-2"], f"each file a clip in the bin, named after it ({called}, {r.stderr.strip()[-200:]!r})")
        said = [len(e.words(clip=k)["words"]) for k in clips]
        faces = e.status().faces
        c.expect(said == [len(SAID.split())] * 2 and not (faces.queued or faces.running), f"waited for: each clip's words are there, and no face is left to find ({said} words, {faces.queued} files waiting)")

        print("== a sequence cut by marks")
        r = run("04_sequence_by_marks.py", "--clips", *clips, "--bin", the_bin, "--name", "Scene 36", *sock)
        seq = int(r.stdout.strip() or 0)
        tl = e.timeline(seq) if seq else {"tracks": []}
        v1 = next((t for t in tl["tracks"] if t["name"] == "V1"), {"items": []})
        S = 705_600_000
        lengths = [round(i["dur"] / S, 2) for i in v1["items"]]
        c.expect(r.returncode == 0 and len(v1["items"]) == 2 and all(abs(x - 2.0) < 0.05 for x in lengths) and seq in e.object(the_bin)["props"]["editbrain.contents"],
                 f"a new sequence in the bin, each clip cut in from its mark in to its mark out, end to end ({lengths} s)")

        print("== a cut from the words")
        r = run("05_cut_from_words.py", "--say", "home by nine", "on my way", "--name", "Lines", "--bin", the_bin, *sock)
        lines = int(r.stdout.strip() or 0)
        rows = e.edit_list()["rows"]
        pieces = next((t["items"] for t in e.timeline(lines)["tracks"] if t["name"] == "V1"), []) if lines else []
        c.expect(r.returncode == 0 and len(rows) == 4 and "nine" in rows[0]["text"] and "way" in rows[-1]["text"] and len(pieces) == 4,
                 f"each place each phrase is said a row of the edit list, and the list made a sequence ({[w['text'] for w in rows]}, {len(pieces)} pieces)")

        print("== a script and its takes")
        script = os.path.join(d, "kitchen.fountain")
        with open(script, "w", encoding="utf-8") as f:
            f.write(FOUNTAIN)
        r = run("06_script_and_takes.py", "--script", script, "--scene", "36", "--takes", *clips, *sock)
        passes = [ln for ln in r.stdout.splitlines() if " pass " in ln]
        sc = e.script()
        c.expect(r.returncode == 0 and sc["title"] == "The Kitchen" and len(passes) >= 2 and {ln.split(" pass ")[0] for ln in passes} == {"36A-1", "36A-2"},
                 f"the script in the project, the takes its scene's, each lined up with the lines it says ({passes})")

        print("== a render")
        r = run("07_render.py", "--list", *sock)
        c.expect(r.returncode == 0 and any(ln.startswith("H.264 ") for ln in r.stdout.splitlines()), "--list names the presets")
        r = run("07_render.py", "--sequence", seq, "--preset", "H.264", "--out", out, *sock)
        c.expect(r.returncode == 0 and r.stdout.strip() == out and os.path.getsize(out) > 10_000, f"rendered to the file and waited for ({os.path.getsize(out) if os.path.exists(out) else 0} bytes)")

        print("== closed")
        r = run("08_close.py", *sock)
        c.expect(r.returncode == 0 and not e.project(header=True).get("open"), "the project closed")
        c.expect(len(ran) >= 2 * len(names()) and not [n for n, code in ran if code == 97], f"no recipe imported the shell or PySide6, in any of its {len(ran)} runs")
    finally:
        try:
            e.cancel_faces()
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        for k, v in kept.items():
            e.set_preference(k, v, remove=v is None)
    print(f"Recipes check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
