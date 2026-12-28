# editbrain

Film and video editing software for professional work, built from the ground up by an editor with nearly 30 years in the cutting room. Free and open source, now in alpha.

It is near feature parity with Avid, Premiere and Resolve, and it does things differently, in ways the others do not:

- **Choose your interface.** Four ship: a classic source and record editor, a modern one, the cut as a script page, and the cut as cards on a canvas. Same project, same keys, switch any time. Or write your own.
- **Compare two cuts and merge them.** See what changed between two versions of a scene and take what you want from each.
- **Generate a shot with AI without leaving the edit,** on your own machine or a service you choose.
- **Nothing is an add-on.** Paint on the clip, effects shots out to Nuke and back, several people in one project at once: all standard.
- **Open to a script or an AI assistant.** The engine does the work and runs alone, with no window: a script makes a project, ingests, cuts by marks or by the words said and renders through a public API ([start here](docs/api-start.md)).

See [what it does](#what-it-does), [where it stands](#where-it-stands), or [build and run it](#running-it).

## Why it was built

With an AI agent and money to spend, anyone can now take a long-standing editor apart and build a copy of it. The question I asked was why anyone would. A copy inherits every problem of the original, and after nearly 30 years of cutting for a living I knew those problems well: I had pulled my hair out over them in Avid, in Adobe's editors and in Blackmagic's.

editbrain is the answer to every one of those complaints. It is not a copy of any of them. It is built from the ground up, starting from what went wrong in the cutting room and what should have been there instead.

What works in the established editors is kept: the keys an editor's hands already know, source and record, trim as a mode. What never worked is done again from nothing.

It is free software under the GPL (see License).

## What it does

- **Cutting by the keys:** source and record monitors, mark and cut, sync kept by rules the engine enforces, a trim mode with looped previews, multicam, bins with frames, stacks and lists.
- **Cutting by the words:** transcription from the app, a transcript panel, edits made in the text, captions and subtitles.
- **Versions:** two cuts of a sequence compared and merged; several people in one project at once.
- **Picture:** color management (ACES optional), correction with wheels, curves and secondaries, scopes, titles, masks, paint, stabilizing, tracking, speed changes, transitions, OpenFX plugins.
- **Sound:** cuts to the sample, a mixer with buses and keyframed levels, CLAP, LV2 and VST3 plugins, loudness meters.
- **In and out:** camera files and raw brought in by ingest, proxies, renders in the background, masters and uploads, OTIO, EDL, FCP 7 XML and AAF both ways, an Avid project converter.
- **AI, when wanted:** an MCP connector and an in-app Assistant whose edits arrive as previews to keep or drop, under a policy the project sets.

## One engine, any interface

The engine does the editing, the playback and the rendering and has no interface of its own: everything it can do is a command or a query in a public API, and every interface is a client of that API. What that gives:

- **Three shells ship, and each works its own way.** Classic is source and record monitors over a timeline. Modern is the same tools arranged around the picture, in drawers. Flow is clip cards on a canvas, the cut a thread through them. Each has tools the others do not, all three open the same projects with the same keys, and switching between them is like switching layouts ([docs/second-shells.md](docs/second-shells.md)).
- **Anyone can make a shell of their own.** A shell is Python on the same public API the four use, and a panel is one file ([docs/panels.md](docs/panels.md)). Write it by hand or have an AI write it: the [API reference](docs/api-reference.md) and the [design guide](docs/design-guide.md) are written to be handed to one.
- **The work belongs to the engine, not to an interface.** What a person does from a key or a menu is a command of the engine's, which a script or an AI assistant sends the same way with the engine alone ([docs/api-start.md](docs/api-start.md)), so a new shell starts with every feature the engine has. A check holds every action of the shell to that, and the procedures the shell still puts together itself are listed in [docs/future.md](docs/future.md).
- **The editor does not change when the interface does.** Sync rules, undo, playback and rendering are the engine's, the same under every shell.

## Where it stands

In alpha: the features are built and checked, and it has not yet been through a full production. It is developed on Linux with an NVIDIA graphics card, and its check suite is run there, on Windows 11 ([docs/windows.md](docs/windows.md)) and on macOS on Apple silicon; releases to install are made for all three ([docs/releases.md](docs/releases.md)). Integrated graphics is enough for simple 1080p cutting; grades, dissolves, scopes and UHD want a discrete graphics card (measured on Intel Iris Xe). Expect rough edges anywhere that has not been tried; the faults that are known are in [docs/future.md](docs/future.md), under Fixes owed.

## Documents

- [What editbrain holds to](docs/philosophy.md): what the project believes and why, for anyone thinking of helping
- [Architecture](docs/architecture.md): the parts, where they are in the source, and which page explains each
- [Open work and future](docs/future.md): the list of what is still to do, then the things agreed for later
- [Media spec](docs/media-spec.md)
- [Audio engine and master clock](docs/audio-engine.md)
- [Transport and sync](docs/transport.md)
- [Engine, compositor and API in depth](docs/engine.md)
- [The shared display](docs/shared-display.md): how the engine's pictures reach the monitors, and why
- [Starting with the API](docs/api-start.md): the engine alone, and each common job as a few lines that a check runs
- [The engine API](docs/api.md) and its [reference](docs/api-reference.md), generated from the protos
- [Panels and themes](docs/panels.md)
- [Keys and the mouse](docs/keys-and-mouse.md)
- [Dependencies and licenses](docs/dependencies.md)
- [The design guide](docs/design-guide.md): every panel, control and word the shell shows
- [Text and languages](docs/text.md): how text is reworded and translated, and how to edit a help page
- [Large projects](docs/large-projects.md): a bin is read only when it is opened
- [Converting an Avid project](docs/avid-conversion.md)
- [editbrain on Windows](docs/windows.md): setting up, running, and what works so far
- [Releases](docs/releases.md): the AppImage, the Debian package, Windows' installer and the macOS application, what is in them and how they are made
- The in-app help pages: `docs/help/`

An AI working on a running editbrain reads [docs/ai-harness.md](docs/ai-harness.md) first: what it can change without interrupting someone's session, and how to refresh or restart the shell. To connect Claude Code or another AI tool to it, see [docs/ai-connector.md](docs/ai-connector.md).

## Building and running it

On Linux (Debian, Ubuntu, Mint and their kin, or Arch), from a clone:

```
git clone https://github.com/editbrain-org/editbrain.git
cd editbrain
scripts/recover.sh
scripts/editbrain
```

`scripts/recover.sh` installs what is missing and builds: the system packages (with `sudo`, by apt or pacman), Rust (rustup), the shell's Python environment (`.venv`), then `cargo build --release`, and it checks that the engine starts. It lists anything it could not do; `--check` only reports. The engine draws with Vulkan, so the machine needs a graphics driver that has it (NVIDIA's, or Mesa's for AMD and Intel). After a change to the code, `cargo build --release` builds again. Windows is set up and built as [docs/windows.md](docs/windows.md) says (Setting up a machine). Releases to install without building, macOS's among them, are in [docs/releases.md](docs/releases.md).

`scripts/editbrain` starts the engine if it isn't running (it carries on after the shell closes; its log is `~/.local/state/editbrain/engine.log`), then the shell. `--restart` closes a running shell and engine and starts new ones (after a rebuild, say); `--detach` leaves the shell running in the background and returns at once, for a script or an AI tool. `--default` starts the default interface, as first installed and fresh every time, whatever has happened to your own (which it never touches): the way back if an interface won't start or has been changed out of recognition. Window ▸ Interface saves and loads whole interfaces as packages (one `.ebinterface` file each; see docs/panels.md, Interface packages). The shell runs from `.venv`, which needs PySide6 and numpy. On a Wayland desktop it runs on XWayland (the engine draws into the monitors by X11 window id) at the desktop's scale, unless the `shell.scale` preference says otherwise.

On a tiling window manager, tile only the main windows (titled `editbrain` or `<project> — editbrain`; the class is `editbrain`) and float the rest (Settings, dialogs), or they are tiled into the layout and push the main window about. Don't center them: menus are windows of the same class. For Hyprland (Omarchy's Lua config, in `~/.config/hypr/hyprland.lua`):

```
o.window({ class = "^editbrain$", initial_title = "negative:^(.* — )?editbrain$" }, { float = true })
```

After a lost machine, the same `scripts/recover.sh` on a fresh clone sets it up again. What git doesn't hold (settings, the library list, NAS mount lines, Claude's notes on the project) is saved by `scripts/recover.sh --backup <folder>` and put back by `--restore <folder>`; keep a backup somewhere that isn't the machine.

`scripts/all_checks.sh <folder for logs>` runs the whole check suite on an engine, settings and library list of its own, so it never touches yours; `scripts/quick_checks.sh` runs the few minutes of it that need no engine, screen or test media. Setting a machine up for them, running one check or a group (`ONLY=`, `GROUP=`), reading a run and writing a check are in [docs/testing.md](docs/testing.md).

## Layout

- `crates/`: `media` (time, frame descriptor, codec interface, transition blends, correction), `ingest` (probe, transcode, validation gate, catalog, proxies, peaks), `decode` (libavcodec through a C shim), `cache` (frame reader, decode pool, RAM cache), `audio` (output, mixer, master clock), `transport` (play, JKL, pacing), `compositor` (wgpu layers, LUTs, overlays, render readout), `timeline` (sequences and edits), `project` (the project file and undo), `sync` (sync rules), `title` (titles, mattes, generated pictures), `titler` (the Titler's vector titles), `particles` (particles), `interchange` (a cut to and from other edit systems: OTIO, EDL, FCP 7 XML, AAF), `shared` (shared storage and this machine's cache of it), `plugins` and `plughost` (third-party audio plugins, CLAP, LV2 and VST3, each hosted in an `editbrain-plughost` process of its own), `engine` (the `editbrain-engine` process), `api` (generated protobuf), `test-plugins` and `test-vst3` (plugins for the checks only, never shipped); `color`, `scopes` and `audio-dsp` are copied in from FilmCraft (see each crate's NOTICE)
- `proto/`: command and state stream schema
- `python/editbrain_api/`: the Python client (`editbrain.client`), with the generated protobuf modules (`scripts/gen_python_api.sh`, needs `.venv` with grpcio-tools)
- `python/editbrain_shell/`: the PySide6 shell, one interface over the API
- `python/editbrain_ai/`: the AI connector and the in-app Assistant
- `python/editbrain_gen/`: generators, here and on services elsewhere
- `python/editbrain_avid/`: the Avid project converter, in a venv of its own (`scripts/avid_setup.sh`)
- `python/`: also the checks (`*_check.py`, run together by `scripts/all_checks.sh`), worked examples (`examples/`) and plugins (`plugins/`)
- `spikes/`: throwaway experiments

The build plan and the decision notes are in `docs/`. To change editbrain, read [CONTRIBUTING.md](CONTRIBUTING.md).

## Ingest

```
cargo build --release -p ingest
target/release/editbrain-ingest --library <library dir> add <files or folders>
target/release/editbrain-ingest --library <library dir> run --workers 2
target/release/editbrain-ingest --library <library dir> status
```

The library folder holds `catalog.db` (job queue, media and frame index) and `media/` (transcoded files). `run` can be interrupted at any point and run again: finished jobs are never redone. `scripts/m1_check.sh <work dir>` runs the M1 acceptance check.

## Frame reader and decode

Building needs FFmpeg's development files: `sudo apt install libavcodec-dev libavutil-dev` (`scripts/recover.sh` installs them by pacman or apt).

```
scripts/m2_media.sh ~/editbrain-test/m2   # five 60-second DNxHR HQ test clips, ingested
cargo build --release -p cache
target/release/m2_check --library ~/editbrain-test/m2/lib    # M2 acceptance check
```

`m2_check` evicts the clips from the OS page cache, plays five streams at 23.976 fps, times cold random-frame requests, and compares decoded pixels with FFmpeg's own decode.

## Audio engine

Building needs the ALSA and D-Bus headers: `sudo apt install libasound2-dev libdbus-1-dev` (`scripts/recover.sh` installs them by pacman or apt).

```
scripts/m3_media.sh ~/editbrain-test/m3/hour24.mov                 # 60 minutes, 24 tracks, 12.5 GB
cargo build --release -p audio
target/release/m3_check --file ~/editbrain-test/m3/hour24.mov       # M3 acceptance check (an hour); --seconds 20 for a smoke test
```

## Transport and sync

Play, pause, seek, step, JKL and reverse, with video paced off the audio clock every display refresh. Design in `docs/transport.md`.

```
scripts/m4_media.sh ~/editbrain-test/m4             # beep-and-flash clips: 60 min at 23.976, 10 min at 29.97 and 59.94 (130 GB)
cargo build --release -p transport
target/release/m4_check --library ~/editbrain-test/m4/lib --rate 23.976    # M4 acceptance check (an hour); --seconds 10 for a smoke test
```

## License

editbrain is designed by Alan Edward Bell. Copyright © 2026 Alan Edward Bell.

It is free software under the [GNU General Public License, version 3 or later](LICENSE), with [additional terms](ADDITIONAL-TERMS) under the license's section 7:
- any work containing or based on editbrain must keep the notice and, where it shows legal notices (an About page), say "Based on editbrain, designed by Alan Edward Bell.";
- a modified version must be marked as changed and not presented as editbrain;
- the name "editbrain" is not licensed for modified versions: a version others receive must have a different name.

The libraries, fonts and models editbrain uses keep their own licenses: see [docs/dependencies.md](docs/dependencies.md). In the app: Help ▸ About editbrain.
