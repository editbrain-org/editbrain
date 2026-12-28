"""File names: reserved characters never reach a file or folder editbrain makes.

    .venv/bin/python python/file_names_check.py --dir /tmp/names

- The code: every place in the engine, ingest and the shell that makes a file or folder
  name from text either goes through the names rule (`ingest::names` in Rust, the
  engine's CheckFileName from Python) or is listed here with why it needs none (a number,
  a fixed name, a name already checked). A new one that is neither fails.
- CheckFileName: each reserved character, a control character, a leading dot, a trailing
  space or dot, a device name and 256 bytes refused, each saying why; ordinary names
  taken; the name the engine would make from each passes.
- The engine refuses them where files are made: a new project by opening it, Save as,
  Copy and Rename to a name with a colon; a render to a file named with a question mark.
  The render named by itself from a sequence called "Act 1: Open" is "Act 1- Open ...".
"""

import argparse
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError  # noqa: E402

# Where a name is made from text: Rust joins of a formatted or named piece, Python joins
# of an f-string.
RUST = re.compile(r"(join|with_file_name)\((format!\(|&?name\b|&?stem\b)")
PYTHON = re.compile(r"os\.path\.join\([^)]*f\"")

# Places that need no rule, by file and a piece of the line, with why.
NEEDS_NONE = {
    ("python/editbrain_shell/avid_convert.py", 'f"plan-{slug}-shell"'): "the Convert window's plan folder: the project's name, letters, digits and -_. only (slug), cut to 80",
    ("crates/engine/src/dialogue_glue.rs", 'format!("line-{tag}.wav")'): "the line as it is, to hear beside a take: a hash of its media and times",
    ("crates/engine/src/dialogue_glue.rs", 'format!("line-{}-{}{}{}.wav"'): "a take joined in again: its seed and the choices as digits",
    ("crates/engine/src/dialogue_glue.rs", 'format!("voice-{}.wav", hex(8))'): "a voice being looked at: random hex",
    ("crates/engine/src/dialogue_glue.rs", 'format!("design-{}", hex(8))'): "a designed voice's versions: random hex",
    ("crates/engine/src/dialogue_glue.rs", 'format!("line-{}.wav", seed_of(t))'): "a take joined into the line: its seed, a number",
    ("python/editbrain_shell/help.py", 'os.path.join(TUTORIALS_DIR, f"{name}.mp4")'): "a tutorial's installed video, only read: a name in docs/help/tutorials.json (a script's name), never one from elsewhere",
    ("crates/platform/src/fs.rs", "std::fs::symlink_metadata(dir.join(name))"): "a folder's listing with its files' times: a name the listing itself gave, only read",
    ("crates/platform/src/fs.rs", 'd.join(format!("{k}.json"))'): "that listing's test: files named by a number",
    ("crates/platform/src/recycle.rs", 'format!("$R{rest}")'): "Windows' own name for a file in the Recycle Bin, beside its $I record: looked up, never made",
    ("crates/engine/src/lghelper.rs", "e.parent().map(|d| d.join(&name))"): "the long-GOP helper's program, editbrain-lghelper and the platform's suffix, looked for beside the engine: never made",
    ("crates/ingest/tests/cut_at_once.rs", 'join(format!("editbrain-lghelper{}"'): "the same program looked for by the test, beside the test's own build",
    ("python/editbrain_shell/pages.py", "hashlib.sha1(data).hexdigest()[:16]"): "the cache's copy of the script file: a hash of its bytes and the extension it came with",
    ("crates/ingest/src/peaks.rs", '"{id}.peaks"'): "a media number",
    ("crates/ingest/src/proxy.rs", "{start:07}"): "a frame number",
    ("crates/ingest/src/catalog.rs", "with_file_name(name)"): "an alpha element's name as ingest made it, beside its picture",
    ("crates/ingest/src/catalog.rs", 'let mut t = self.library.join("media").join(&name)'): "take_media: the media file's own name, as ingest made it in the other library",
    ("crates/ingest/src/catalog.rs", '"{stem} {n}{ext}"'): "take_media: that name with a number, on a clash",
    ("crates/ingest/src/catalog.rs", 'from.library.join("transcripts").join(format!("{id}.json"))'): "a media number",
    ("crates/ingest/src/catalog.rs", 'self.library.join("transcripts").join(format!("{new}.json"))'): "a media number",
    ("crates/ingest/src/catalog.rs", 'format!("{:016x}"'): "a hash of the part's folder, as the project and history copies are named",
    ("crates/engine/src/transcribing.rs", 'format!("{:016x}.wav"'): "a hash of the media, its source hash and a counter: the cache's copy of a clip's sound for the transcriber",
    ("crates/ingest/src/camera.rs", "{stem}{end}"): "looks for a camera's sidecar beside its file, never made",
    ("crates/ingest/src/worker.rs", ".{name}.part"): "name made by output_paths through names::file_stem",
    ("crates/ingest/src/worker.rs", "{name}.timecode"): "a copied picture written again with its timecode: the part file's own name, made by output_paths through names::file_stem",
    ("crates/engine/src/settings_file.rs", 'format!("{stem}{EXT}")'): "a backup of the settings: the date and the time, digits",
    ("crates/engine/src/settings_file.rs", 'format!("{stem} ({n}){EXT}")'): "the same with a number, on a clash",
    ("crates/engine/src/libraries.rs", "{h:016x}.json"): "a big library's size kept in this machine's cache: a hash, digits",
    ("crates/ingest/src/worker.rs", ".{name}.dev.mov"): "a raw clip's developed file while it is made: the name output_paths made through names::file_stem",
    ("crates/ingest/src/worker.rs", ".{name}.dev\""): "the folder a raw clip's frames are developed in: the same name",
    ("crates/ingest/src/raw.rs", "{clip}_001.{e}"): "a RED clip's first segment, looked for, not made: the name its camera gave it",
    ("crates/engine/src/colour.rs", "join(LUTS).join(name)"): "a LUT already in the library, named when copied in",
    ("crates/ingest/src/locations.rs", "p.parent().map(|d| d.join(name))"): "a media location's name, checked by valid_name: a folder to look for, nothing made",
    ("crates/engine/src/colour.rs", "lut.with_file_name(name)"): "what a LUT is for, beside it: the LUT's own name with .json after it",
    ("crates/engine/src/controller.rs", "purpose.keep(&lib.join(crate::colour::LUTS).join(&name))"): "the name colour::import just gave the LUT",
    ("crates/engine/src/correction.rs", "join(name)"): "a LUT already in the library",
    ("crates/engine/src/controller.rs", "join(crate::colour::LUTS).join(name)"): "a LUT already in the library",
    ("crates/engine/src/controller.rs", '"{id}.json"'): "a media number",
    ("crates/engine/src/controller.rs", "deleted.manifest.json"): "beside a project file, from its name",
    ("crates/engine/src/controller.rs", 'join(format!("{stem}.{PROJECT_EXT}")).is_file()'): "looks for a project beside a Bins folder, never made",
    ("crates/engine/src/transcribing.rs", '"{:016x}.json", shared::fnv(dir'): "a hash of a transcripts folder's path: the cache's summary of it",
    ("crates/engine/src/transcribing.rs", "let path = dir.join(&name)"): "a transcript already there, named by its media number",
    ("crates/engine/src/transcribing.rs", '"transcript-summaries.json.{:016x}-{}.part"'): "the published summaries while they are written: a hash of the machine's name and a process number",
    ("crates/engine/src/word_fixes.rs", 'let path = dir.join("transcripts").join(format!("{id}.json"))'): "a file's transcript, named by its media number",
    ("crates/engine/src/faces.rs", 'Ok((dir.join("faces").join(format!("{id}.json"))'): "a file's faces, named by its media number",
    ("crates/engine/src/faces.rs", 'let out = dir.join("faces").join(format!("{id}.json"))'): "a file's faces, named by its media number",
    ("crates/engine/src/word_index.rs", "let path = dir.join(&name).to_string_lossy().into_owned()"): "no file made: a transcript's own name from a published index, as this index's key",
    ("crates/engine/src/word_index.rs", "dir.join(&name).to_string_lossy(), r.get"): "no file made: the same key, for the transcript's windows",
    ("crates/engine/src/word_index.rs", '"words-publish-{}.sqlite"'): "the published index as it is made, in this machine's cache: a process number",
    ("crates/engine/src/word_index.rs", '"words.sqlite.{:016x}-{}.part"'): "the published index while it is copied: a hash of the machine's name and a process number",
    ("crates/ingest/src/mov.rs", '"{:016x}.idx"'): "a hash of a sound file's path, size and time: the cache's copy of its index",
    ("crates/engine/src/controller.rs", '"{name}-{n}"'): "a library part's folder: the project's name through names::file_stem, an id, the machine's name (checked when set), numbered",
    ("crates/engine/src/controller.rs", 'd.with_file_name(format!("{stem}.{PROJECT_EXT}"))'): "looks for the project a Bins folder belongs to, never made",
    ("crates/engine/src/controller.rs", "let mut dir = root.join(&name)"): "fresh_folder: a library part's folder, its name made as above",
    ("crates/engine/src/about.rs", ".{FILE}.part"): "a fixed name",
    ("crates/engine/src/project_copies.rs", "{JOURNAL}.part"): "a fixed name",
    ("python/editbrain_shell/avid_convert.py", 'f".editbrain-copy-timing-{os.getpid()}"'): "a copy's timing file: a fixed name and a process number",
    ("crates/engine/src/trash.rs", ".trashinfo"): "the desktop Trash's own naming, from a name already a file's",
    ("crates/engine/src/trash.rs", ".Trash-{uid}"): "the desktop Trash's folder, a user number",
    ("crates/engine/src/trash.rs", '.Trash-{}", platform::user::uid()'): "macOS: a volume's own Trash folder where it has none of the system's, a user number",
    ("python/editbrain_shell/output.py", "{base} {k}{ext}"): "a typed name the engine checks (Render refuses, the panel warns as typed)",
    ("crates/project/src/lib.rs", "(before bins)"): "beside a project file, from its name",
    ("crates/project/src/store.rs", "{stem} Bins"): "beside a project file, from its name",
    ("crates/project/src/store.rs", ".{name}.{}-{}-{t:x}.part"): "beside a file, from its name",
    ("crates/project/src/store.rs", "{name}.{HISTORY_EXT}"): "a history: a machine id and a login's number",
    ("crates/engine/src/locks.rs", ".part"): "beside a lock file, from its name",
    ("crates/engine/src/locks.rs", "open-{}-{}.lock"): "a machine id and a process number",
    ("crates/engine/src/locks.rs", "ask-{id:x}-{}-{pid}.json"): "an id, a machine id and a process number",
    ("crates/project/src/lib.rs", '"{:016x}"'): "a hash of a path",
    ("crates/project/src/lib.rs", "{name}.{}.writing"): "a project file's own name and a process number",
    ("crates/shared/src/lib.rs", "{:016x}-{name}"): "a hash, and a file name as it was",
    ("crates/shared/src/lib.rs", ".{}.src"): "beside a cached file, from its name",
    ("crates/shared/src/lib.rs", ".{}.{}-{}.part"): "beside a cached file, from its name",
    ("crates/shared/src/lib.rs", "{}.{}.now"): "beside a lock file, from its name and a hash",
    ("crates/shared/src/lib.rs", "{}.{}.stale"): "beside a lock file, from its name and a hash",
    ("crates/shared/src/lib.rs", ".{}.writing"): "beside a file, from its name",
    ("crates/project/tests/document.rs", "(before bins)"): "a test's own file",
    ("crates/project/tests/document.rs", "{stem} restored.ebproj"): "a test's own file",
    ("python/editbrain_shell/icons.py", '{d}.svg'): "a built-in drawing's name, from the code",
    ("python/editbrain_shell/icon_files.py", "{stem} {n}{ext}"): "an icon file's own name, numbered on",
    ("crates/engine/src/render_cache.rs", '"{name}.{t}"'): "a render marked for deleting: its own name and when",
    ("crates/engine/src/renders.rs", '"{hash}.mov"'): "a timeline render: the hash of what makes its pixels, in a folder of its first two digits",
    ("crates/engine/src/flow.rs", '"{name}.mov"'): "optical flow for a retimed item: the hash of what makes its frames (docs/speed-spec.md)",
    ("crates/interchange/src/aaf/write.rs", '"{stem}.wav"'): "a sound clip's name made by the engine's names::file_stem (Options.file_stem), numbered on",
    ("crates/interchange/src/aaf/write.rs", '"{stem}.pcm"'): "the same, in the AAF's temporary folder",
    ("crates/interchange/src/aaf/write.rs", '".{} sound being written"'): "the AAF's own name through the engine's names::file_stem, beside it",
    ("crates/engine/src/analytics.rs", '"{}_{w}x{h}.mov"'): "a reference picture for measuring: the codec's own name and a frame size, in the cache folder",
    ("crates/engine/src/analytics.rs", '".{}_{w}x{h}.part.mov"'): "the same while it is being made",
    ("crates/engine/src/automask.rs", 'format!("{f}.png")'): "an automatic matte: its frame's number, in a folder named by a hash",
    ("crates/engine/src/automask_glue.rs", 'format!("{}.png", x.frame)'): "a prompt's matte: its frame's number, in a folder named by a hash (automask::prompt_dir)",
    ("crates/engine/src/automask_glue.rs", 'join("frozen").join(&name)'): "a frozen matte: the hash of the recipes it holds",
    ("crates/engine/src/paint.rs", ".join(name)"): "a strokes file read back: the name paint::write gave it (the item's number and a hash)",
    ("crates/engine/src/paint.rs", "d.join(&name)"): "a strokes file: the item's number and a hash of its strokes",
    ("crates/engine/src/key_glue.rs", "plates_dir(&root).join(&name)"): "a clean plate: the hash of its media, frame and pixels",
    ("crates/plughost/src/vst3.rs", 'format!("{}-{os}", std::env::consts::ARCH)'): "a VST3 bundle's own folder for this machine's processor and system, read, never made",
    ("crates/plughost/src/vst3.rs", 'format!("{stem}.{ext}")'): "a VST3 bundle's library, read: the bundle's own name, never made",
    ("crates/plughost/tests/host.rs", 'format!("vst3/editbrain-test.vst3/Contents/x86_64-{os}")'): "the test plugin's bundle, the test's own fixed name",
    ("crates/plughost/tests/host.rs", 'format!("editbrain-test.{ext}")'): "the test plugin's library, the test's own fixed name",
    ("crates/engine/src/shots_glue.rs", "program.parent().map(|d| d.join(name))"): "Fusion's script runner, fuscript and the platform's suffix, looked for beside the program given: never made",
    ("crates/engine/src/shots_glue.rs", ".map(|e| e.path().join(inside).join(name))"): "the same, looked for in the folders Fusion's installer makes: never made",
    ("crates/engine/src/shots_glue.rs", 'result.with_file_name(format!("{name}.comp"))'): "the composition's copy beside a result, written by Fusion: the result's own name, which the artist's application gave it",
    ("crates/engine/src/shots_glue.rs", 'result.with_file_name(format!("{name}.{ext}"))'): "a script's copy beside a result looked for, not made: the result's own name",
    ("crates/engine/src/shots_glue.rs", 'with_file_name(format!("{head}%0{}d.exr"'): "the pattern a result's frames are read by: the names the artist's files already have, none made here",
    ("crates/platform/src/process.rs", 'temp.join(format!("{START}{}", std::process::id()))'): "the folder plugins run in: a fixed word and this process's number",
    ("crates/platform/src/process.rs", "let f = dir.join(name);"): "a Windows test's ticking file: the test's own fixed name, in its temporary folder",
    ("crates/engine/src/media_moves.rs", "let mut to = root.join(&name);"): "a part moved: its folder's own name, made by the rule when the part was made",
    ("crates/engine/src/media_moves.rs", '"{name}_{n}"'): "the same, numbered on a clash",
    ("crates/engine/src/media_moves.rs", '".{}.part", dst.file_name()'): "beside a file being copied, from its name",
    ("crates/engine/src/media_moves.rs", '"{JOURNAL}.part"'): "a fixed name",
    ("crates/ofx/src/lib.rs", "d.join(name)"): "the host program's own fixed name, beside this program",
    ("crates/ofx/src/catalogue.rs", 'format!("{stem}.ofx")'): "a plugin's file as the OpenFX standard names it in its bundle: read, never made",
    ("crates/ingest/src/locations.rs", 'format!("{:016x}.txt", shared::fnv('): "a read-only location's kept list of files: the hash of its folder, in sixteen hex digits",
    ("crates/ingest/src/catalog.rs", 'format!("catalog.before-locations.{}.db", std::process::id())'): "a fixed name and the process's number",
    ("crates/ingest/src/catalog.rs", 'format!(".catalog.before-locations.db.{}.part", std::process::id())'): "a fixed name and the process's number",
    ("crates/ingest/tests/paths_made_portable.rs", 'format!("reel/{n}.mxf")'): "a test's own files, numbered",
    ("crates/engine/src/controller.rs", '"{}.json", p.from_id'): "a media number",
    ("crates/engine/src/controller.rs", '"{media}.json"'): "a media number",
    ("crates/text/src/lib.rs", 'f.join(format!("{code}.po"))'): "a language's catalog read, not made: the code a person chose from those the folder holds",
    ("crates/plughost/src/lv2.rs", '"editbrain-lv2-{}-{}"'): "an LV2 plugin's one-plugin bundle in the temporary folder: the process's number and a count",
    ("crates/engine/src/particle_glue.rs", 'folder.join(format!("{n}{end}")).exists()'): "a bake's name looked for, not made: the stem BakeParticles made through names::file_stem, numbered on",
    ("crates/engine/src/particle_glue.rs", 'folder.join(format!("{name}.mov"))'): "a bake's picture: that stem, numbered on a clash",
    ("crates/engine/src/particle_glue.rs", 'folder.join(format!("{name} matte.mov"))'): "its matte beside it: the same stem",
    ("crates/engine/src/particle_glue.rs", 'folder.join(format!("{name}.recipe.json"))'): "its recipe beside it: the same stem",
}


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def sources():
    for top, exts in (("crates", (".rs",)), ("python/editbrain_shell", (".py",)), ("python/editbrain_api/editbrain", (".py",))):
        for d, _subs, files in os.walk(os.path.join(ROOT, top)):
            if "/target" in d.replace(os.sep, "/") or "__pycache__" in d or "_pb2" in d:
                continue
            for f in files:
                if f.endswith(exts) and "_pb2" not in f:
                    yield os.path.relpath(os.path.join(d, f), ROOT).replace(os.sep, "/")  # as NEEDS_NONE names them, on Windows too


def in_tests(lines):
    """The lines of a Rust file's test modules (#[cfg(test)] at the margin, to the end of
    the item after it). Everything after the first was passed over before: controller.rs
    has one at line 1216, and its other 7,000 lines went unread."""
    out, i = set(), 0
    while i < len(lines):
        if not lines[i].startswith("#[cfg(test)]"):
            i += 1
            continue
        depth, opened, j = 0, False, i
        while j < len(lines):
            out.add(j)
            depth += lines[j].count("{") - lines[j].count("}")
            opened = opened or "{" in lines[j]
            if opened and depth <= 0 or not opened and lines[j].rstrip().endswith(";"):
                break
            j += 1
        i = j + 1
    return out


def code_part(c):
    print("== the code")
    unlisted, used = [], set()
    for rel in sources():
        lines = open(os.path.join(ROOT, rel), encoding="utf-8").read().split("\n")
        tests = in_tests(lines) if rel.endswith(".rs") else set()
        pat = RUST if rel.endswith(".rs") else PYTHON
        for i, ln in enumerate(lines):
            if i in tests or "temp_dir()" in ln or not pat.search(ln):
                continue
            near = "\n".join(lines[max(0, i - 8):i + 1])
            if "names::" in near or "check_file_name" in near:
                continue
            hit = next((k for k in NEEDS_NONE if k[0] == rel and k[1] in ln), None)
            if hit:
                used.add(hit)
            else:
                unlisted.append(f"{rel}:{i + 1}: {ln.strip()}")
    for u in unlisted:
        print(f"    {u}")
    c.expect(not unlisted, f"every name made from text goes through the rule or says why it needs none ({len(unlisted)} not)")
    stale = [f"{k[0]}: {k[1]}" for k in NEEDS_NONE if k not in used]
    c.expect(not stale, f"each place listed as needing none is still there ({', '.join(stale) or 'all'})")


def engine_part(c, e, d):
    print("== CheckFileName")
    bad = {"Act 1: Open": ":", "a/b": "/", "a\\b": "\\", "what?": "?", "star*": "*", 'say "hi"': '"', "a<b": "<", "a>b": ">", "a|b": "|",
           "tab\there": "control", ".hidden": "dot", "trailing ": "end", "trailing.": "end", "CON": "device", "lpt3.txt": "device", "x" * 256: "255"}
    for name, why in bad.items():
        r = e.check_file_name(name)
        c.expect(r["refused"] and (why in r["refused"] or why == "control" and "control" in r["refused"]),
                 f"{name[:20]!r} refused ({r['refused']!r})")
        c.expect(not e.check_file_name(r["made"])["refused"], f"  and {r['made'][:24]!r}, made from it, is taken")
    for name in ("MyFilm", "Jewelry Test", "Scene 3 take 2", "Cut v2.1", "Café 1080p"):
        c.expect(not e.check_file_name(name)["refused"], f"{name!r} taken")
    c.expect(e.check_file_name("Act 1: Open")["made"] == "Act 1- Open", "Act 1: Open is made Act 1- Open")

    print("== where files are made")
    try:
        e.close_project()
    except EngineError:
        pass
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if f.endswith((".ebp", ".ebp-wal", ".ebp-shm", ".wav")):
            os.remove(os.path.join(d, f))

    def refused(what, f):
        try:
            f()
        except EngineError as ex:
            c.expect(True, f"{what} refused ({ex})")
            return
        c.expect(False, f"{what} refused")

    refused("a new project named Act 1: Open", lambda: e.open_project(os.path.join(d, "Act 1: Open.ebp")))
    c.expect(not os.path.exists(os.path.join(d, "Act 1: Open.ebp")), "and no file made")
    good = os.path.join(d, "names.ebp")
    e.open_project(good)
    refused("Save as Cut: 2", lambda: e.save_project_as(os.path.join(d, "Cut: 2.ebp")))
    refused("Copy to What?", lambda: e.copy_project(good, os.path.join(d, "What?.ebp")))
    e.close_project()
    refused("Rename to A|B", lambda: e.rename_project(good, os.path.join(d, "A|B.ebp")))
    c.expect(os.path.isfile(good), "the project is where it was")

    e.open_project(good)
    seq = e.add_sequence("Act 1: Open", rate=(24, 1))
    presets = {p["name"]: p for p in e.render_presets()}
    wav = next((n for n, p in presets.items() if p.get("ext") == "wav"), None)
    c.expect(wav is not None, f"a WAV preset to render with ({wav})")
    was = CM.output_was(e.status())[0]
    if wav:
        e.set_output(folder=d)
        refused("a render to What?.wav", lambda: e.render(seq, wav, 0, 24, path=os.path.join(d, "What?.wav")))
        try:
            job = e.render(seq, wav, 0, 24)
            t0 = time.time()
            path = ""
            while time.time() - t0 < 20:
                j = next((j for j in e.status().renders if j.id == job), None)
                if j is not None and j.path:
                    path = j.path
                if j is not None and j.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.1)
            name = os.path.basename(path)
            c.expect(name.startswith("Act 1- Open ") and not e.check_file_name(name)["refused"],
                     f"the render named by itself from Act 1: Open is {name!r}")
        except EngineError as ex:
            c.expect(False, f"rendering Act 1: Open by its own name ({ex})")
        e.set_output(folder=was)
    e.close_project()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    code_part(c)
    engine_part(c, Engine(a.socket), a.dir)
    print(f"File names check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
