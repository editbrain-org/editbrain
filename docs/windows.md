# editbrain on Windows

The engine builds and runs on Windows 11 (Vulkan), the shell connects to it over a named pipe,
and the two share the display as on Linux. Ingest, editing, playback with sound, the scopes,
audio plugins (CLAP and VST3), export and the tool environments work. What doesn't is listed
under "Not working yet", at the end.

Measurements here are from the test laptop (an RTX 4070 with Intel integrated graphics, a
144 Hz panel).

## Installing a release

Windows' installer ([releases.md](releases.md)) puts editbrain in the Start menu with everything it needs in its own folder: nothing below has to be set up to run it. The rest of this page is for building it from source.

## Setting up a machine

Everything below installs per user except the C++ build tools; nothing else needs an administrator.

1. **The C++ build tools** (Rust's MSVC target and the FFmpeg and C++ shims need them):
   `winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"`.
   It asks for an administrator once.
2. **Rust**: `winget install Rustlang.Rustup` (the stable `x86_64-pc-windows-msvc` toolchain).
3. **FFmpeg**: `winget install Gyan.FFmpeg.Shared` (9.0.2, GPL, as Linux has it). `crates/decode`'s
   build finds it where winget puts it, or wherever `FFMPEG_DIR` says (a folder with `include\`,
   `lib\` and `bin\`), links avcodec and avutil, and puts FFmpeg's DLLs, `ffmpeg.exe` and
   `ffprobe.exe` beside the programs in `target\release` (the engine runs ffmpeg by name, and
   Windows looks in the program's folder first). Off Windows, without `FFMPEG_DIR`, the build
   uses pkg-config. A release is built against the FFmpeg it carries instead
   (`scripts/make_release.py` sets `FFMPEG_DIR` to it).
4. **libclang** (the audio crate's time stretching makes its bindings with it): the `libclang`
   package from PyPI has the DLL, so no LLVM install is needed. In a Python environment of its own:
   `uv venv %LOCALAPPDATA%\editbrain-build\clang` then `uv pip install --python ... libclang`, and
   set `LIBCLANG_PATH` to its `Lib\site-packages\clang\native` before building.
5. **Python**: the shell's `.venv` with Python 3.12, made by uv (`pip install --user uv`, then
   `python -m uv venv --python 3.12 .venv` and
   `python -m uv pip install --python .venv\Scripts\python.exe -r scripts\requirements-shell.txt`).
   Avoid the Microsoft Store's Python for environments: it quietly moves anything written under
   AppData somewhere else, which breaks them.
6. **Build**: `cargo build --release --workspace --exclude gpu-share --exclude display-share`.
   Those two are Linux's spikes (Unix sockets, X11) and don't build on Windows; plain
   `cargo build --release` stops on them. A running engine holds `editbrain-engine.exe` open,
   and Windows won't replace it: stop the engine first (File ▸ Quit, or `Engine().stop_engine()`).
7. **The tool environments** (transcription, faces and the rest): `scripts\tool_setup.py <tool>`
   for each (`--list` says what each takes). See Parity 6.

Git: the repository keeps LF line endings everywhere (`.gitattributes`), and Git for Windows
converts to CRLF by default; check with `git ls-files --eol` before committing that nothing
reads `i/crlf`.

## Running it

```
scripts\editbrain.cmd
```

It makes the Python API from `proto\` when a proto is newer, starts the engine if it isn't
answering (its log is `%LOCALAPPDATA%\editbrain\engine.log`; it runs on after the shell closes, as
on Linux), then the shell. `--restart` stops the engine (StopEngine), waits for its pipe to go and
starts both again; `--detach` leaves the shell running and returns at once; `--default` is the
default interface. The launcher is `scripts\launch.py`.

Where things are: settings, the library list and `machine.json` in `%APPDATA%\editbrain`; the
engine's connection is the named pipe `\\.\pipe\editbrain-<socket path>` (`platform::ipc`,
`editbrain.runtime`), the socket path being `%TEMP%\editbrain\engine.sock` unless
`EDITBRAIN_SOCKET` says otherwise. A pipe can't be claimed while any instance of it is open,
and an engine told to stop holds its own until its process exits, about 0.4 s after StopEngine
is answered: an engine started then waits for it, up to 5 s, and its log says how long; one
started beside an engine that is serving (it takes a connection) is refused at once.

## What differs from Linux

- **Display.** Shared display, as on Linux (`docs/shared-display.md`, route B): the
  engine composites into D3D11 textures it shares with the shell, whose viewer
  (`editbrain_viewer.dll`, D3D11) draws them into each monitor's HWND with a flip-model
  swapchain; Linux's viewer uses GL. `EDITBRAIN_DISPLAY=window` has the engine present into
  the windows itself instead, with a Vulkan swapchain on each (`engine::client_window`).
- **Scopes.** Painted on the processor as on Linux and put into their windows by GDI
  (SetDIBitsToDevice) instead of X images. An HWND fits in 32 bits, so `ScopeWindow` is the same.
- **Thread priority.** The render and upload threads get the thread priority standing for their
  nice level (SetThreadPriority); the audio thread is in MMCSS's Pro Audio task (cpal's WASAPI
  stream thread joins a task itself; asking again is refused with 1552, which is not a refusal).
- **Trash.** The Recycle Bin, on volumes that have one. A network drive, a NAS, or a volume with
  no bin (a LucidLink filespace, mounted as a fixed drive at `C:\Volumes\<filespace>\Files`),
  where Windows would delete for good, gets a Trash folder of its own at its top, as Linux's
  drives do: `.Trash-<user>` (the login's name; hidden), with `files` and `info` and the same
  `.trashinfo` records Linux writes (`engine/src/trash.rs`, `put_in`, shared by both).
- **Choosers.** Qt's side lists drive letters only; the shell adds every mounted volume, folder
  mounts included (LucidLink's), and network drives that can be opened now
  (`editbrain.volumes`). On macOS Qt's side lists no volume (`/Volumes` is hidden) and the
  shell adds each one mounted there, drives and network shares.
- **The first media location's drive.** `volumes.local_drives` takes the fixed drives
  (GetDriveTypeW) whose volume lies on a disk (IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS). A
  LucidLink filespace says it is a fixed drive of a petabyte, all of it free, but has no disk
  under it, so the largest drive offered for media is never a filespace.
- **Processes.** `editbrain.runtime.alive`, `new_group`, `end_group` and `exec_again` stand in
  for `os.kill(pid, 0)` (which on Windows ends the process), process groups and `execv`;
  `started_at` tells a process from a later one given its pid.
- **Helper processes** (proxies, renders, passes) are paused without SIGSTOP (Parity 4).
  They and the engine's workers (speech, generation, titles, transcription, the automatic
  mask, optical flow) die with the engine through a job object (see Audio plugins on Windows).
- **Export's sound** goes to FFmpeg over a named pipe (Parity 5).
- **PyTorch** in the tool environments is CUDA's build (Parity 6).

## Sound

On the test laptop the default device is "Speakers (Realtek(R) Audio)" through WASAPI, shared
mode, its mix format **48000 Hz, 2 channels, f32**, so the engine's 48 kHz rule passes and it
plays: three seconds with no underruns, starved frames or timestamp jumps, the longest callback
106 µs.

- `BufferSize::Fixed(512)` is ignored in shared mode: the callback comes every device period,
  480 frames (10 ms), now and then 1056.
- A device at another rate is opened at its own rate and played through editbrain's own
  resampler (`audio_dsp::resample::SincResampler`, a 128-tap Kaiser-windowed sinc, flat to
  about 20 kHz at 44.1 kHz with nothing above 22.05 kHz folded back). The engine
  mixes at 48 kHz as ever and the clock counts 48 kHz samples; what the resampler holds (its
  1.3 ms read-ahead and up to a mix block) is added to the device's latency, so the picture
  stays with the sound. The device's name in the engine's status says so: "… (44100 Hz,
  converted from 48 kHz)". Not WASAPI's own conversion (cpal's AUTOCONVERTPCM) and not
  exclusive mode, which takes the device from every other program.
- The device's channels are stereo. More come with the 5.1 work, which carries layouts to the
  device.

## Parity

What Windows has, to be worked on as Linux is. Each item names the checks that hold it.

1. **The resampler on a sound device at 44.1 kHz.** `m3_check` at the device's
   48 kHz, with `EDITBRAIN_AUDIO_RATE=44100`, and with the Speakers' default format set to
   44100 Hz (Sound settings, then set back to 24 bit, 48000 Hz). On the m3 file (24 tracks),
   30 s each, all pass with 0 xruns, 0 starved frames, 0 timestamp jumps and 0 wrong blocks:

   | Device | Blocks checked | Max callback | Latency |
   |---|---|---|---|
   | 48 kHz, as is | 3006 | 251 µs | 1523 samples |
   | 48 kHz opened at 44.1 kHz | 2819 | 288 µs | 2093 samples |
   | Speakers at 44.1 kHz | 2819 | 135 µs | 1623 samples |

   The device reads "Speakers (Realtek(R) Audio) (44100 Hz, converted from 48 kHz)" in both
   44.1 kHz runs.
2. **The shared display**, route B (`docs/shared-display.md`, Measured), the default. JKL by
   eye is no different from the engine's own windows; `EDITBRAIN_DISPLAY=window` is the
   fallback.
3. **Audio plugins hosted, CLAP and VST3**: `editbrain-plughost`'s
   channel to the engine is its stdin and stdout, its editors windows of Windows' own (the
   design below); `plugins` and `plugins_shell` pass in `windows_checks.py`. LV2 is not hosted
   (Not built).
4. **Pausing helper processes** (proxies, transcription, passes) without
   SIGSTOP, through `crates/platform` (NtSuspendProcess and NtResumeProcess, a helper's whole
   process tree for its group); `fast_track` passes in `windows_checks.py`.
5. **Exporting picture with sound in one pass**: the sound goes to FFmpeg over
   a named pipe of the engine's own (only this user may open it, local only), which FFmpeg opens
   by its name; compositing, m7c_output, m7c_output_picture, m7c_output_panel, frame_export and
   output_match pass in `windows_checks.py`.
6. **The tool environments**: `scripts\tool_setup.py <tool>`
   builds what each `scripts/<tool>_setup.sh` builds (the same requirements, the same pinned
   packages, the same model files checked by the same SHA-256), on either system; the shell's
   Python side finds `venv\Scripts\python.exe` (`editbrain.runtime.venv_python`), and the
   transcriber's "install by hand" line is PowerShell's on Windows. PyTorch is CUDA's build on
   Windows (`runtime.cuda_torch`). All eight build, and the tool checks pass. The checks look
   for them at `C:\editbrain-tools\<tool>` when a tool's variable isn't set. Tesseract's
   installer asks for administrator approval.
7. **A whole `scripts\windows_checks.py` run**: 187 checks,
   181 passed, 5 failed, 1 skipped (hyprland_place, Hyprland's own); cargo test ok. The five
   failures are speed, not function (Known problems, below); m7_timeline's one failed click
   passes 3 times in 3 alone. crash_engine and crash_engine_after run when named (`--only`),
   as on Linux.

## The check suite

On Windows it is `scripts\windows_checks.py <folder>`: all_checks.sh's own list, on an engine
and settings of its own under `%LOCALAPPDATA%\editbrain-checks`, with `PYTHONUTF8=1`, the
screen held on. It is refused while any other engine runs; quit editbrain first.

- Tool environments are found as `Scripts\python.exe`, stand-in transcribers are real
  environments, and windows are read back from the screen (`check_media.screen_pixels`) where
  Linux uses xwd.
- An engine stood in for by a check (editbrain open, as the library worker and the media tool
  tell it) is a named pipe (`check_media.EngineStandIn`) where Linux has a Unix socket; a
  program stood in for (Nuke, Fusion) is a batch file; the core a thread is on is
  `GetCurrentProcessorNumber` where Linux reads `/proc`.
- Paths are compared as each side writes them: the catalog's and Nuke's with `/`, a
  traceback's with `\`.
- The shell is quit alone by Ctrl+Break rather than SIGTERM (its windows closed, which is
  Quit, without a console). Processes are found by command line, the Recycle Bin is read for
  what a check trashed, and text is read and written as UTF-8.
- ui_scale follows the shell started again at a new size (a new process on Windows, by the
  parent each records).
- crash_engine ends the checks' engine with an access violation's exit code (0xC0000005),
  which the runner names as the crash it is, with any dump Windows Error Reporting kept; it
  and crash_engine_after run only when named.
- Skipped, saying why: hyprland_place (Hyprland's own).
- The test media is made by `scripts\test_media.py <folder>` (the same files as
  `scripts/test_media.sh`, by the same FFmpeg arguments, on either system; tens of GB and
  hours for the whole), into `C:\editbrain-test-media` (the runner's default;
  `EDITBRAIN_TEST_MEDIA` names another), which the runner names as the checks' `test-media`
  location; without it the checks of the m5 library are skipped. It is not in
  `%LOCALAPPDATA%` because Windows keeps what a packaged app's terminal writes there in the
  app's own package folder, which goes with the app and which programs outside it don't see.

## Audio plugins on Windows: the design (Parity 3)

What Linux has stays as it is: a plugin runs in an `editbrain-plughost` process of its own,
one per insert, so a plugin that crashes or hangs takes only itself down; the engine sends
each block and its parameter changes and gets the block back (`plugins::proto`'s frames);
the host serves `load`, `process`, `values`, `state`, `editor` and the rest. What
differs on Windows is only how the two processes talk, how the host waits, and the editor's
window.

- **The channel: the host's stdin and stdout.** Windows can't hand a child an open socket as
  its fd 3. The engine starts the host with both piped (anonymous pipes, private to the two
  processes: no name another process could open, so nothing to guard as the viewer pipe is
  guarded); the same frames go over them, the engine writing to its stdin and reading its
  stdout, stderr left as the engine's for the host's own messages. A plugin's DLL printing to
  stdout would break the frames, so the host first keeps its stdout's handle for the
  channel, then points its stdout (the handle and the C runtime's fd 1) at stderr, before it
  loads any plugin.
- **The engine's side.** Linux's `Conn` reads with a timeout and peeks without waiting
  (`poll_editors`); an anonymous pipe can do neither. A thread reads whole frames from the
  host's stdout into a queue: a request waits on the queue with its timeout, a peek looks at
  the queue, and the host's end (its pipe closed) is the queue's end, said as a crash is said.
- **The host's loop.** Linux's polls fd 3, the X connection and what the editor waits on. On
  Windows a thread reads the engine's frames from stdin and sets an event; the host's main
  thread waits on that event and its window messages together (`MsgWaitForMultipleObjects`,
  16 ms while an editor is open), handles each frame, and pumps the messages,
  which is how a Windows editor runs.
- **Dying with the engine.** `Helper::die_with_parent` is a job object the engine makes
  once, set to end its processes when the engine ends (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`):
  Linux's PR_SET_PDEATHSIG. Such a helper is created suspended and started only by
  `platform::process::spawn` (or `output`), which puts it in the job and then lets it run,
  so nothing it starts itself is left outside; a source test holds every caller to them. On
  Linux `spawn` starts it from a thread kept for the engine's life, as PR_SET_PDEATHSIG
  fires when the starting thread ends, not the engine. That thread is made by
  `helper_stage`, from the main thread, so it has the process's own niceness, and the
  helper sets on itself the niceness of the thread that asked for it (19 at least for
  `low_priority`), as a helper started from that thread would have had: a background
  render's FFmpeg at 19, a fast-tracked ingest's at the engine's own.
  On Linux a helper is started without forking the engine (a fork copies its page tables and
  holds its threads): the engine runs its own program again with `--editbrain-helper-stage`,
  which sets niceness, process group, PR_SET_PDEATHSIG and fd 3, then becomes the helper
  (`platform::process::helper_stage`). Windows needs none of it: it has no fork.
- **Formats.** CLAP: a `.clap` file is a DLL, loaded as on Linux (clap-sys, libloading). VST3:
  the bundle's `Contents\x86_64-win\<name>.vst3` (or a single-file `.vst3`), a DLL, loaded
  through the same `vst3` crate. LV2 is not hosted on Windows (lilv, which reads LV2's
  bundles, is a C library not built for Windows here): LV2 plugins stay listed, and loading
  one says so. CLAP and VST3 are what Windows' plugins mostly come as. A 32-bit plugin isn't
  loaded, saying so: there is no plugin bridging.
- **Editors.** A top-level window of the host's own, named for the plugin, the editor put in
  it as a child. Not owned by the shell's main window as Linux's is (WM_TRANSIENT_FOR): on
  Windows a window owned by another process's ties the two processes' input together, and
  the shell, waiting on the engine while the editor opens, holds it up for the engine's 20 s.
  It is shown without taking the focus, and raised without it (`CLAP_WINDOW_API_WIN32`, VST3's
  `kPlatformTypeHWND`). Closing it, and the plugin asking for a new size, go as on Linux.
- **Checks.** `plugins` and `plugins_shell` run in `windows_checks.py`, with the test plugins
  (`crates/test-plugins`) built as a `.clap` and a `.vst3` DLL as on Linux.

## Sharing a project with Linux

An audit, read in the code, of one project shared between a Windows machine and a Linux
machine, on a NAS over SMB or across LucidLink. **Fact** means read in the code or tried;
**guess** means inferred.

### What works

- **Bins, sequences and the project file name media by key** (`<part id>#<n>`), not by path
  (fact: docs/shared-projects.md, `engine/src/libraries.rs`); peaks, thumbnails and transcripts
  by media id (fact: `ingest/src/peaks.rs`, `catalog.rs`). LUT names with `/` or `\` are refused.
- **Media locations by name** (fact: `ingest/src/locations.rs`): a file inside a location is
  kept as `@name/rest` and found through each machine's own folder for that name
  (`location <name> = <path>` in engine.conf, `%APPDATA%\editbrain\engine.conf` on Windows).
  Names are case-sensitive. A library is found by its id, looked for in the locations, so each
  library folder must be inside a location on both machines.
- **Machines** (fact: `engine/src/machine.rs`, `catalog.rs`): each has a random id and a name
  (on Windows the computer's name, lower case) kept in machine.json; only a part's own machine
  writes it, others read a copy. The id stays the same from one start to the next.
- **Locks between machines** (fact: `engine/src/locks.rs`): JSON with a heartbeat; another
  machine's lock goes stale when its beat hasn't moved for 120 s by this machine's clock.
- **SQLite never live on shared storage** (fact: `project/src/lib.rs`, `catalog.rs`): projects,
  history and catalogs are worked on locally and published as copies, once the storage is known
  to be shared.
- **File names editbrain makes** are safe for Windows (fact: `ingest/src/names.rs`,
  `project/src/store.rs`: no colons, device names or trailing dots), and text is written LF.
- **Shared storage is recognized with no setup** (fact: `platform/src/fs.rs`): on Linux
  CIFS/SMB and FUSE (LucidLink); on Windows network drives, shares and LucidLink's volumes
  (a fixed NTFS volume to Windows). Without it Windows would open projects and catalogs live
  on the share in WAL mode.
- **Catalog paths are kept with `/` everywhere** and read with either separator (fact), so
  media ingested or proxied on Windows is online on Linux, and "already ingested elsewhere"
  matches across the two. Windows' own `\` would be one file name to Linux.
  One corner, accepted: a path kept on Linux is read as Windows' if it has a `\` and no `/`
  after a location's name, so a source file named with a `\` at the very top of a location
  would be misread (editbrain's own names never hold one: the file-name check refuses it).
- **Paths on Windows are canonical without the verbatim prefix** (`\\?\`) and compared
  without case (fact). Windows' own canonical form is verbatim (`Z:\` becomes
  `\\?\UNC\<nas>\<share>`, LucidLink's `C:\Volumes\<filespace>\Files` becomes
  `\\?\C:\Volumes\<filespace>\Files\`), and in a verbatim path `/` is not a separator: a
  Linux-written `media/x.mov` joined to one doesn't exist, prefix comparisons with roots and
  locations written as `Z:\…` fail, and the local cache, named by a hash of the path, could be
  made twice for one catalog. So the prefix is taken off.
- **Free space is known on Windows** (fact: `platform::fs::free_bytes`), so making a project's
  library or this machine's part has room to go by.
- **A crashed Windows engine's locks go stale on that machine** (fact:
  `platform::process::alive` knows whether a process is alive), so its open, bin and history
  locks are let go and the next run's history is not opened as `<who>-2.ebh`.
- **Move to Trash on a NAS or LucidLink from Windows** goes to a Trash folder of the
  volume's own, `.Trash-<user>` at its top (see "What differs from Linux"; fact:
  `platform/src/recycle.rs`). Linux's own on the same share is `.Trash-<uid>` (`.Trash-1000`,
  say), so each system's Trash shows its own deletions.

### What breaks

- **A project's library on a second machine** (not Windows' own): a machine that ingests
  into a project puts the media in a part of the project's library, its own part, when a
  part of that library is in one of its media locations. With none of it there (a machine
  with only a drive of its own, the library never copied to it), it has no way to know the
  library and makes a new one. Clips still play; the project then has two libraries. Copy
  the library's folder to the machine's media drive before ingesting there.

### Risky, less likely

- **Clocks**: the short write lock `.<file>.writing` counts as stale 20 s after its modified
  time by this machine's clock (fact: `shared/src/lib.rs`), so clocks more than about 20 s
  apart could take a lock still held.
- **Modified times over SMB** (fact: one NAS, a QNAP, sets a file's time about 34 ms after an
  SMB write, docs/shared-projects.md; catalogs go by hashes instead): bins' stamps in the
  project index won't match, so bins are read again and lazy loading is lost
  (`project/src/lib.rs`).
- **Case**: locations must be written alike everywhere, in the same case (location names are
  case-sensitive).
- **Renders**: their hash includes the clip's path and modified time as text (fact:
  `renders.rs`), so each machine renders the same cut itself (time, not correctness).
- **History**: per machine and login (fact: `editing.rs`); the uid is 0 on Windows, so two
  Windows logins on one PC share a name. Undo doesn't move between machines.
- **People**: the user's name is the login on Windows and the full name on Linux (fact:
  `platform/src/user.rs`), so one person shows as two unless Settings ▸ Your name matches.
- **Names Linux allows and Windows doesn't** (a `:` in an imported file's name) arrive mangled
  by Samba (guess).

### Set up first

On Windows:

1. Map the NAS to a drive letter and use only that form everywhere (locations, project folders).
2. Set `EDITBRAIN_SHARED_ROOTS` (a user environment variable, `;` between) to the shared
   roots, e.g. `Z:\;C:\Volumes`, for the Python side's check.
3. The same location names, in the same case, as Linux's engine.conf: e.g.
   `location nas = Z:\editbrain` on Windows and `location nas = /mnt/nas/editbrain` on Linux;
   likewise `location lucid = C:\Volumes\<fs>\Files\…` and Linux's LucidLink mount.
4. Clocks synced (Windows Time on Windows, NTP on Linux), within a few seconds.

How to use it:

- A machine with none of the project's library in its media locations makes a library of
  its own when it ingests (What breaks): copy the library's folder to its media drive first,
  or ingest on one machine only.
- Move to Trash from Windows on the share or on LucidLink goes to the share's `.Trash-<user>`
  folder, not the Recycle Bin: restore from there by hand (or from Linux's file manager, which
  reads the same format, under that name).

## Not working yet

### Not built

- **LV2 plugins** are listed from `Common Files\LV2` but not hosted (CLAP and VST3 are). It
  needs lilv (with serd, sord, sratom and zix) built for Windows, a host for LV2's Windows UI
  type, and the plugin checks with an LV2 test plugin; most of the hosting is shared with
  Linux already. About a day's work.
- **Plugin bridging**: a 32-bit plugin isn't loaded.
- **One output stream kept across sessions**, on both systems (shared audio code: the
  callback's per-session state, device changes, the resampler). See "Opening a clip builds a
  new sound stream", below.
- **More than two device channels**: with the 5.1 work.
- **A project's library found by a machine that has none of it** (Sharing a project with
  Linux, What breaks): the project does not itself say which library is its own.
- **The Python side's shared check on Windows** without `EDITBRAIN_SHARED_ROOTS`.
- **`gpu-share` and `display-share`** (Linux's spikes) don't build on Windows.
- **hyprland_place** is Hyprland's own check and is skipped.

### Known problems

Mostly speed, not function. The first five fail checks in a whole run.

- **Missed refreshes on a laptop with two graphics chips.** On a laptop whose built-in screen
  is driven by its integrated chip, editbrain renders on the faster discrete one, and each
  picture crosses to the chip that drives the screen. The viewer's handoff (waiting on the
  engine's fence and copying the image) is 0.6 ms at the median and, now and then, about
  4.5 ms; its image then comes back half a refresh late (10.5–11 ms on a 144 Hz panel, where
  a refresh is 6.9 ms). Most of those still reach the screen in time: over two runs of about
  80 s on the test laptop's 144 Hz panel, DXGI's frame statistics showed 3 refreshes repeating
  the previous picture out of about 11,500, each run, with no picture left unshown, against
  37 and 10 late hand-backs. With the engine and viewer on the chip that drives the panel,
  the late hand-backs all but stop (1 in 60 s still, 0 in 30 s of play). So the engine counts
  from what the screen did: the viewer reads DXGI's frame statistics after each present, and
  `missed_vsyncs` is the refreshes that showed the picture before again when a new one was
  due, and new pictures never shown; `late_hand_backs` is the images handed back more than
  1.5 refreshes after the one before, logged as shown in time unless the screen missed. A still
  picture is handed over every refresh, so the same picture shown again for a refresh is logged
  and not counted. Where the statistics can't be read, `missed_vsyncs` counts late hand-backs,
  and the engine's log says so once. A monitor on the discrete chip's own output is expected to
  avoid the late hand-backs, and so is the system's setting that drives the built-in screen
  from the discrete chip; neither is tried yet. Presenting on the adapter that drives the
  window's display is in [future.md](future.md), Platforms and display.
- **Proxies' cold start.** m7_proxies hd8/half: the first 4× shuttle reaches 36–73 frames a
  second against 96 and the sound runs dry; the second pass in the same run reaches 96 with
  none starved. Likely the laptop's power or heat (to recheck on mains at full power).
- **Ctrl+Break doesn't reach a shell the checks start.** It ends the venv's launcher but never runs the shell's own handler, though a launcher's Python child in a test gets it; the checks end their shells by pid instead, and nothing in editbrain stops a shell this way (`scripts\launch.py --stop` closes its main window, and an installed shell has no console).
- **Opening a clip builds a new sound stream.** Each session (each clip opened in a monitor)
  opens the device afresh: on Windows WASAPI's stream takes ~55 ms each time (358 ms the
  first), most of match_frame's 105 ms against 100.
- **Listing many libraries.** With 150–174 libraries, the libraries and their uses (what
  `GetProjectsAndLibraries` reads) take ~69 ms: ~590 file queries at 24–40 µs each on NTFS
  (filter drivers). Listing folders in place of asking each path would save about half, not
  enough on its own. The Projects and libraries window asks it on a thread, so the window
  opens without waiting for it.
- **Waveform queries' slowest answer.** m7_ingest's peaks: the slowest single query 1.4–2.3 ms
  against "under a millisecond" (the typical one under 1 ms): the named pipe's tail.
- **Marginal timings** that pass in some runs: inspector open (100–107 ms against 100, ~70 ms
  of widget building), help paint (65 against 60).
- **Intermittent on both systems** (pass alone): m7_timeline's plain click once on Windows;
  on Linux m7_bins, automask_shell, voice_engines and inspector now and then.
