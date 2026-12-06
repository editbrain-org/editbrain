# Architecture

editbrain is two programs. The engine does the editing, the playback and the rendering, and has no interface of its own. The shell is an interface to it, and only one of the interfaces it could have. This page is the map: what each part is, where it lives in the source, and which page says why it is the way it is.

```mermaid
flowchart LR
  subgraph clients [Clients]
    shell["The shell (Python, Qt)"]
    script["A script, or the Assistant"]
    tool["The media tool, converters"]
  end
  subgraph engine [editbrain-engine]
    api["Command and query queue"]
    edit["Project, timeline, sync rules, undo"]
    play["Transport, audio clock, decode cache"]
    comp["Compositor (GPU)"]
    jobs["Ingest, proxies, renders"]
  end
  hosts["Plugin hosts: one process a plugin"]
  lib[("Libraries: media, catalog")]
  proj[("Project: a file and a folder of bins")]
  shell -- "commands, queries, the state stream" --> api
  script --> api
  tool --> api
  api --> edit --> proj
  api --> play --> comp
  comp -- "pictures, through shared GPU memory" --> shell
  jobs --> lib
  play --> lib
  engine --- hosts
```

## The engine is the application

`editbrain-engine` owns the project, the audio device, the graphics card and the timeline. Everything it can do is a command or a query on its socket, described in `proto/editbrain/v1`; there is no other way in, and nothing is set only by a file. The shell that ships uses exactly that API, so anything the shell does a script can do, and a different interface can replace it without the engine changing. The engine also keeps what an interface would otherwise have to: the project (written as each change is made), undo, marks, where every timeline was left, bins and their views, settings. An interface can be closed and opened again, or swapped, and find everything where it was.

- The wire format, replies, the state stream and units: [api.md](api.md). Every command and field: [api-reference.md](api-reference.md), generated from the protos.
- How the engine works inside: [engine.md](engine.md).

Pictures are the one thing that does not cross the socket. The compositor draws each monitor's picture on the graphics card and hands it to the interface as a shared GPU texture, with no copy through main memory: [shared-display.md](shared-display.md).

## What the engine reads

Media enters by ingest and no other way. Ingest probes a file, keeps it where it is if it is already in a form the engine cuts (DNxHD, DNxHR, ProRes, CineForm, PCM), makes it into one if not, checks the result frame by frame against what FFmpeg reads, and catalogs it with an index of every frame. The engine therefore never plays a file it has not proved it can read exactly: [media-spec.md](media-spec.md).

A library is a folder of media with its catalog. A project names its media by library and id, never by path, so a project and its libraries move between machines and drives. A project is one small file and a folder with a file for each bin and each sequence, so several people can work in one project at once: [shared-projects.md](shared-projects.md), [large-projects.md](large-projects.md).

## Time

Sound is the clock. The audio device's callback counts samples, and the picture follows that count; nothing follows a wall clock. Timeline times are flicks (1/705,600,000 of a second), in which every common frame rate and every 48 kHz sample is a whole number, so nothing drifts and nothing rounds: [audio-engine.md](audio-engine.md), [transport.md](transport.md).

## The source

Rust, in `crates/`:

| Part | Crates |
| --- | --- |
| The engine itself: the command queue, playback, renders, everything behind a command | `engine` |
| The API's messages, generated from the protos | `api` |
| The edit model and the rules that keep sync, the same for every client | `timeline`, `sync` |
| The project on disk, and shared storage | `project`, `shared` |
| Media in: probing, transcoding, validation, the catalog, proxies | `ingest` |
| Decoding and the frame cache | `decode`, `cache`, `media` |
| Sound: the device, the mixer, the clock; effects and meters | `audio`, `audio-dsp` |
| Play, shuttle, seek and reverse, following the clock | `transport` |
| Picture: the GPU compositor, color, scopes | `compositor`, `color`, `scopes` |
| Pictures the engine draws itself | `title`, `titler`, `particles` |
| Pictures to the interface | `frameshare` (the engine's side), `viewer` (the interface's) |
| Plugins, each in a process of its own so a crash takes only itself | `plugins`, `plughost` (audio: CLAP, LV2, VST3); `ofx`, `ofxhost` (picture: OpenFX) |
| Cuts to and from other systems | `interchange` |
| What differs between operating systems | `platform` |

Python, in `python/`:

| Part | Where |
| --- | --- |
| The client library every Python client uses | `editbrain_api/` |
| The shell: windows, panels, menus, keys | `editbrain_shell/` |
| The panels, one file each, loaded and reloaded while running | `editbrain_shell/kinds/` |
| The checks: each drives a real engine (and, for the shell's, a real shell) through the API | `*_check.py`, run by `scripts/all_checks.sh` |

## The shell is one flavor

The shell is a client like any other. Its panels are Python files built on a small panel API, with the engine's state arriving as a stream of events; a panel can be changed and reloaded without restarting. Every action a person can take is a named action in a menu, with its key beside it, and the same action is what a script or the Assistant calls: [panels.md](panels.md), [design-guide.md](design-guide.md), [keys-and-mouse.md](keys-and-mouse.md).

## AI

An AI tool connects through an MCP connector, whose tools read what is open, look up the API and make edits; the Assistant panel is the same thing inside the app. What it changes arrives as a preview the editor keeps or drops: [ai-connector.md](ai-connector.md), [assistant-security.md](assistant-security.md), [ai-policy.md](ai-policy.md).

## Extending it

- **A script or another program:** talk to the socket. `python/editbrain_api` is a complete client; `python/bare_client.py` shows the wire format with no library at all.
- **A panel:** a Python file in the panels folder: [panels.md](panels.md).
- **An effect:** an audio plugin (CLAP, LV2, VST3) or an OpenFX picture plugin, found by a scan: [ofx.md](ofx.md), [compositing-audio-spec.md](compositing-audio-spec.md).
- **A codec:** behind the codec interface in `media`; what ships and under which license is in [dependencies.md](dependencies.md).

## Where things are decided

What is open, and the ideas agreed for later: [future.md](future.md). How the project is run once public, by its maintainer with agents, and how contributors are given access: [running-the-project.md](running-the-project.md). How a bug note is made, cleaned and sent: [bug-notes.md](bug-notes.md). Each feature's design and its reasons is in its own page in this folder; how to use a feature is in the help, `docs/help/`.
