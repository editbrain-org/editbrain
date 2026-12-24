# Running and writing the checks

editbrain is checked by about two hundred scripts (`python/*_check.py`) that drive a real engine and a real shell: they cut, play, open panels, click, read the screen and time what they do. This page is for anyone who changes the shell, adds a face or a panel, or writes a shell of their own on the API: how to set a machine up, run one check, a group or all of them, read what failed, and write a check for something new.

## Two suites

| | What it runs | Needs | Takes |
| --- | --- | --- | --- |
| `scripts/quick_checks.sh` | The tests of the crates that are logic alone, and the checks that only read the source (the style check among them) | A machine that builds editbrain | A few minutes |
| `scripts/all_checks.sh <folder>` | Everything: the crates' tests, then every check against an engine and shell of the run's own | The test media, a screen, a graphics card the engine runs on | About an hour |

The whole suite is one list of checks on every system, the `run` lines of `scripts/all_checks.sh`, started by one of two runners:

| System | The whole suite | Some checks |
| --- | --- | --- |
| Linux | `DISPLAY=:0 bash scripts/all_checks.sh <folder>` | `ONLY="<names>"` before it |
| Windows | `.venv\Scripts\python.exe scripts\windows_checks.py <folder>` | `--only <names>` after it |
| macOS | `.venv/bin/python scripts/windows_checks.py <folder>` | `--only <names>` after it |

`windows_checks.py` reads the checks and their arguments from `all_checks.sh`, so a check added there runs on all three, and both runners take what every run sets up (the stand-ins and the engine's preferences, below) from `scripts/checks_setup.py`: something every check run needs is added there, never in one runner. Linux runs the checks that can share the machine side by side in lanes; Windows and macOS run them one at a time, and take longer. The checks that can't run on a system yet are named in `windows_checks.py` with the reason for each (`SKIP` for Windows, `SKIP_MAC` for macOS), and its summary lists them as skipped, not failed. macOS has checks of its own, run after the rest (`MAC_ONLY`): `mac_viewers` (the monitors shown through viewers) and `mac_nap` (the engine never napped by the system). A check is written to pass on all three: where the systems differ (a path's separators, a font's widths, how a process's open files are read), the check asks the system and never assumes Linux's answer.

`windows_checks.py` refuses to start on an engine older than its code: one built from another worktree, or with a file cargo built it from (the `.d` list beside it), a `.proto` file or `Cargo.lock` newer than it. `cargo test` builds the tests, not the engine, so build it first: `cargo build --release --workspace --exclude gpu-share --exclude display-share`. It also refuses a folder that isn't empty: a run is given a folder of its own, so no check finds another run's work (one killed halfway) as its own. A check that leaves an engine of its own serving the checks' socket (m7_shell starts the engine again) has it stopped and the run's own started after it, so the checks after it find the engine the runner started, its pid beside the socket. One that leaves the engine's speech worker running (`python/speech.py`, about 10 GB with its models loaded, kept until it has been idle 12 minutes) has the engine started again after it, which lets the worker go: the engine has no command that does, and a worker held over the checks after it took the machine near its commit limit in renders.

A run of the whole suite never touches your own editbrain: it starts an engine on a socket of its own (`$EDITBRAIN_SOCKET`) with settings, preferences and a library list of its own (`$EDITBRAIN_CONFIG`, by default `~/.local/share/editbrain-checks`) and a cache of its own (`$EDITBRAIN_CACHE`, by default `~/.cache/editbrain-checks`: the word index, read copies of shared files, long files' sound indexes; on Windows both are under `%LOCALAPPDATA%\editbrain-checks`, on macOS under `~/Library/Application Support/editbrain-checks`), and on Linux plays its sound into a sink that goes nowhere; on Windows and macOS a run is heard, so turn the machine's sound down. The cache is kept from run to run, so a timing check finds what an earlier run made, as a person's editbrain would; the first run on a machine makes it. A check started any other way refuses to run, so none can close the project you have open.

A run leaves nothing of its own in the Trash, on each system: the checks' engine lists everything it puts there, and the runner takes exactly those out again after each check (and once the lanes are done, and at the run's end), removing only what lies inside a Trash (`python/checks_trash.py`); anything else listed is refused and fails the run.

## Setting a machine up

From a fresh clone:

```
scripts/recover.sh            # system packages, Rust, the Python environments, the build, and a check that the engine starts
scripts/recover.sh --check    # only says what is there and what is missing
scripts/test_media.sh ~/editbrain-test m5 m7     # the test media the shell's checks cut from
```

`recover.sh` installs system packages with `sudo` (pacman or apt), so run it in a terminal; on another system install by hand what [dependencies.md](dependencies.md) lists. It says what is still missing when it ends.

The test media is synthetic (FFmpeg's test sources), made once into the folder the checks' engine knows as its `test-media` location: `$EDITBRAIN_TEST_MEDIA`, else `~/editbrain-test`. Its parts:

| Part | Holds | Used by |
| --- | --- | --- |
| `m5` | The library every shell check cuts from: five-minute clips, the multicam angles, the sync clip | The shell's and the faces' checks, and most of the engine's |
| `m7` | Sources for ingest, sound-only and channel-role clips | The shell's main checks, ingest, the media tool |
| `m3` | An hour of 24 sound tracks (12.5 GB) | The engine's playback checks |
| `proxies` | Seven more UHD layers, a 48-track sound file and the proxies (hours to make, at low priority) | The largest-timeline check |
| `speech` | A spoken clip and its transcript (needs the tools environment: piper and whisper) | Cutting by text, the script and Pages |
| `greenscreen` | A disc of known alpha over green; a shaking camera of known path | Masks, keying, stabilization |

`scripts/test_media.sh <folder>` with no parts makes them all; what is there already is kept, so it can be stopped and run again. For work on the shell, `m5` and `m7` are enough to start.

Optional tools (the face worker, the trackers, automatic masking, transcription, speech, the Avid converter) each have a `scripts/*_setup.sh`. A check whose tool is not set up says so in its log and passes what it can without it.

Two things are stood in for by the suite, through the engine's environment (`scripts/checks_setup.py`, read by both runners): the face worker (`EDITBRAIN_FACES_WORKER`: the checks' camera files have no faces) and the voice services (`EDITBRAIN_VOICE_SERVICES_AT` and `EDITBRAIN_VOICE_SERVICES_KEY`: the engine's calls to ElevenLabs and fal.ai go to the address `voice_engines_check` answers at, and no key is read). Generation's services and ComfyUI are stood in for the same way (`EDITBRAIN_GEN_SERVICES_AT` with `EDITBRAIN_GEN_SERVICES_KEY`, and `EDITBRAIN_GEN_COMFY_AT`): the engine's worker asks the addresses the stand-ins of `python/gen_stand_ins.py` answer at, which the checks that make shots start; each lane has addresses of its own.

## The screen

The checks put windows where they ask and read them back, so:

- The screen is on and unlocked: a run refuses to start otherwise, and holds the screensaver off while it goes. The desktop is at 100% scale (the checks measure in pixels).
- editbrain itself is not running: the checks share the one screen and graphics card. A run refuses to start beside your engine.
- On a Wayland desktop the checks' windows go on XWayland, as the shell's do; `DISPLAY` must be set.
- On a tiling window manager, run them from a workspace whose windows all float. Every window the checks open is named `editbrain-checks` (the X11 instance name, and the shell windows' class), for a rule to match. For Hyprland: `o.window({ workspace = "9" }, { float = true })`, and go to workspace 9 first.

Leave the mouse and keyboard alone while checks that need the screen run: they take the focus and send real keys.

## Running

```
DISPLAY=:0 setsid --wait bash scripts/all_checks.sh /tmp/checks > /tmp/checks.log 2>&1
```

The folder holds the run's logs and work. Narrower runs:

| To run | Say |
| --- | --- |
| One check, or a few | `ONLY="modern flow_face"` |
| A group | `GROUP=faces` |
| Several groups, or names by pattern | `GROUP="paper bin*"` |
| Every check one after another | `LANES=0` |

`scripts/check_groups.py --list` names the groups and how many checks each has:

| Group | Its checks |
| --- | --- |
| `shell` | Drive the shell: open its window, or read its source |
| `engine` | Drive the engine alone, through the API |
| `faces` | The faces beside Classic, and switching between them |
| `modern`, `paper`, `flow` | One face's |
| `lanes` | Run beside others, their windows off screen |
| `screen` | Need the screen and the machine to themselves |

A check is in its groups by what its file drives, so a new check needs no listing. A narrowed run (`ONLY` or `GROUP`) skips the crates' tests.

A run refuses to start while a source file is unknown to git (`git add` it first), so what passes is what a commit holds. One run goes at a time on a machine, whichever clone it is started from: a second waits for the first.

### Lanes

The checks that measure timing, or need a window truly on the screen, run one after another with the machine to themselves. The rest, named in `scripts/parallel_checks.txt`, then run side by side in six lanes, each on an engine and settings of its own with its windows off screen. A check joins that list only after passing in lanes at a heavier load than the suite uses, and never if it measures playback pacing. One that fails in a lane on any machine comes off it: flow and tracking each load a model onto the GPU, and two at once do not fit an 11 GB card; ingest_again's worker, at the lowest priority, is too slow to stop on an 8-thread machine with the other lanes running. voice_engines loads a model onto the GPU too, and failed for want of its memory beside transcribe's; settings, context_menus and m7_locations each time an opening, a menu or a listing, and missed their limits on an 8-thread machine with the other lanes running; help times F1's page, and missed its limit the same way. `LANES_ALL=1` tries every check in a lane, to find which can go there. `scripts/check_times.txt` holds each check's last time, to share the lanes out evenly.

## Reading a run

The last line is the one to go by: `== every check passed`, or `== FAILED (2): name name` with a failing exit status. A check that stopped on an error prints no FAIL line of its own.

For each check the folder has `reg_<name>.log`: its sections (`== heading`), a line for each thing it expected (`ok:` or `FAIL:`, with the numbers it saw), and any error it stopped on. A failed check also has `reg_<name>.engine.log`, the engine's own log for the time the check ran. `STAMP=1` puts the seconds since the check began on every line, to see where a slow one spends its time.

If the engine dies during a check, the run says so with its core dump, fails that check and starts the engine again for the next.

Many checks time what they do against a limit (a panel opened in under 30 ms, playback with no late frame). The limits are set on the development machines; on a slower machine or another graphics driver a timing line can fail where nothing is wrong. Run the check again alone (`ONLY=`) before reading a timing miss as a bug, and say which machine it was when reporting one.

## Writing a check

A check is a script that sets a state up through the API, does what a person would, and says what it expected:

```python
"""The Notes panel: a note typed is kept with the clip.

    ONLY=notes bash scripts/all_checks.sh /tmp/notes
"""
import argparse, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)   # the check's own work folder
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c, e = Check(), Engine()
    seq, clip = cut(e, a.dir)                 # a project with the test clip cut in
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = Shell(e)
    try:
        print("== a note typed")
        ...
        c.expect(kept == "hello", f"the note is kept with the clip ({kept!r})")
    finally:
        sh.close()
    print(f"Notes check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
```

Any existing check near what you are changing is the best model; `python/undo_history_check.py` is a short one for a panel, `python/modern_check.py` for a face.

What holds for every check:

- **It is named `<what>_check.py` and added to `scripts/all_checks.sh`** with a `run <name> python/<what>_check.py --dir $S/<name>` line. Checks never run by hand: `ONLY=<name>` runs one.
- **It says what it expects in words a reader can check**, with the numbers it saw in the line. `ok:` and `FAIL:` lines are the record; the last line is `<Name> check: PASS` or `FAIL`.
- **It fails on the code before the change and passes after.** A check that passes either way checks nothing.
- **It waits for a state, never for a time.** A loop that turns the event queue until the state is so (each check's `until`), with a limit; a fixed sleep is either too short on a slow machine or wasted on a fast one.
- **There is no event loop running.** The check turns Qt's queue itself (`app.processEvents()`), so nothing queued (a signal from a thread, a timer, `deleteLater`) happens until it does.
- **A dialog nobody answers is canceled.** The harness cancels any modal dialog left open, so a check cannot hang on one. A dialog under test is answered through the shell's `answers` list, or built and driven without `exec()`.
- **It drives the shell as a person does** where the path matters: real key events for keys, the action a button runs for a button. Calling a panel's method directly checks the method, not the way to it.
- **It leaves nothing behind.** Its project and files go in its `--dir`; preferences it changes are put back in a `finally`. The libraries its projects make in the test media's folder are cleared when the run ends.
- **It assumes no machine.** No paths outside its work folder and the test media, no screen size, no second screen (a check that needs one makes do or says it was skipped), no private project.
- **A timing limit has a reason beside it** and says where the time went when it is missed (the engine's part, the drawing), so a miss explains itself.

### For a new panel

Besides its own check, a new panel kind is held to the checks every panel passes: it opens and closes cleanly (`panel_lifecycle`), has a header and a ⋯ menu built the standard way (`panel_header`, `context_menus`), follows the style rules (`style`, in `quick_checks.sh`), has a help page (`help`), every action it adds is in a menu and has an icon or a reason not to (`buttons`), and every action it adds is in the engine line's table (`engine_line`, in `quick_checks.sh`: below). Run `GROUP=shell` before proposing it.

### The engine line

What a person does is done by an engine command, so a script with the engine alone can do it too; the shell shows, asks and sends. `engine_line` holds that line from the source alone (no engine runs, no window opens):

- Every action the shell registers is in the table `python/engine_line.py` as the engine's (with the commands and queries it asks, each one in the protos) or the interface's own (layout, selection, view, theme, keymap, a dialog, installation, help). A new action with no entry fails, as does an entry whose action is gone.
- An action said to be the interface's own that sends a command which changes something fails; so does an engine action that sends one its entry does not name.
- A function of the shell or of the client package that sends more than one changing command in one run fails, unless the table lists it with why. Two commands in one undo step, or one command for each thing chosen, is a procedure: it belongs in the engine as one command.
- The client package's modules are listed with what each is, and a client method sends one changing command.
- Nothing is still to move. The table can mark an action, a function or a module of the client package as still to move, to say what a failure is while it is put right: the check prints each and fails until none is left.

So a new action gets its line in the table when it is written, and what it does is one command. `.venv/bin/python python/engine_line_check.py --explain <action>` says what an action's code sends.

What it cannot see: a value worked out in Python and then sent as one command, and what a widget sends later from a callback it was given. Those are read for when an action is added.

`text` and `help_pages` (both in `quick_checks.sh`) read the source too: text a person reads goes through the catalog, and every help page has its title and working links ([text.md](text.md)).

### For a new face

A face is checked by a check of its own (as `modern_check.py`, `paper_face_check.py` and `flow_face_check.py` are; the runners load a face not shown yet with `EDITBRAIN_SHOW_FACES`, and `hidden_faces_check.py` looks at the shell without it) and by `shells_check.py`, which checks switching itself with a face of its own: the monitors kept, each face's layout kept as left, the open bins and what is chosen carried across, a switch while playing held until play stops. Run `GROUP=faces`, then `GROUP=shell`: a face rearranges the same panels, and the panels' own checks must still pass in Classic after a switch away and back.

### For a recipe

`docs/api-start.md` shows each common job as a few lines with the engine alone, and each is a script in `python/recipes/`. `recipes` holds the page to the scripts (the lines between `# recipe` and `# end` of each; `python/recipes_check.py --write` puts them into the page again) and runs them in order on the checks' engine, each as a process of its own, with a stand-in transcriber of its own and the suite's stand-in for the face worker. It fails if one imports anything of the shell.

### For a shell of your own

A shell written on the API alone (not from `python/editbrain_shell/`) is checked by the `engine` group for everything it relies on: those checks drive the engine with no shell at all, and are the record of what the API promises. The shell's own checks are yours to write, on the same pattern: the check runner gives a check an engine of its own (`EDITBRAIN_SOCKET`), and `editbrain.client.Engine()` connects to it.
