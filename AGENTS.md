# For an agent or a script working with editbrain

editbrain is a video editor: an engine (Rust, the process `editbrain-engine`) that does the editing, playback, ingest and rendering, and interfaces that are its clients. The engine has no window and needs none.

**To do anything by script, start the engine alone and use `editbrain.client.Engine`. Never start the shell (`scripts/editbrain`), and never import `editbrain_shell` or PySide6:** the shell is one interface for a person at a screen, and everything it does it asks of the engine. A shell action (`run_action`, a key, a menu) is only for what is the interface's own: its layout, what is chosen in a panel, a view, a theme, a keymap.

## Start here

[docs/api-start.md](docs/api-start.md) has each common job as a few lines of Python, kept as scripts in `python/recipes/` that run by themselves (`--help`) and are run by a check: an engine started alone, a project and a bin, a folder ingested with transcripts and faces, a sequence cut by marks, a cut built from the words said, a script with its takes lined up, a render, closing.

```
cargo build --release                 # a checkout; a release has bin/editbrain-engine
bash scripts/gen_python_api.sh        # a checkout: the Python messages, made from proto/
.venv/bin/python python/recipes/01_start_engine.py --dir /tmp/eb --keep
```

- **The engine alone.** `target/release/editbrain-engine` in a checkout, `bin/editbrain-engine` in a release (`editbrain.runtime.program("editbrain-engine")` finds either). It listens on `$EDITBRAIN_SOCKET` (else `$XDG_RUNTIME_DIR/editbrain/engine.sock`, the person's own) and keeps its settings, preferences and library list in `$EDITBRAIN_CONFIG` (else `~/.config/editbrain`). Give a script's engine both, so it never touches the editbrain a person has open.
- **The client.** `sys.path.insert(0, "python/editbrain_api")`, then `from editbrain.client import Engine`; `Engine(socket_path)`, or `Engine()` for `$EDITBRAIN_SOCKET`. A method for each command and query, each with what it takes and answers in its docstring.
- **The reference.** [docs/api.md](docs/api.md) lists every command and query by area; [docs/api-reference.md](docs/api-reference.md) has each one's fields, made from `proto/editbrain/v1/*.proto`, which are the contract.

## Two rules

- **Jobs run in the background; wait for them.** Ingest, transcription, the face search, renders and the like answer at once with a job. Each has a call that waits: `wait_ingest`, `wait_transcribe`, `wait_faces`, `wait_render`, `wait_line_up`, `wait_generate`, `wait_dialogue`, `wait_gather`. `status()` and the state stream (`subscribe()`) say how far each has got.
- **A command that needs an answer replies `ask`.** Where a person would be asked something (a source track with nowhere to go, a first clip of another format), the command changes nothing and its answer has `"ask"` (which question), `"text"` and `"choices"`. Send it again with the choice in the field of that name (`unpatched="add"`), or give the choice the first time.

## Working on editbrain itself

[CLAUDE.md](CLAUDE.md) has the rules for the shell and the documents. A feature's logic goes in the engine, as a command or a query a script can send; the shell shows, asks and sends one command. `python/engine_line_check.py` holds that line (docs/testing.md, The engine line).
