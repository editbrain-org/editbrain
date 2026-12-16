# Releases

A release is editbrain ready to run on a machine that has never had it: nothing to build, and no FFmpeg, Python or Qt to install first. There are four packages, all made from one folder by one script:

- **Linux: an AppImage.** One file that runs where it is put, on any distribution.
- **Linux: a Debian package.** For Debian, Ubuntu, Mint and their kin: `sudo apt install ./<file>.deb` installs editbrain for the whole machine, with its entry in the desktop's menu and the `editbrain` command.
- **Windows: an installer.** It installs for the one user, asks for no administrator, and adds editbrain to the Start menu.
- **macOS: an application in a disk image.** For Apple silicon: `editbrain.app`, dragged to Applications.

Building from source stays as it is ([CONTRIBUTING.md](../CONTRIBUTING.md), [windows.md](windows.md)), and a checkout and a release run from the same code: nothing in a release is a different program.

## What a release is

A folder laid out as a checkout is, with what a checkout builds or installs already in it:

| | |
|---|---|
| `bin/` | The engine and its helpers (`editbrain-engine`, `editbrain-ingest`, `editbrain-ofxhost`, `editbrain-plughost`, `editbrain-lghelper`), the viewer library, `ffmpeg` and `ffprobe`, and `uv`. On Windows, FFmpeg's libraries too. |
| `lib/` | Linux: FFmpeg's libraries, and LV2's for the plugin host. macOS: FFmpeg's libraries and the codec libraries they were built with. |
| `runtime/` | A Python of the release's own, with the shell's packages (PySide6 and the rest of `scripts/requirements-shell.txt`). |
| `python/`, `docs/`, `scripts/` | As in the source: the shell and the workers, the documents the help reads, the launchers and the tools' setup scripts. The Python API is already made from the protos, and the checks are left out. |
| `crates/` | Only what the code reads from there: the titles' fonts. |
| `LICENSE`, `ADDITIONAL-TERMS`, `licenses/` | editbrain's license and its additional terms, and the licenses of what the release carries: FFmpeg's, Qt's (the LGPL, `Qt.txt` says where its source is), uv's, the AppImage runtime's (Linux), each carried library's (by its package's name on Linux, by its Homebrew name on macOS). The Python packages' are in their own folders in `runtime/`. The texts not taken from a download are kept in `packaging/licenses/`. |
| `README.md`, `AGENTS.md` | What editbrain is, and where a script or an agent starts: the engine alone ([api-start.md](api-start.md)). |

The code finds its own files by where it is, so the same layout serves both. Where the two differ, one place says so: `editbrain.runtime.programs()` in Python and `scripts/where.sh` for the launchers give `bin/` in a release and `target/release` in a checkout, and the release's Python in place of `.venv`. The engine finds its workers' scripts by walking up from its own program to a `python/` folder, which is there in both, and runs those that need only the shell's packages (the PDF reader, the services' and the title scripts' workers) with this copy's own Python: `.venv` in a checkout, `runtime/` in a release (`platform::paths::own_python`). The recipes of [api-start.md](api-start.md) are in `python/recipes/` in both.

**The carried FFmpeg.** The programs are built against the FFmpeg the release carries and look for its libraries in `lib/` beside `bin/` (on Windows, beside the programs), so the system's FFmpeg, whatever its version, is never used. The engine runs `ffmpeg` and `ffprobe` by name: the launchers put `bin/` first on the `PATH`. The build is one with every codec library inside FFmpeg's own, so it needs nothing of the system but the C library.

**The carried Python.** A whole Python, not an environment made from the system's, so it runs wherever the folder is. Qt's modules the shell never loads (the web engine, QML, 3D and the like) are taken out, which is most of PySide6's size. Everything is compiled when the release is made, checked against its source by hash, so a start writes nothing into the release.

**The tools' environments** (transcription, faces, masks and the rest) are not in a release: each is several gigabytes and is set up from inside editbrain when first wanted, into the user's data folder, as from a checkout. `uv` is carried for that, so a machine needs no Python of its own for them either.

**What a release needs of the machine.** A graphics card with Vulkan and its driver (on macOS: Apple silicon, whose Metal the engine uses, and the build machine's version of macOS or newer). On Linux also a C library as new as the build container's (Ubuntu 22.04's, glibc 2.35), and what a desktop already has: X11 (or XWayland) with OpenGL's and fontconfig's libraries, GLib, ALSA's and PulseAudio's client libraries (a PipeWire desktop has both), D-Bus and Kerberos' library. X11's keyboard libraries are among those (libxkbcommon and libxkbcommon-x11: the two have to be the machine's own pair, so neither is carried). The small X11 libraries Qt needs that a desktop without Qt programs lacks (xcb-util's) are carried. Tried in bare Ubuntu 22.04 and Debian 12 containers with only those added: the programs find every library, the shell's code loads, and the engine gets as far as asking for a graphics card.

## The four packages

**The AppImage** is the folder with `AppRun`, a desktop entry and an icon, packed by appimagetool. `AppRun` starts editbrain; a first word of `media-tool`, `library-worker` or `ai` starts that program instead (`editbrain.AppImage ai --debug` is the AI connector's command for an MCP client).

**The Debian package** is the folder at `/opt/editbrain`, with the `editbrain` command (`packaging/linux/editbrain`, which takes the AppImage's first words: `editbrain ai`), a desktop entry and an icon, built by `dpkg-deb`. It depends on the machine's libraries listed above (`packaging/linux/control`) and on nothing of FFmpeg, Python or Qt. ALSA's library is asked for by its newer name first: on Ubuntu 24.04 the older name is also offered by an OSS stand-in that lacks what the engine calls. It runs as a checkout does: the engine carries on after the shell closes, and the next start finds it. When the package is upgraded while an engine runs, that engine is the old one until it stops: the launcher stops an engine whose program has been replaced, when no shell is on it, and starts the new one. Settings, projects and libraries are in the user's folders, and removing the package leaves them.

**In the AppImage, the engine stops when the shell does.** From a checkout the engine carries on after the shell closes, and the next start finds it. An AppImage is mounted somewhere new each time it runs, so an engine left running could not be reached by the next start and would keep its project open: the launcher stops the engine it started once the shell has gone, however it went. File ▸ Restart the shell still keeps the engine.

**The Windows installer** is made by Inno Setup from the folder (`packaging/windows/editbrain.iss`). It installs per user (`%LOCALAPPDATA%\Programs\editbrain`), and its shortcut runs the launcher with the release's Python and no console window; what the launcher would print is shown in a box, and the shell's output goes to `%LOCALAPPDATA%\editbrain\shell.out`. Windows will not replace or remove a running program's file, so before a newer release is installed over an older one, and before an uninstall, the installed launcher stops editbrain (`launch.py --stop`): the shell quits as File ▸ Quit does (its main window is closed, which saves it and stops the engine), and the installer goes on only once nothing in `bin` or `runtime` is running. While the shell asks before it quits (a render or an ingest still going), it is waited for a minute; unanswered, the installer stops and says to quit editbrain first, having changed nothing. The programs carry C's runtime inside them, so there is no Visual C++ package to install. Settings, projects and libraries are not in the installed folder, and an uninstall leaves them.

**The macOS application** is `editbrain.app` with the folder in `Contents/Resources/editbrain`, in a disk image beside a link to Applications. Its own program (`packaging/macos/launcher.c`) runs the release's Python inside itself on `scripts/launch.py --app`, which starts the engine and then is the shell, in that one process: the shell is the application macOS started, so the Dock and the menu bar show editbrain and its icon, and what macOS asks the person to allow is asked for editbrain. Started as a plain `python` it is shown as Python. File ▸ Restart the shell starts that same program again. The shell's helpers (the busy notice, the workers) are started with the release's plain Python. The engine, a program inside the application's folder that draws with the graphics card, tells macOS it is no application of its own (`platform::process::not_an_application`); without that macOS lists it as editbrain a second time, with a second icon in the Dock. It also holds an activity for its life (`platform::process::never_napped`), so macOS never puts it in App Nap while the window is hidden or minimized: napped, its threads ran in the background band and its disk was throttled (docs/engine.md, Threads).

**The FFmpeg a macOS release carries** is the one built on the machine by `packaging/macos/ffmpeg.sh` (FFmpeg's own source, the releases' options that macOS has), not a download: nobody publishes a build like the one Linux and Windows carry. Its codec libraries are Homebrew's, so the script follows what each program and library asks for (`otool -L`) until only the system's are left, copies every one into `lib/`, tells each to look for the others beside itself (`@loader_path`, and `@executable_path/../lib` for the programs), and signs each again, as a changed program must be to run on Apple silicon. Nothing in a release then names Homebrew's folder or the build's. Each library's license is in `licenses/`, by its Homebrew name. Homebrew builds its libraries for the macOS it runs on, so a release needs that version of macOS or newer (`LSMinimumSystemVersion` is the build machine's).

**Signing a macOS release.** Every program and library in the application is signed, from the inside out, then Qt's frameworks, then the application, all with the hardened runtime (`sign_macos` in the script). What a program may do under it is in `packaging/macos`: `editbrain.entitlements` for the application's own program and the Python it starts its helpers with (the microphone, for sound recorded when asked), and `hosts.entitlements` for the two plugin hosts (they load other makers' plugins, signed by those makers, so they are let off library validation). Nothing else is asked for: no JIT, no unsigned memory.

- **With a Developer ID** (`--sign "Developer ID Application: Example Name (TEAMID1234)"`, or that name in `EDITBRAIN_SIGN_IDENTITY`): signed with it and a timestamp, the disk image too. The certificate is in the keychain of the person making the release; the script is given only its name.
- **Notarized** when asked (`--notarize example-profile`, only with `--sign`): the application is sent to Apple first (zipped: `xcrun notarytool submit --keychain-profile example-profile --wait`) and its ticket stapled to it, then the disk image is made from it and sent too, and stapled; what macOS says of each is printed. Two tickets, so an application dragged to Applications opens the first time on a Mac that is not online, not only the disk image. The profile is made once, by hand: `xcrun notarytool store-credentials example-profile --apple-id <the Apple ID> --team-id <the team> ` and an app-specific password typed when asked. What signs in to Apple stays in the keychain: no password, team or name is in the script, the repository or what it prints.
- **With neither** it is signed with no identity (ad hoc). Nothing then has a team, and a program under the hardened runtime may load only libraries of its own team or Apple's, so each program is also let off library validation; a Developer ID's are not. Built and run on the same Mac it starts as any application does. macOS asks once whether editbrain may read removable and network volumes; it asks again after each new build, since a build signed with no identity is a different application to it. Downloaded to another Mac, macOS refuses it the first time ("Apple could not verify…"): the person allows it in System Settings ▸ Privacy & Security ▸ Open Anyway.

**Signing a Windows release.** With `--sign <file>` (or that file's path in `EDITBRAIN_SIGN_METADATA`), the programs editbrain builds (`bin/editbrain-*.exe` and `editbrain_viewer.dll`) are signed before the folder is tried, and the installer and its uninstaller as Inno Setup makes them, each with a timestamp (RFC 3161), then checked as Windows checks them (`signtool verify /pa`). What editbrain carries of others' (FFmpeg's libraries, uv, Python) stays as its makers publish it. The signing is Microsoft's Artifact Signing: `signtool` and Artifact Signing's client library are pinned downloads, and the client runs on the .NET 10 runtime (`winget install Microsoft.DotNet.Runtime.10`).

- **Set up once, by the person making the release:** an Artifact Signing account in their Azure subscription, its identity validated and a Public Trust certificate profile made, with the Certificate Profile Signer role for themselves. The file `--sign` is given is theirs, outside the repository: `{"Endpoint": "https://<region>.codesigning.azure.net", "CodeSigningAccountName": "<account>", "CertificateProfileName": "<profile>"}`. Who signs is whoever is signed in to Azure on the machine (the Azure CLI's `az login`). No account, profile or name is in the script, the repository or what it prints.
- **The publisher** Windows shows is the profile's validated name. Its certificates last a few days and are renewed by the service; a signature's timestamp keeps it good after. Windows' SmartScreen warns of a newly signed file until downloads of that publisher's files have built a reputation.
- **Without `--sign`** nothing is signed, and Windows shows its warning for an unknown publisher (More info, then Run anyway).

The download page gives each file's SHA-256 to check it by.

## Making a release

```
scripts/make_release.py                 # everything this system makes
scripts/make_release.py appimage        # or only what is named: folder, appimage, deb; folder, installer on Windows; folder, app, dmg on macOS
scripts/make_release.py --sign "Developer ID Application: Example Name (TEAMID1234)" --notarize example-profile   # macOS, signed and notarized
scripts\make_release.py --sign C:\path\to\signing.json   # Windows, signed
```

From a commit tagged `v<version>` (the workspace's version, which the About window's must match) the files are named for the version; from any other they are named a development build, with the number of commits and then the commit (`0.1.0-dev.4123.79a6093d`), so builds sort in the order they were made, Debian's package versions too. They go to `dist/`, with each file's SHA-256 (`SHA256SUMS-<system>.txt`) and `latest.json` (Check for updates, below).

On Linux the programs are built in a container (`packaging/linux`: Ubuntu 22.04, with Rust at the version of the machine's), so they run on distributions older than the one they were built on; the machine needs Docker, and `dpkg-deb` for the Debian package. On Windows they are built on the machine itself, which needs what [windows.md](windows.md) lists and Inno Setup (`winget install JRSoftware.InnoSetup`).

On macOS they are built on the machine itself, against the FFmpeg `packaging/macos/ffmpeg.sh` installed (`FFMPEG_DIR`, else the one the checkout's own build used); it needs Xcode's command line tools (`clang`, `codesign`, `install_name_tool`, `iconutil`, `hdiutil`) and the Homebrew libraries that script lists.

What is downloaded to make a release (FFmpeg's build, Python, uv, appimagetool and its runtime, and on Windows signtool and Artifact Signing's client) is pinned in the script by SHA-256 and kept in a cache between runs, with cargo's build folder. FFmpeg's builds are kept by their maker only for some days: the script says where to take a newer one of the same branch when the pinned one is gone.

**Checking a release's engine.** The check suite runs on a release's own engine and FFmpeg in place of the checkout's build: `PATH=<the folder>/bin:$PATH EDITBRAIN_ENGINE_WRAP=<a script that runs the folder's bin/editbrain-engine> scripts/all_checks.sh <a scratch folder>`. The carried FFmpeg is a newer version than a distribution's may be, and what the engine asks of it is checked there on both: where the two behave differently the engine asks the FFmpeg it has (a shot's alpha read from frames, `alpha_packed` in `crates/engine/src/shots_glue.rs`).

The script tries the folder before it packs it, touching nothing of the user's: the carried FFmpeg runs, the carried Python loads Qt, the shell's code and the viewer library, and the engine starts on a configuration and a socket of its own and answers the release's own client.

## What's changed

Help ▸ What's changed… lists what each release brought, from `python/editbrain_shell/whats_new.py` (`CHANGES`, newest first: a name and a sentence for each change a person using editbrain would notice). It is in the program, so it shows with no network. A release's entry is written before its tag; the release script refuses a tagged release that has none. The first time a newer editbrain is started on a machine that ran an older one, the window shows by itself with the releases since (the preference `shell.version_seen` keeps the version last started); a machine new to editbrain is shown nothing.

## Check for updates

Help ▸ Check for updates… asks `https://editbrain.org/latest.json` for the newest release and says either that this is the newest or which version is out, with its release page to open. The same is asked once as editbrain starts, unless Settings ▸ General ▸ Check for updates at start is off (the preference `shell.update_check`): then nothing is said unless a newer release is out, a release is asked about at one start only (`shell.update_told` keeps which) and said in the status bar at later ones, and a website that cannot be reached says nothing. The request carries no version and nothing of the machine, and nothing is downloaded or installed: a newer release is taken from its page. A link in the file is opened only when it points at the project's repository or website.

`latest.json` is the release script's (`{"version", "date", "notes"}`), written only for a release, not a development build: publishing a release puts it on the website.

## Publishing one

1. The version set in the crates and the About window, its entry written in What's changed, the commit tagged `v<version>`.
2. `scripts/make_release.py` on Linux, on Windows and on macOS.
3. Each package tried on a machine that has never had editbrain.
4. The files and the `SHA256SUMS` attached to the release on the public repository; `latest.json` put on the website.
5. The version moved on to the next (0.1.1 after 0.1.0) in the crates and the About window, in the commit after the tag. A development build is named for the version it leads to, and Debian sorts `0.1.1~dev…` before 0.1.1 and after 0.1.0: left at the released version, every build made after the release would sort before it, and installing one over the release would be taken for a downgrade.

## Not built

- A package repository (`apt install editbrain` with updates through the system's): the Debian package is a file to download. It needs a signing key and somewhere to serve it from.
- An .rpm.
- A Flatpak. Its sandbox has a `/usr` of its own and can't start the machine's programs, so audio and OpenFX plugins installed in the system's folders are not seen, shots can't be sent to another program, and the tools that need `git` can't be set up; the AppImage has none of those limits.
- Windows' Start menu has only editbrain itself: the media tool and the library worker have no shortcut there.
- A macOS application for Intel Macs.
- On macOS the media tool, the library worker and the AI connector have no application of their own: they are run from the folder inside the application (`editbrain.app/Contents/Resources/editbrain/scripts/`).
