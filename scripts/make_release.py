#!/usr/bin/env python3
"""Releases to install, made from this checkout (docs/releases.md).

    scripts/make_release.py                 everything this system makes
    scripts/make_release.py folder          only what is named: folder, appimage, deb (Linux),
                                            folder, installer (Windows), folder, app, dmg (macOS)
    --out DIR     where they go (dist/ here)
    --cache DIR   downloads, the build container's Rust and cargo's build folder, kept between
                  runs (editbrain-release in the cache folder)
    --no-build    the programs as last built in the cache, not built again
    --no-try      the folder's engine not started to try it (a machine with no graphics card)
    --sign NAME   macOS: the Developer ID Application certificate to sign with (docs/releases.md)
    --sign FILE   Windows: signed by Artifact Signing, its account and profile named in FILE
                  (docs/releases.md)
    --notarize P  macOS: the app and then the disk image notarized and stapled, by the
                  notarytool keychain profile P

On Linux the programs are built in a container (Docker; packaging/linux), so they run on
older distributions than this machine's. On Windows they are built here: docs/windows.md
says what the build needs, and the installer is made by Inno Setup (ISCC on the PATH, or
where winget puts it: winget install JRSoftware.InnoSetup). On macOS they are built here
against the FFmpeg that packaging/macos/ffmpeg.sh built (FFMPEG_DIR, else the one the
checkout's build used), and the release carries it with the libraries it needs.

What is downloaded is pinned below by its SHA-256. A release is made from a commit tagged
v<version>; from any other the files are named as a development build.
"""

import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
APP_ID = "org.editbrain.editbrain"
NOTES = "https://github.com/editbrain-org/editbrain/releases/tag/v{version}"

# FFmpeg's builds are BtbN's (GPL, shared, every codec library inside its own). It keeps
# a day's builds for about two weeks and each month's last for two years, so the pin is a
# month's last: a download that is still there when the next release is made. To move it,
# take a month's last build of the same branch from
# https://github.com/BtbN/FFmpeg-Builds/releases and put its name and SHA-256 here, and
# the commit in docs/dependencies.md.
FFMPEG = "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/ffmpeg-n9.0.2-39-g7adfbe40dc-"
PYTHON = "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16+20261110-"
UV = "https://github.com/astral-sh/uv/releases/download/0.13.7/uv-"
NUGET = "https://api.nuget.org/v3-flatcontainer/"
PINS = {
    "ffmpeg-linux": (FFMPEG + "linux64-gpl-shared-9.0.tar.xz", "90a42a7d9689c031beacc3d03b139fd8243351d616988e8a74188df949fe5d08"),
    "ffmpeg-windows": (FFMPEG + "win64-gpl-shared-9.0.zip", "1d9823c35c7a7e2f54d1438cf61030d6efabe3278de01c191309d1e828bb74df"),
    "python-linux": (PYTHON + "x86_64-unknown-linux-gnu-install_only_stripped.tar.gz", "6a9e62dad033790aef722dbd370e0ce76ce17b73627ba3ae679f537049350b39"),
    "python-windows": (PYTHON + "x86_64-pc-windows-msvc-install_only_stripped.tar.gz", "355ee61b8207b91574491b1c6dc9b0ebb4408fc56bfafe498f3ef439314b52dc"),
    "uv-linux": (UV + "x86_64-unknown-linux-gnu.tar.gz", "c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83"),
    "uv-windows": (UV + "x86_64-pc-windows-msvc.zip", "0cdc5b38fe5a8168ed6a25814f5ba43c21d313dd3187314fccb37b7cec46e021"),
    "python-macos": (PYTHON + "aarch64-apple-darwin-install_only_stripped.tar.gz", "2f11b8aa3726bdbd87dd9eb76568412faddf4f47e26913fa45d6a2e424972acd"),
    "uv-macos": (UV + "aarch64-apple-darwin.tar.gz", "81b811b57e4624df7ed3aac148e0359100d9962f3d9dce00aec533dc2e086731"),
    "appimagetool": ("https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage", "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"),
    "appimage-runtime": ("https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64", "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"),
    # Windows, signing (--sign): Microsoft's signtool, and the library through which it
    # asks Artifact Signing to sign (it runs on .NET 10).
    "signtool": (NUGET + "microsoft.windows.sdk.buildtools/10.0.28000.3231/microsoft.windows.sdk.buildtools.10.0.28000.3231.nupkg",
                 "8a4264ae5b6294fbe74718f954fe276a5ee88c0df2b2483a6e5f53ce2be963d0"),
    "artifact-signing": (NUGET + "microsoft.artifactsigning.client/1.0.151/microsoft.artifactsigning.client.1.0.151.nupkg",
                         "35375a4bc4e1102da729fc3d8d9925f774c3baae6b8b7ff6398d948ca9ab0d8a"),
}
# A signature's time, from Artifact Signing's timestamp service (RFC 3161): what keeps it
# good after the certificate's few days are out.
TIMESTAMP = "http://timestamp.acs.microsoft.com"
SYSTEM = "windows" if WINDOWS else "macos" if MAC else "linux"
ARCH = "arm64" if MAC else "x86_64"
PROGRAMS = ("editbrain-engine", "editbrain-ingest", "editbrain-ofxhost", "editbrain-plughost", "editbrain-lghelper")

# What of scripts/ a release runs: the launchers, and what sets up a tool's environment.
SCRIPTS = ("editbrain", "editbrain-ai", "editbrain-media-tool", "editbrain-library-worker", "where.sh", "folders.sh", "editbrain.cmd", "launch.py",
           "tool_setup.py", "*_setup.sh", "requirements-*.txt", "raw", "comfy")
# Qt's modules the shell never loads (most of PySide6's size), by a word in the file's name.
QT_DROP = re.compile(r"WebEngine|WebChannel|WebSockets|WebView|Quick|Qml|3D|Designer|Charts|DataVisualization|Graphs|Location|Positioning"
                     r"|Bluetooth|Nfc|Sensors|SerialPort|SerialBus|RemoteObjects|Scxml|StateMachine|TextToSpeech|HttpServer|Sql|Help|Test"
                     r"|SpatialAudio|ShaderTools|VirtualKeyboard|Labs|CanvasPainter|NetworkAuth|UiTools")
QT_DROP_NAMES = {"qml", "translations", "metatypes", "resources", "include", "doc", "glue", "typesystems", "scripts", "assistant", "designer",
                 "linguist", "lupdate", "lrelease", "qmlformat", "qmllint", "qmlls", "qsb", "balsam", "balsamui", "qmltooling", "sqldrivers",
                 "webview", "geoservices", "position", "sensors", "scxmldatamodel", "texttospeech", "assetimporters", "sceneparsers",
                 "renderers", "renderplugins", "geometryloaders", "canbus", "virtualkeyboard", "help", "qmlcachegen", "qmlimportscanner",
                 "qmltyperegistrar", "QtWebEngineProcess", "svgtoqml", "lconvert"}
PY_DROP = ("test", "idlelib", "turtledemo", "tkinter", "lib2to3", "ensurepip")


def say(text):
    print(f"release: {text}", flush=True)


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(cache, name):
    """A pinned download, kept in the cache and checked each time it is used."""
    url, want = PINS[name]
    path = os.path.join(cache, "downloads", url.rsplit("/", 1)[1])
    if not os.path.exists(path):
        say(f"getting {url}")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            urllib.request.urlretrieve(url, path + ".part")
        except OSError as e:
            sys.exit(f"release: {url} could not be fetched ({e}). If it is gone, see the note above PINS in this script.")
        os.replace(path + ".part", path)
    got = sha256(path)
    if got != want:
        sys.exit(f"release: {path} is not the file pinned: its SHA-256 is {got}, not {want}")
    return path


def unpacked(cache, name):
    """A pinned archive unpacked once in the cache: the folder inside it."""
    archive = fetch(cache, name)
    to = os.path.join(cache, "unpacked", PINS[name][1][:16])
    if not os.path.isdir(to):
        tmp = to + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        if archive.endswith((".zip", ".nupkg")):
            with zipfile.ZipFile(archive) as z:
                z.extractall(tmp)
        else:
            with tarfile.open(archive) as t:
                t.extractall(tmp, filter="tar")
        os.rename(tmp, to)
    inside = os.listdir(to)
    return os.path.join(to, inside[0]) if len(inside) == 1 and os.path.isdir(os.path.join(to, inside[0])) else to


def version():
    """(version, name): Cargo's version, and what the files are called: that at its tag, else
    a development build's, with the commit."""
    text = open(os.path.join(ROOT, "crates", "engine", "Cargo.toml"), encoding="utf-8").read()
    v = re.search(r'^version = "([^"]+)"', text, re.M).group(1)
    about = open(os.path.join(ROOT, "python", "editbrain_shell", "about.py"), encoding="utf-8").read()
    if f'VERSION = "{v}"' not in about:
        sys.exit(f"release: the About window's version (python/editbrain_shell/about.py) is not Cargo's {v}")
    changed = open(os.path.join(ROOT, "python", "editbrain_shell", "whats_new.py"), encoding="utf-8").read()
    tagged = subprocess.run(["git", "-C", ROOT, "describe", "--tags", "--exact-match"], capture_output=True, text=True).stdout.strip()
    if tagged == f"v{v}" and f'    ("{v}", [' not in changed:
        sys.exit(f"release: Help ▸ What's changed has no entry for {v} (python/editbrain_shell/whats_new.py)")
    git = lambda *a: subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    if git("status", "--porcelain"):
        say("this checkout has changes that are not committed: a development build")
    elif f"v{v}" in git("tag", "--points-at", "HEAD").split():
        return v, v
    # The number of commits first, so builds sort in the order they were made (Debian's
    # versions and the files' names); the commit after it says which.
    return v, f"{v}-dev.{git('rev-list', '--count', 'HEAD') or '0'}.{git('rev-parse', '--short', 'HEAD') or 'unknown'}"


def rust():
    return subprocess.run(["rustc", "--version"], capture_output=True, text=True, check=True).stdout.split()[1]


def build_linux(cache):
    """The programs built in the container against the FFmpeg the release carries: the
    folder they are in."""
    ffmpeg = unpacked(cache, "ffmpeg-linux")
    target, home = os.path.join(cache, "target-linux"), os.path.join(cache, "linux-build")
    os.makedirs(target, exist_ok=True)
    os.makedirs(home, exist_ok=True)
    say("the build container")
    run(["docker", "build", "-q", "-t", "editbrain-release-build", os.path.join(ROOT, "packaging", "linux")], stdout=subprocess.DEVNULL)
    say("building the programs (cargo, in the container)")
    run(["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", f"RUST={rust()}",
         "-v", f"{ROOT}:/src:ro", "-v", f"{target}:/target", "-v", f"{home}:/cache", "-v", f"{ffmpeg}:/ffmpeg:ro",
         "editbrain-release-build", "bash", "/src/packaging/linux/build.sh"])
    return os.path.join(target, "release")


def build_windows(cache):
    """The programs built here against the FFmpeg the release carries, with C's runtime
    inside them (no Visual C++ package to install): the folder they are in."""
    target = os.path.join(cache, "target-windows")
    env = dict(os.environ, FFMPEG_DIR=unpacked(cache, "ffmpeg-windows"), CARGO_TARGET_DIR=target, RUSTFLAGS="-C target-feature=+crt-static")
    say("building the programs (cargo)")
    run(["cargo", "build", "--release", "--locked", *[a for p in PROGRAMS for a in ("--bin", p)]], cwd=ROOT, env=env)
    run(["cargo", "build", "--release", "--locked", "-p", "viewer"], cwd=ROOT, env=env)
    return os.path.join(target, "release")


def ffmpeg_macos():
    """The FFmpeg a macOS release is built against and carries (packaging/macos/ffmpeg.sh
    made it): $FFMPEG_DIR, else the one the checkout's own build used."""
    at = os.environ.get("FFMPEG_DIR", "")
    try:
        at = at or open(os.path.join(ROOT, "target", "release", "ffmpeg-dir"), encoding="utf-8").read().strip()
    except OSError:
        pass
    if not at or not os.path.exists(os.path.join(at, "bin", "ffmpeg")):
        sys.exit("release: no FFmpeg to build against: set FFMPEG_DIR to the folder packaging/macos/ffmpeg.sh installed into")
    return at


def build_macos(cache):
    """The programs built here against the FFmpeg the release carries: the folder they are
    in. They name its libraries by where they were built; `carry_macos` makes that the
    release's own lib/."""
    target = os.path.join(cache, "target-macos")
    ffmpeg = ffmpeg_macos()
    env = dict(os.environ, FFMPEG_DIR=ffmpeg, CARGO_TARGET_DIR=target, PATH=os.pathsep.join([os.path.join(ffmpeg, "bin"), os.environ.get("PATH", "")]))
    say("building the programs (cargo)")
    run(["cargo", "build", "--release", "--locked", *[a for p in PROGRAMS for a in ("--bin", p)]], cwd=ROOT, env=env)
    run(["cargo", "build", "--release", "--locked", "-p", "viewer"], cwd=ROOT, env=env)
    return os.path.join(target, "release")


def needs_macos(path):
    """The libraries a macOS program or library names that are not the system's:
    [(as named, the file)]. A name relative to the one that asks (@loader_path, @rpath) is
    looked for beside it and in its own lib folders."""
    out = subprocess.run(["otool", "-L", path], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
    own = subprocess.run(["otool", "-D", path], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
    here = os.path.dirname(os.path.realpath(path))
    found = []
    for line in out:
        name = line.strip().split(" (")[0]
        if name.startswith(("/usr/lib/", "/System/")) or name in own:
            continue
        if name.startswith("@"):
            rest = name.split("/", 1)[1]
            at = next((c for c in (os.path.join(here, rest), os.path.join(here, os.path.basename(rest)), os.path.join(here, "..", "lib", os.path.basename(rest)))
                       if os.path.exists(c)), None)
            if at is None:
                sys.exit(f"release: {path} asks for {name}, which is not beside it")
        else:
            at = name
            if not os.path.exists(at):
                sys.exit(f"release: {path} asks for {name}, which is not there")
        found.append((name, os.path.realpath(at)))
    return found


def carry_macos(dest):
    """Every library the release's programs need that macOS doesn't have (FFmpeg's, and
    the codec libraries those were built with) copied into lib/, each program and library
    told to look there (beside itself, wherever the release is put), and signed again, as
    a changed program must be to run on Apple silicon. Each library's license goes to
    licenses/ beside FFmpeg's."""
    lib = os.path.join(dest, "lib")
    os.makedirs(lib, exist_ok=True)
    programs = [os.path.join(dest, "bin", f) for f in sorted(os.listdir(os.path.join(dest, "bin"))) if f != "uv"]
    source, by_file = {}, {}  # the name in lib/ -> the file it was copied from, and back
    todo, changes = list(programs), {}
    while todo:
        one = todo.pop()
        changes[one] = []
        for name, at in needs_macos(source.get(os.path.basename(one), one) if one.startswith(lib + os.sep) else one):
            # One file is carried once, under the first name it was asked for by.
            base = by_file.setdefault(at, os.path.basename(name))
            if base not in source:
                source[base] = at
                shutil.copy(at, os.path.join(lib, base))
                os.chmod(os.path.join(lib, base), 0o644)
                todo.append(os.path.join(lib, base))
            elif source[base] != at:
                sys.exit(f"release: two libraries are called {base}: {source[base]} and {at}")
            changes[one].append((name, base))
    for one, named in changes.items():
        inside = one.startswith(lib + os.sep)
        cmd = ["install_name_tool"]
        if inside or one.endswith(".dylib"):  # (the viewer library, in bin/, was named by where it was built)
            cmd += ["-id", f"@rpath/{os.path.basename(one)}"]
        for name, base in named:
            cmd += ["-change", name, f"@loader_path/{base}" if inside else f"@executable_path/../lib/{base}"]
        if len(cmd) > 1:
            run([*cmd, one], stderr=subprocess.DEVNULL)
            run(["codesign", "--force", "--sign", "-", one], stderr=subprocess.DEVNULL)
    # Homebrew keeps each formula's license in its own folder.
    kept = set()
    for base, at in sorted(source.items()):
        m = re.match(r"(.*/Cellar/([^/]+)/[^/]+)/", at)
        if not m or m.group(2) in kept:
            continue
        kept.add(m.group(2))
        for f in sorted(os.listdir(m.group(1))):
            if re.match(r"(LICEN[CS]E|COPYING|COPYRIGHT|NOTICE)", f, re.I) and os.path.isfile(os.path.join(m.group(1), f)):
                copy(os.path.join(m.group(1), f), os.path.join(dest, "licenses", m.group(2), f))
    say(f"carried: {len(source)} libraries ({size(lib) // 2**20} MB), the licenses of {len(kept)}")


def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def tree(src, dst, skip=(), top=()):
    """`skip`: names left out wherever they are; `top`: only in `src` itself."""
    everywhere, at_top = shutil.ignore_patterns("__pycache__", *skip), shutil.ignore_patterns(*top)

    def ignore(folder, names):
        return everywhere(folder, names) | (at_top(folder, names) if os.path.samefile(folder, src) else set())

    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def folder(cache, built, dest):
    """The release as a folder (docs/releases.md, What a release is): what every package is
    made from."""
    shutil.rmtree(dest, ignore_errors=True)
    exe = ".exe" if WINDOWS else ""
    ffmpeg, uv = ffmpeg_macos() if MAC else unpacked(cache, f"ffmpeg-{SYSTEM}"), unpacked(cache, f"uv-{SYSTEM}")
    say(f"the folder: {dest}")
    for p in PROGRAMS:
        copy(os.path.join(built, p + exe), os.path.join(dest, "bin", p + exe))
    copy(os.path.join(uv, "uv" + exe), os.path.join(dest, "bin", "uv" + exe))
    for p in ("ffmpeg", "ffprobe"):
        copy(os.path.join(ffmpeg, "bin", p + exe), os.path.join(dest, "bin", p + exe))
    if WINDOWS:
        # Windows looks for a program's libraries beside it.
        copy(os.path.join(built, "editbrain_viewer.dll"), os.path.join(dest, "bin", "editbrain_viewer.dll"))
        for dll in glob.glob(os.path.join(ffmpeg, "bin", "*.dll")):
            copy(dll, os.path.join(dest, "bin", os.path.basename(dll)))
    elif MAC:
        copy(os.path.join(built, "libeditbrain_viewer.dylib"), os.path.join(dest, "bin", "libeditbrain_viewer.dylib"))
        carry_macos(dest)
    else:
        copy(os.path.join(built, "libeditbrain_viewer.so"), os.path.join(dest, "bin", "libeditbrain_viewer.so"))
        # Each library once, under the name programs ask for it by (libavcodec.so.63).
        for lib in glob.glob(os.path.join(ffmpeg, "lib", "*.so.*")):
            if not os.path.islink(lib):
                copy(lib, os.path.join(dest, "lib", ".".join(os.path.basename(lib).split(".")[:3])))
        for lib in glob.glob(os.path.join(built, "carried", "*")):
            copy(lib, os.path.join(dest, "lib", os.path.basename(lib)))
    tree(os.path.join(ROOT, "python"), os.path.join(dest, "python"), skip=("tutorials", "style_baseline.json"), top=("*_check.py",))  # the checks are python/'s own files: a module of the shell may end the same
    tree(os.path.join(ROOT, "docs"), os.path.join(dest, "docs"))
    tree(os.path.join(ROOT, "text"), os.path.join(dest, "text"))  # the languages' catalogs (docs/text.md)
    for pattern in SCRIPTS:
        for s in glob.glob(os.path.join(ROOT, "scripts", pattern)):
            to = os.path.join(dest, "scripts", os.path.basename(s))
            tree(s, to) if os.path.isdir(s) else copy(s, to)
    # What the code reads from beside the crates: the titles' fonts.
    tree(os.path.join(ROOT, "crates", "titler", "fonts"), os.path.join(dest, "crates", "titler", "fonts"))
    for name in ("LICENSE", "ADDITIONAL-TERMS", "README.md", "AGENTS.md"):
        copy(os.path.join(ROOT, name), os.path.join(dest, name))
    if MAC:
        # Built here from FFmpeg's source with --enable-gpl --enable-version3: the GPL, version 3.
        with open(os.path.join(dest, "licenses", "FFmpeg.txt"), "w", encoding="utf-8") as f:
            first = subprocess.run([os.path.join(dest, "bin", "ffmpeg"), "-hide_banner", "-version"], capture_output=True, text=True).stdout
            f.write("FFmpeg, built from its source (packaging/macos/ffmpeg.sh) under the GNU General Public License, version 3 or later:\n"
                    "https://www.gnu.org/licenses/gpl-3.0.txt\n\n" + first)
    else:
        copy(os.path.join(ffmpeg, "LICENSE.txt"), os.path.join(dest, "licenses", "FFmpeg.txt"))
    # The other licenses what it carries asks to go with it: Qt's (the LGPL), uv's, the
    # AppImage runtime's (Linux), and on Linux each carried library's package's.
    for f in sorted(os.listdir(os.path.join(ROOT, "packaging", "licenses"))):
        if f != "AppImage-runtime.txt" or SYSTEM == "linux":
            copy(os.path.join(ROOT, "packaging", "licenses", f), os.path.join(dest, "licenses", f))
    if SYSTEM == "linux":
        for f in sorted(glob.glob(os.path.join(built, "carried-licenses", "*.txt"))):
            copy(f, os.path.join(dest, "licenses", os.path.basename(f)))
    python(cache, built, dest)


def python(cache, built, dest):
    """The release's own Python (runtime/) with the shell's packages, the Python API made
    from proto/, and everything compiled."""
    runtime = os.path.join(dest, "runtime")
    tree(unpacked(cache, f"python-{SYSTEM}"), runtime)
    py = os.path.join(runtime, "python.exe") if WINDOWS else os.path.join(runtime, "bin", "python3.12")
    lib = os.path.join(runtime, "Lib") if WINDOWS else os.path.join(runtime, "lib", "python3.12")
    site = os.path.join(lib, "site-packages")
    uv = os.path.join(dest, "bin", "uv.exe" if WINDOWS else "uv")
    say("the shell's packages")
    run([uv, "pip", "install", "-q", "--python", py, "--break-system-packages", "--link-mode", "copy",
         "-r", os.path.join(ROOT, "scripts", "requirements-shell.txt")])
    api = os.path.join(dest, "python", "editbrain_api")
    run([py, "-m", "grpc_tools.protoc", "-Iproto", f"--python_out={api}", *sorted(glob.glob("proto/editbrain/v1/*.proto", root_dir=ROOT))], cwd=ROOT)
    # What made the API, and pip: nothing in a release uses them.
    run([uv, "pip", "uninstall", "-q", "--python", py, "--break-system-packages", "grpcio-tools", "grpcio", "setuptools", "pip"])
    for name in PY_DROP:
        shutil.rmtree(os.path.join(lib, name), ignore_errors=True)
    for extra in glob.glob(os.path.join(lib, "config-*")) + glob.glob(os.path.join(runtime, "lib", "tcl*")) + glob.glob(os.path.join(runtime, "lib", "tk*")) \
            + glob.glob(os.path.join(runtime, "lib", "itcl*")) + glob.glob(os.path.join(runtime, "lib", "thread*")) + glob.glob(os.path.join(runtime, "tcl")):
        shutil.rmtree(extra, ignore_errors=True)
    # Programs the packages install name the folder they were installed in: none is used.
    scripts = os.path.join(runtime, "Scripts") if WINDOWS else os.path.join(runtime, "bin")
    for f in os.listdir(scripts) if os.path.isdir(scripts) else []:
        if not f.lower().startswith("python") and not f.lower().endswith(".dll"):
            os.remove(os.path.join(scripts, f))
    qt(site, built)
    say("compiling the Python")
    # Compiled files checked against their source by its hash, not its time, which an
    # installer or an image need not keep; the build's own folder is not written into them.
    run([py, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "checked-hash", "-s", dest, "-p", "editbrain",
         os.path.join(dest, "python"), lib], stdout=subprocess.DEVNULL)


def qt(site, built):
    """PySide6 without the Qt modules the shell never loads, and on Linux with the small
    X11 libraries Qt needs that a desktop may not have."""
    pyside = os.path.join(site, "PySide6")
    before = size(pyside)
    for base, dirs, files in os.walk(pyside, topdown=True):
        for d in list(dirs):
            if d in QT_DROP_NAMES or QT_DROP.search(d):
                shutil.rmtree(os.path.join(base, d))
                dirs.remove(d)
        for f in files:
            if f in QT_DROP_NAMES or f.split(".")[0] in QT_DROP_NAMES or QT_DROP.search(f) or f.endswith(".pyi") or re.search(r"qtvirtualkeyboard|webengine", f, re.I):
                os.remove(os.path.join(base, f))
    if MAC:
        qt_macos(pyside)
    elif not WINDOWS:
        for lib in glob.glob(os.path.join(built, "carried-qt", "*")):
            copy(lib, os.path.join(pyside, "Qt", "lib", os.path.basename(lib)))
        # A library or plugin left that needs a module taken out goes too, and then what
        # needed that one; the modules the shell loads are tried afterwards (try_folder).
        while True:
            gone = []
            for base, _, files in os.walk(pyside):
                for f in files:
                    path = os.path.join(base, f)
                    if ".so" not in f or os.path.islink(path):
                        continue
                    out = subprocess.run(["ldd", path], capture_output=True, text=True).stdout
                    if any("not found" in ln and re.match(r"\s*lib(Qt6|pyside6|shiboken6)", ln) for ln in out.splitlines()):
                        gone.append(path)
            if not gone:
                break
            for path in gone:
                os.remove(path)
        if not os.path.exists(os.path.join(pyside, "Qt", "plugins", "platforms", "libqxcb.so")):
            sys.exit("release: Qt's X11 plugin went with what the Qt lists in this script take out")
    elif not os.path.exists(os.path.join(pyside, "plugins", "platforms", "qwindows.dll")):
        # The folder is tried with Qt offscreen, which would not miss it.
        sys.exit("release: Qt's Windows plugin went with what the Qt lists in this script take out")
    say(f"Qt: {before // 2**20} MB as installed, {size(pyside) // 2**20} MB carried")


def qt_macos(pyside):
    """macOS: a library or plugin left that needs a Qt module taken out goes too, and then
    what needed that one, as on Linux; Qt's modules are frameworks there."""
    libs = os.path.join(pyside, "Qt", "lib")

    def code():
        for base, _, files in os.walk(pyside):
            for f in files:
                path = os.path.join(base, f)
                if os.path.islink(path):
                    continue
                framework = re.search(r"/(Qt\w+)\.framework/Versions/[^/]+$", base)
                if f.endswith((".dylib", ".so")) or (framework and f == framework.group(1)):
                    yield path

    while True:
        gone = []
        for path in code():
            out = subprocess.run(["otool", "-L", path], capture_output=True, text=True).stdout.splitlines()[1:]
            for line in out:
                name = line.strip().split(" (")[0]
                m = re.match(r"@rpath/((Qt\w+)\.framework/.*|lib(pyside6|shiboken6)[^/]*)$", name)
                if m and not os.path.exists(os.path.join(libs if m.group(2) else pyside, m.group(1))) \
                        and not os.path.exists(os.path.join(pyside, "..", "shiboken6", m.group(1))):
                    gone.append(path)
                    break
        if not gone:
            break
        for path in gone:
            framework = re.match(r"(.*/Qt\w+\.framework)/", path)
            shutil.rmtree(framework.group(1)) if framework else os.remove(path)
    if not os.path.exists(os.path.join(pyside, "Qt", "plugins", "platforms", "libqcocoa.dylib")):
        sys.exit("release: Qt's macOS plugin went with what the Qt lists in this script take out")


def size(path):
    return sum(os.path.getsize(os.path.join(b, f)) for b, _, fs in os.walk(path) for f in fs if not os.path.islink(os.path.join(b, f)))


def try_folder(dest):
    """The folder tried where it stands, with nothing of the user's touched: its FFmpeg
    runs, its Python loads Qt and the viewer library, and its engine starts on a
    configuration and a socket of its own and answers its own client."""
    exe = ".exe" if WINDOWS else ""
    py = os.path.join(dest, "runtime", "python.exe") if WINDOWS else os.path.join(dest, "runtime", "bin", "python")
    # (macOS: /tmp, since a socket's path there has little room and the user's own temporary folder has a long name.)
    work = tempfile.mkdtemp(prefix="editbrain-release-try-", dir="/tmp" if MAC else os.environ.get("XDG_RUNTIME_DIR") if not WINDOWS else None)
    env = dict(os.environ, PATH=os.pathsep.join([os.path.join(dest, "bin"), os.environ.get("PATH", "")]),
               PYTHONPATH=os.pathsep.join([os.path.join(dest, "python"), os.path.join(dest, "python", "editbrain_api")]),
               EDITBRAIN_CONFIG=os.path.join(work, "config"), EDITBRAIN_SOCKET=os.path.join(work, "engine.sock"), QT_QPA_PLATFORM="offscreen")
    for var in ("PYTHONHOME", "VIRTUAL_ENV", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "FFMPEG_DIR", "EDITBRAIN_VIEWER_LIB"):
        env.pop(var, None)
    try:
        first = subprocess.run([os.path.join(dest, "bin", "ffmpeg" + exe), "-version"], capture_output=True, text=True, env=env, check=True).stdout.splitlines()[0]
        say(f"tried: {first.split(' Copyright')[0]}")
        run([py, "-c", "from PySide6 import QtCore, QtGui, QtWidgets, QtSvg, QtMultimedia, QtPdf\n"
                       "app = QtWidgets.QApplication([])\n"
                       "from editbrain import qt, runtime\nqt.viewer_lib()\n"
                       "import editbrain_shell.shell, editbrain_media_tool.__main__\n"
                       "print('release: tried: Python', __import__('sys').version.split()[0], '· Qt', QtCore.qVersion(), '· the shell and the viewer library load')"],
            env=env, cwd=dest)
        log = open(os.path.join(work, "engine.log"), "wb")
        engine = subprocess.Popen([os.path.join(dest, "bin", "editbrain-engine" + exe)], env=env, cwd=dest, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            run([py, "-c", "import time\nfrom editbrain.client import Engine\n"
                           "for _ in range(150):\n"
                           "    try:\n        e = Engine(); e.status(); break\n"
                           "    except OSError:\n        time.sleep(0.1)\n"
                           "else:\n    raise SystemExit('the engine did not answer')\n"
                           "print('release: tried: the engine starts and answers')\n"
                           "try:\n    e.stop_engine()\nexcept Exception:\n    pass"], env=env, cwd=dest)
            engine.wait(timeout=20)
        except Exception:
            engine.kill()
            sys.stdout.write(open(os.path.join(work, "engine.log"), errors="replace").read()[-3000:])
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def appimage(cache, dest, out, name):
    """The folder as one file that runs where it is put."""
    tool, runtime = fetch(cache, "appimagetool"), fetch(cache, "appimage-runtime")
    os.chmod(tool, os.stat(tool).st_mode | stat.S_IXUSR)
    with tempfile.TemporaryDirectory(dir=out) as work:
        app = os.path.join(work, "editbrain.AppDir")
        shutil.copytree(dest, app, symlinks=True, copy_function=os.link)
        pack = os.path.join(ROOT, "packaging")
        shutil.copy(os.path.join(pack, "linux", "AppRun"), os.path.join(app, "AppRun"))
        os.chmod(os.path.join(app, "AppRun"), 0o755)
        shutil.copy(os.path.join(pack, "linux", f"{APP_ID}.desktop"), os.path.join(app, f"{APP_ID}.desktop"))
        shutil.copy(os.path.join(pack, "editbrain.png"), os.path.join(app, f"{APP_ID}.png"))
        os.symlink(f"{APP_ID}.png", os.path.join(app, ".DirIcon"))
        target = os.path.join(out, f"editbrain-{name}-x86_64.AppImage")
        say(f"the AppImage: {target}")
        run([tool, "--appimage-extract-and-run", "--no-appstream", "--runtime-file", runtime, app, target],
            env=dict(os.environ, ARCH="x86_64"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return target


def deb(dest, out, name, v):
    """The folder as a Debian package: /opt/editbrain, the editbrain command, and the
    desktop's menu entry and icon."""
    pack = os.path.join(ROOT, "packaging")
    # Debian's order of versions: a development build comes before its release.
    version = v if name == v else v + "~" + name[len(v) + 1:]
    with tempfile.TemporaryDirectory(dir=out) as work:
        root = os.path.join(work, "editbrain")
        os.makedirs(os.path.join(root, "opt"))
        shutil.copytree(dest, os.path.join(root, "opt", "editbrain"), symlinks=True, copy_function=os.link)
        copy(os.path.join(pack, "linux", "editbrain"), os.path.join(root, "usr", "bin", "editbrain"))
        os.chmod(os.path.join(root, "usr", "bin", "editbrain"), 0o755)
        copy(os.path.join(pack, "linux", f"{APP_ID}.desktop"), os.path.join(root, "usr", "share", "applications", f"{APP_ID}.desktop"))
        copy(os.path.join(pack, "editbrain.png"), os.path.join(root, "usr", "share", "icons", "hicolor", "256x256", "apps", f"{APP_ID}.png"))
        copy(os.path.join(dest, "LICENSE"), os.path.join(root, "usr", "share", "doc", "editbrain", "copyright"))
        control = open(os.path.join(pack, "linux", "control"), encoding="utf-8").read()
        control = control.replace("@VERSION@", version).replace("@SIZE@", str(size(dest) // 1024))
        os.makedirs(os.path.join(root, "DEBIAN"))
        open(os.path.join(root, "DEBIAN", "control"), "w", encoding="utf-8").write(control)
        # Installed for everyone, written by root alone, whatever this machine's umask.
        # (Hard links: the folder's files take the same modes.)
        for at, dirs, files in os.walk(root):
            for p in [at, *(os.path.join(at, n) for n in dirs + files)]:
                if not os.path.islink(p):
                    mode = os.stat(p).st_mode
                    os.chmod(p, 0o755 if os.path.isdir(p) or mode & 0o100 else 0o644)
        target = os.path.join(out, f"editbrain-{name}-amd64.deb")
        say(f"the Debian package: {target}")
        # xz: read by every dpkg, where a distribution's default may be newer than another's.
        run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", root, target], stdout=subprocess.DEVNULL)
    return target


def iscc():
    found = shutil.which("ISCC") or shutil.which("iscc")
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        for sub in (os.path.join("Programs", "Inno Setup 6"), "Inno Setup 6"):
            p = os.path.join(base, sub, "ISCC.exe")
            if not found and base and os.path.exists(p):
                found = p
    return found or sys.exit("release: the installer is made by Inno Setup: winget install JRSoftware.InnoSetup")


def signing_windows(cache, metadata):
    """signtool's command to sign by Artifact Signing, each file with a timestamp. `metadata`:
    the file naming the account's endpoint, the account and its certificate profile, kept by
    the person making the release, not here. Who signs is whoever is signed in to Azure on
    the machine (`az login`)."""
    if not os.path.isfile(metadata):
        sys.exit(f"release: --sign: no file {metadata} (docs/releases.md, Signing a Windows release)")
    tool = sorted(glob.glob(os.path.join(unpacked(cache, "signtool"), "bin", "*", "x64", "signtool.exe")))[-1]
    dlib = os.path.join(unpacked(cache, "artifact-signing"), "bin", "x64", "Azure.CodeSigning.Dlib.dll")
    return tool, ["sign", "/fd", "SHA256", "/tr", TIMESTAMP, "/td", "SHA256", "/dlib", dlib, "/dmdf", metadata]


def sign_windows(cache, metadata, files):
    """Files signed, then checked as Windows will (`signtool verify /pa`)."""
    tool, sign = signing_windows(cache, metadata)
    run([tool, *sign, *files], stdout=subprocess.DEVNULL)
    run([tool, "verify", "/pa", "/q", *files], stdout=subprocess.DEVNULL)
    say(f"signed: {len(files)} file{'s' if len(files) != 1 else ''}, with a timestamp")


def installer(dest, out, name, v, cache=None, metadata=None):
    """The folder as Windows' installer (packaging/windows/editbrain.iss); with `metadata`,
    signed, its uninstaller too, by Inno Setup's own call to signtool."""
    target = f"editbrain-{name}-windows-x86_64-setup"
    say(f"the installer: {os.path.join(out, target)}.exe")
    signed = []
    if metadata:
        tool, sign = signing_windows(cache, metadata)
        # Inno Setup's way to be given a signing command: $q a quote, $f the file.
        command = " ".join(f"$q{a}$q" if " " in a or os.sep in a else a for a in [tool, *sign]) + " $q$f$q"
        signed = ["/DSign", f"/Seditbrain={command}"]
    run([iscc(), "/Qp", *signed, f"/DVersion={v}", f"/DSource={dest}", f"/DOut={out}", f"/DName={target}", os.path.join(ROOT, "packaging", "windows", "editbrain.iss")])
    made = os.path.join(out, target + ".exe")
    if metadata:
        run([tool, "verify", "/pa", "/q", made], stdout=subprocess.DEVNULL)
        say("the installer is signed, with a timestamp")
    return made


def icns(dest, to):
    """packaging/editbrain.svg as a macOS icon, each size drawn from the drawing by the
    release's own Qt."""
    py = os.path.join(dest, "runtime", "bin", "python")
    with tempfile.TemporaryDirectory() as work:
        icons = os.path.join(work, "editbrain.iconset")
        os.makedirs(icons)
        run([py, "-c", "import sys\nfrom PySide6 import QtCore, QtGui, QtSvg\n"
                       "app = QtGui.QGuiApplication([])\nr = QtSvg.QSvgRenderer(sys.argv[1])\n"
                       "for n in (16, 32, 128, 256, 512):\n"
                       "    for scale in (1, 2):\n"
                       "        im = QtGui.QImage(n * scale, n * scale, QtGui.QImage.Format.Format_ARGB32)\n"
                       "        im.fill(0)\n        p = QtGui.QPainter(im)\n        r.render(p)\n        p.end()\n"
                       "        im.save(f'{sys.argv[2]}/icon_{n}x{n}' + ('@2x' if scale == 2 else '') + '.png')\n",
             os.path.join(ROOT, "packaging", "editbrain.svg"), icons], env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        run(["iconutil", "-c", "icns", "-o", to, icons])


def app(cache, dest, out, v, name, identity=None):
    """The folder as editbrain.app (packaging/macos): its own small program, which is the
    shell, with the release in Contents/Resources/editbrain."""
    target = os.path.join(out, "editbrain.app")
    say(f"the application: {target}")
    shutil.rmtree(target, ignore_errors=True)
    contents = os.path.join(target, "Contents")
    release = os.path.join(contents, "Resources", "editbrain")
    os.makedirs(os.path.join(contents, "MacOS"))
    os.makedirs(os.path.join(contents, "Resources"))
    run(["cp", "-Rc", dest, release])  # (-c: the files shared with the folder's, not written twice)
    plist = open(os.path.join(ROOT, "packaging", "macos", "Info.plist"), encoding="utf-8").read()
    system = subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True, check=True).stdout.strip().split(".")[0] + ".0"
    with open(os.path.join(contents, "Info.plist"), "w", encoding="utf-8") as f:
        f.write(plist.replace("@VERSION@", v).replace("@BUILD@", name).replace("@SYSTEM@", system))
    icns(dest, os.path.join(contents, "Resources", "editbrain.icns"))
    # Its program is built against the Python the release carries, and looks for it there.
    python = unpacked(cache, "python-macos")
    program = os.path.join(contents, "MacOS", "editbrain")
    run(["clang", "-O2", "-arch", "arm64", f"-mmacosx-version-min={system}", f"-I{os.path.join(python, 'include', 'python3.12')}",
         os.path.join(ROOT, "packaging", "macos", "launcher.c"), f"-L{os.path.join(python, 'lib')}", "-lpython3.12",
         "-Wl,-rpath,@executable_path/../Resources/editbrain/runtime/lib", "-o", program])
    sign_macos(target, identity)
    return target


def mach_o(path):
    """Whether `path` is a macOS program or library (by how the file begins)."""
    try:
        with open(path, "rb") as f:
            return f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
    except OSError:
        return False


def sign_macos(target, identity):
    """editbrain.app signed from the inside out: every program and library in it, Qt's
    frameworks, then the application, all with the hardened runtime. `identity`: a
    Developer ID Application certificate's name in the keychain, or None for no identity
    (ad hoc), which runs where it was built and elsewhere once the person allows it.

    What a program may do under the hardened runtime is in packaging/macos: the shell's
    (editbrain.entitlements, for the application's own program and the Python it starts
    helpers with) and the plugin hosts' (hosts.entitlements). Signed with no identity
    nothing has a team, so a program could load none of the release's own libraries:
    each program is then also let off library validation, which a Developer ID's are not."""
    pack = os.path.join(ROOT, "packaging", "macos")
    release = os.path.join(target, "Contents", "Resources", "editbrain")
    own, hosts = os.path.join(pack, "editbrain.entitlements"), os.path.join(pack, "hosts.entitlements")
    work = tempfile.mkdtemp(prefix="editbrain-sign-")
    try:
        if identity is None:
            import plistlib

            def loose(src, name):
                d = plistlib.load(open(src, "rb")) if src else {}
                d["com.apple.security.cs.disable-library-validation"] = True
                to = os.path.join(work, name)
                plistlib.dump(d, open(to, "wb"))
                return to
            own, hosts, plain = loose(own, "own.plist"), loose(hosts, "hosts.plist"), loose(None, "plain.plist")
        else:
            plain = None
        base = ["codesign", "--force", "--options", "runtime", "--sign", identity or "-", *(["--timestamp"] if identity else [])]

        def sign(path, entitlements=None):
            run([*base, *(["--entitlements", entitlements] if entitlements else []), path], stderr=subprocess.DEVNULL)

        frameworks, files = set(), []
        for folder_, dirs, names in os.walk(target):
            for d in dirs:
                if d.endswith(".framework"):
                    frameworks.add(os.path.join(folder_, d))
            for n in names:
                path = os.path.join(folder_, n)
                if not os.path.islink(path) and mach_o(path):
                    files.append(path)
        program = os.path.join(target, "Contents", "MacOS", "editbrain")
        bin_ = os.path.join(release, "bin") + os.sep
        python = os.path.join(release, "runtime", "bin") + os.sep
        # The deepest first, so what holds a thing is signed after it.
        for path in sorted(files, key=lambda p: -p.count(os.sep)):
            if path == program:
                continue
            if path.startswith(python):
                sign(path, own)
            elif path.startswith(bin_) and not path.endswith(".dylib"):
                sign(path, hosts if os.path.basename(path) in ("editbrain-plughost", "editbrain-ofxhost") else plain)
            else:
                sign(path)
        for f in sorted(frameworks, key=lambda p: -p.count(os.sep)):
            sign(f)
        sign(target, own)
        run(["codesign", "--verify", "--deep", "--strict", target])
        say(f"signed: {len(files)} programs and libraries, {len(frameworks)} frameworks, " + (f"as {identity.split(':')[0]}" if identity else "with no identity"))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def dmg(application, out, name, identity=None):
    """editbrain.app in a disk image, beside a link to Applications to drag it onto;
    signed too when there is an identity."""
    target = os.path.join(out, f"editbrain-{name}-macos-{ARCH}.dmg")
    say(f"the disk image: {target}")
    with tempfile.TemporaryDirectory(dir=out) as work:
        run(["cp", "-Rc", application, os.path.join(work, "editbrain.app")])
        os.symlink("/Applications", os.path.join(work, "Applications"))
        if os.path.exists(target):
            os.remove(target)
        run(["hdiutil", "create", "-quiet", "-volname", "editbrain", "-srcfolder", work, "-format", "ULFO", target])
    if identity:
        run(["codesign", "--force", "--timestamp", "--sign", identity, target], stderr=subprocess.DEVNULL)
    return target


def notarize(path, profile):
    """editbrain.app or the disk image sent to Apple to be notarized, waited for, and the
    ticket stapled to it, so macOS opens it on a machine that is not online. Both are: the
    app first, before the disk image is made from it, so an app dragged to Applications
    carries its own ticket and opens offline the first time too, not only the disk image.
    An app goes to Apple as a zip (notarytool takes no folder). `profile`: a notarytool
    keychain profile's name (made once with `xcrun notarytool store-credentials`): what
    signs in to Apple is in the keychain, never here."""
    say(f"notarizing {os.path.basename(path)} (Apple's answer is waited for)")
    if path.endswith(".app"):
        with tempfile.TemporaryDirectory() as work:
            z = os.path.join(work, "editbrain.zip")
            run(["ditto", "-c", "-k", "--keepParent", path, z])
            run(["xcrun", "notarytool", "submit", z, "--keychain-profile", profile, "--wait"])
        assess = ["spctl", "--assess", "--type", "execute", "--verbose", path]
    else:
        run(["xcrun", "notarytool", "submit", path, "--keychain-profile", profile, "--wait"])
        assess = ["spctl", "--assess", "--type", "open", "--context", "context:primary-signature", "--verbose", path]
    run(["xcrun", "stapler", "staple", path])
    run(["xcrun", "stapler", "validate", path])
    said = subprocess.run(assess, capture_output=True, text=True)
    say("macOS says of it: " + (said.stdout + said.stderr).strip().replace("\n", "; "))


def main():
    ap = argparse.ArgumentParser(description="Releases to install, made from this checkout (docs/releases.md).")
    kinds = ("folder", "installer") if WINDOWS else ("folder", "app", "dmg") if MAC else ("folder", "appimage", "deb")
    ap.add_argument("what", nargs="*", choices=[*kinds, []], help=f"what to make (all of: {', '.join(kinds)})")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    sys.path.insert(0, os.path.join(ROOT, "python", "editbrain_api"))
    from editbrain import runtime
    cache_home = runtime.cache_home()
    ap.add_argument("--cache", default=os.path.join(cache_home, "editbrain-release"))
    ap.add_argument("--no-build", action="store_true", help="use the programs as last built in the cache")
    ap.add_argument("--no-try", action="store_true", help="don't start the folder's engine (a machine with no graphics card)")
    if MAC:
        ap.add_argument("--sign", default=os.environ.get("EDITBRAIN_SIGN_IDENTITY"), metavar="IDENTITY",
                        help="the Developer ID Application certificate to sign with, by its name in the keychain (else $EDITBRAIN_SIGN_IDENTITY; with neither, signed with no identity)")
        ap.add_argument("--notarize", metavar="PROFILE", help="send the disk image to Apple to be notarized, signed in by this notarytool keychain profile; only with --sign")
    if WINDOWS:
        ap.add_argument("--sign", default=os.environ.get("EDITBRAIN_SIGN_METADATA"), metavar="FILE",
                        help="sign editbrain's programs and the installer by Artifact Signing, its account and profile named in this file (else $EDITBRAIN_SIGN_METADATA; with neither, not signed)")
    a = ap.parse_args()
    what = a.what or kinds
    if MAC and a.notarize and not (a.sign and "dmg" in what):
        sys.exit("release: --notarize is for a disk image signed with a Developer ID (--sign)")
    out, cache = os.path.abspath(a.out), os.path.abspath(a.cache)
    os.makedirs(out, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    v, name = version()
    dest = os.path.join(out, f"editbrain-{name}-{SYSTEM}-{ARCH}")
    if a.no_build:
        built = os.path.join(cache, f"target-{SYSTEM}", "release")
    else:
        built = build_windows(cache) if WINDOWS else build_macos(cache) if MAC else build_linux(cache)
    folder(cache, built, dest)
    if WINDOWS and a.sign:
        # What editbrain builds; the libraries and programs it carries are others' (FFmpeg's, uv,
        # Python's), as they publish them.
        ours = [os.path.join(dest, "bin", p + ".exe") for p in PROGRAMS] + [os.path.join(dest, "bin", "editbrain_viewer.dll")]
        sign_windows(cache, os.path.abspath(a.sign), ours)
    if a.no_try:
        say("not tried: its engine was not started here")
    else:
        try_folder(dest)
    made = []
    if "appimage" in what:
        made.append(appimage(cache, dest, out, name))
    if "deb" in what:
        made.append(deb(dest, out, name, v))
    if "installer" in what:
        made.append(installer(dest, out, name, v, cache, os.path.abspath(a.sign) if a.sign else None))
    if "app" in what or "dmg" in what:
        application = app(cache, dest, out, v, name, a.sign)
        if "dmg" in what:
            if a.notarize:
                notarize(application, a.notarize)
            made.append(dmg(application, out, name, a.sign))
            if a.notarize:
                notarize(made[-1], a.notarize)
    # Each file's SHA-256, for the download page, and what Help ▸ Check for updates reads
    # from the website (the release's page says where it goes).
    if made:
        # Every package of this version made here, those of an earlier run too.
        packages = sorted(p for p in glob.glob(os.path.join(out, f"editbrain-{name}-*")) if os.path.isfile(p))
        # Unix line ends on every system: sha256sum -c reads a Windows one as part of the name.
        with open(os.path.join(out, f"SHA256SUMS-{SYSTEM}.txt"), "w", encoding="utf-8", newline="\n") as f:
            for m in packages:
                f.write(f"{sha256(m)}  {os.path.basename(m)}\n")
        # Only for a release: a development build's would tell the website of a version
        # that is not out.
        if name == v:
            with open(os.path.join(out, "latest.json"), "w", encoding="utf-8") as f:
                json.dump({"version": v, "date": datetime.date.today().isoformat(), "notes": NOTES.format(version=v)}, f, indent=1)
                f.write("\n")
    say("done: " + ", ".join(os.path.basename(m) for m in made or [dest]))


if __name__ == "__main__":
    main()
