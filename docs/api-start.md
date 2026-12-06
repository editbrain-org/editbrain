# Starting with the API

Everything a person does in editbrain is done by the engine, and the engine does it for a script just as well: no window opens, no shell runs, and nothing of `editbrain_shell` is imported. This page is where to start. Each common job is a few lines of Python, and each is a script in `python/recipes/` that runs by itself (`--help` says how) and is run by the check `recipes` (`python/recipes_check.py`), which also holds the lines shown here to the scripts' own. So the lines on this page are lines that work.

What the page does not cover: every command and query by area is in [api.md](api.md), each one's fields in [api-reference.md](api-reference.md), and how the wire itself works (for a client not in Python) in `python/examples/01_the_wire.py`.

## The engine alone

The engine is one program, `editbrain-engine`: `target/release/editbrain-engine` in a checkout (after `cargo build --release`), `bin/editbrain-engine` in an installed release. It has no window. It listens on a socket and keeps its settings in a folder, and two environment variables say where:

| | | With none |
| --- | --- | --- |
| `EDITBRAIN_SOCKET` | The socket it listens on, and the one `Engine()` connects to | `$XDG_RUNTIME_DIR/editbrain/engine.sock`: the socket of the editbrain a person runs |
| `EDITBRAIN_CONFIG` | The folder of its settings, preferences, media locations and library list | `~/.config/editbrain`: that person's own |

A script that should not touch the editbrain someone has open gives its engine both, as the first recipe does. A script meant to work in the editbrain that is running (an assistant's, say) connects with `Engine()` and leaves both alone: what it does then is done to the project that person has open.

The Python client is `python/editbrain_api`: put it on the path and import `Engine`. In a checkout its messages are made from `proto/` by `bash scripts/gen_python_api.sh`; a release has them made.

Never start the shell (`scripts/editbrain`) to do something by script, and never import `editbrain_shell`: the shell is an interface for a person at a screen, and what it does it asks of the engine. Its actions (what keys and menus run) are for what is the interface's own: a layout, what is chosen in a panel, a theme. `python/engine_line.py` lists every action with the command it asks.

<!-- recipe: 01_start_engine.py -->
```python
def start(folder):
    """An engine of the script's own: (its process, its socket, the client). Its settings,
    preferences and library list are kept in `folder`, not in the person's own."""
    config = os.path.join(folder, "config")
    os.makedirs(config, exist_ok=True)
    sock = os.path.join(tempfile.mkdtemp(prefix="eb-"), "engine.sock")  # (a socket's path is short: 107 bytes at most)
    env = {**os.environ, "EDITBRAIN_SOCKET": sock, "EDITBRAIN_CONFIG": config}
    with open(os.path.join(folder, "engine.log"), "a", encoding="utf-8") as log:
        process = subprocess.Popen([runtime.program("editbrain-engine")], env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   start_new_session=True)
    for _ in range(100):
        try:
            return process, sock, Engine(sock)
        except OSError:  # not listening yet
            time.sleep(0.1)
    process.kill()
    raise RuntimeError(f"the engine did not start: {os.path.join(folder, 'engine.log')} says why")


def stop(process, sock, e):
    """Stop it: every change is saved already, renders and ingests still going are canceled."""
    e.stop_engine()
    process.wait(timeout=30)
    shutil.rmtree(os.path.dirname(sock), ignore_errors=True)
```

## A project and a bin

A project is a file. Opening one that is not there makes it, and every change is written as it is made: there is no save. A bin is an object of the project with a name and the list of what it holds.

<!-- recipe: 02_project_and_bin.py -->
```python
def project_and_bin(e, path, name):
    """The project at `path` open, with a bin called `name`: the bin's id."""
    e.open_project(path)  # made if it is not there
    for b in e.objects(kinds=["editbrain.bin"]):
        if b["props"].get("editbrain.name") == name:
            return b["id"]
    return e.add_object("editbrain.bin", {"editbrain.name": name, "editbrain.contents": []}, label=f"New bin {name}")
```

## Footage ingested, with transcripts and faces

`ingest` takes files, or folders whole, into a library ("" is the open project's own, made the first time in a media location: an engine with settings of its own has none, so there it is given a library's folder, made if missing, as the recipe's `--library` does) and answers at once with a job for each file. `wait_ingest` waits for them and gives each file's media key; a clip is made of a key. Transcription and the face search follow each file in when asked for, each in the background, each with its own wait.

<!-- recipe: 03_ingest.py -->
```python
def ingest(e, folder, bin, library="", transcribe=True, faces=True):
    """Every file under `folder` into `library` ("": the open project's own), and a clip
    of each in the bin: the clips' ids. A file that did not go in is said, not raised."""
    jobs = e.wait_ingest(e.ingest(library, [folder], transcribe=transcribe, faces=faces))
    for j in jobs:
        if j["state"] != "done":
            print(f"{j['source']}: {j['state']} {j['note']}", file=sys.stderr)
    keys = [j["key"] for j in jobs if j["state"] == "done"]
    if transcribe:
        for t in e.wait_transcribe(keys):  # the words said, with who speaks them
            if t["state"] not in ("done", ""):
                print(f"{t['key']}: transcript {t['state']} {t['note']}", file=sys.stderr)
    if faces:
        e.wait_faces()  # who is in each picture
    names = {j["key"]: os.path.splitext(os.path.basename(j["source"]))[0] for j in jobs}
    return e.put_in_bin(bin, media=[{"key": k, "name": names[k]} for k in keys])["made"]
```

Transcription needs its tools set up once on the machine (`e.transcriber()` says whether they are), and the face search its own (`scripts/faces_setup.sh`); asked for by name without them, `ingest` refuses and says what to run.

## A sequence cut by marks

Times are in flicks, 705,600,000 to the second, in which every frame rate's frame and every 48 kHz sample is a whole number. `storyboard` cuts clips in one after another from their marks; `edit_by_marks` is the three-point edit, one clip at a time, by the source's and the sequence's marks.

<!-- recipe: 04_sequence_by_marks.py -->
```python
def sequence_by_marks(e, clips, name, bin=0):
    """A new sequence in `bin` with each of `clips` cut in from its mark in to its mark
    out, end to end: the sequence's id."""
    seq = e.new_sequence(name, tracks=["V1", "A1", "A2"], bin=bin)["sequence"]
    for clip in clips:
        length = e.clips([clip])[0]["length"]
        e.set_marks(clip, mark_in=min(1 * S, length // 4), mark_out=min(3 * S, length))
    # A source track with no record track gets one added; an empty sequence takes the
    # first clip's size and rate. Left out, the preferences say, and may say "ask".
    done = e.storyboard(clips, sequence=seq, unpatched="add", match_first="match")
    if done.get("ask"):  # (never, with both answers given)
        raise RuntimeError(done["text"])
    return seq
```

## A cut from the words

Transcripts are searched across the project (`search_words`), and the edit list builds a cut from stretches of words: each row a clip's words from one to another, padded so that no word is clipped.

<!-- recipe: 05_cut_from_words.py -->
```python
def cut_from_words(e, phrases, name, bin=0):
    """A sequence of every place each of `phrases` is said, in the order given: its id
    (0 when none is said anywhere)."""
    e.edit_list_clear()
    for phrase in phrases:
        found = e.search_words(phrase)
        while found["pending"]:  # transcripts still being read into this machine's word index
            time.sleep(0.2)
            found = e.search_words(phrase)
        for hit in found["hits"]:
            e.edit_list_add(clip=hit["clip"], first=hit["first"], last=hit["last"])
    if not e.edit_list()["rows"]:
        return 0
    return e.make_sequence_from_edit_list(name, bin=bin)
```

## A script and its takes

A script is read into scenes of lines. A scene's takes are clips; the engine lines each up by itself as it is added, and again whenever its transcript or the scene's lines change: its transcript matched to the scene's lines, pass by pass, saying which lines each pass covers and how nearly as written.

<!-- recipe: 06_script_and_takes.py -->
```python
def script_and_takes(e, script, number, takes):
    """The script loaded, `takes` made the takes of the scene numbered `number`, and
    lined up: what GetSceneTakes says of them."""
    e.load_script(script)  # answered once the script is in the project
    scene = next(s["key"] for s in e.script()["scenes"] if s["number"] == number)
    e.add_scene_takes(scene, takes)  # lined up by the engine, in the background
    e.wait_line_up()
    return e.scene_takes(scene)["takes"]
```

## A render

<!-- recipe: 07_render.py -->
```python
def render(e, sequence, preset, path):
    """`sequence` rendered whole through `preset` to `path`: the file's path."""
    row = e.wait_render(e.render(sequence, preset, path=path))
    if row["state"] != "done":
        raise RuntimeError(f"the render {row['state']}: {row['note']}")
    return row["path"]
```

## Closing

<!-- recipe: 08_close.py -->
```python
def close(e, stop=False):
    """The open project closed; with `stop`, the engine stopped."""
    e.close_project()
    if stop:
        e.stop_engine()
```

## Waiting for jobs

Long work runs in the engine's background and its command answers at once. Each kind has a call that waits, and `status()` says how far each has got; the state stream (`e.subscribe()`) tells every change as it happens, for a script that would rather be told than ask.

| Work | Started by | Waited for by | In `status()` |
| --- | --- | --- | --- |
| Ingest | `ingest` | `wait_ingest(jobs)` | `ingest` |
| Transcription | `ingest(transcribe=True)`, `transcribe` | `wait_transcribe(keys)` | `transcribing` |
| Faces | `ingest(faces=True)`, `find_faces` | `wait_faces()` | `faces` |
| Takes lined up | the engine itself (`add_scene_takes`, a transcript or the script changed), `line_up_takes` | `wait_line_up()` | `line_up` |
| A render | `render` | `wait_render(job)` | `renders` |
| A generated shot or still | `generate` | `wait_generate(job)` | `generate` |
| A dialogue fix | `fix_line` and the others | `wait_dialogue(job)` | `dialogue` |
| A project's media gathered | `gather_media` | `wait_gather()` | |
| A library's files checked | `check_files` | `wait_check_files(library)` | `file_check` |

Each wait takes `timeout` (seconds) and raises `TimeoutError` past it.

## A command that needs an answer

Where a person would be asked something part way, the engine does not guess. The command changes nothing and its answer says what is to be asked: `"ask"` (which question), `"text"` (its words) and `"choices"`. The answer goes in the field of that name when the command is sent again, or the first time, as the recipe above gives `unpatched="add"` and `match_first="match"`:

```python
done = e.storyboard(clips, sequence=seq)
while done.get("ask"):  # "unpatched" or "match_first"
    done = e.storyboard(clips, sequence=seq, **{done["ask"]: next(iter(done["choices"]))})
```

Left out, the choice is the preference's (Settings), and only where that says to ask does the command answer with the question. A command the engine refuses raises `EngineError`, with why.
