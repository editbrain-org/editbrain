"""The interface as a whole: saved and loaded as a package, and the default one always there.

The default interface, as first installed, is always there to fall back on: whatever is
done to an interface, the default one can be loaded. An interface is saved and loaded
as a package, like a layout but much bigger.

The interface is how editbrain looks and works for someone, apart from their work: the
layouts, the keys, the theme and colors, the text sizes, the monitors' guides, every
setting outside Settings' Project area (which is everyone's on the project), and their
own panels, themes and icons (files in ~/.config/editbrain). Left out of a package: what
belongs to this machine (panel folders, the interface size, the cache, the
transcription tools' folder) and editing state (patching, track selections).

An interface package is one file, <name>.ebinterface, in ~/.config/editbrain/interfaces:
a zip holding interface.json ({"format", "version", "name", "made", "machine", "prefs",
"files"}) and the files themselves under panels/, themes/ and icons/. Loading one first
saves what was there as a package ("Before …", in interfaces/backups) and moves the own
files there aside, never deleting them, so a load can always be undone by loading that.
A package from another machine that brings panels (programs) asks first, naming them.

"editbrain default" is the one built-in package: the interface as first installed, which
can't be changed. `scripts/editbrain --default` (or Window ▸ Interface ▸ Start the default
interface) starts the shell on it, fresh every time, whatever has happened to one's own:
the shell then reads and writes its interface settings under a name of their own
(DefaultView), cleared at each start, loads only the built-in panels and icons, and never
touches one's own. A bar in the menu bar says so, with Back to my interface and Make this
my interface (one's own saved as a package first)."""

import json
import os
import shutil
import socket
import time
import zipfile

from editbrain import runtime
from editbrain import text as TX

FORMAT, VERSION = "editbrain interface", 1  # not text
EXT = ".ebinterface"
DEFAULT_NAME = "editbrain default"  # not text: the name a script and a settings file give it
DEFAULT_ENV = "EDITBRAIN_DEFAULT_INTERFACE"  # set: the shell runs the default interface
PREFIX = "default_interface."  # where the default interface keeps its settings
FILE_KINDS = ("panels", "themes", "icons")

# Interface settings that no Settings row names: the named layouts and keymaps, and the
# bins' and layouts' own.
EXTRA = ("shell.layouts", "shell.keymaps", "shell.colour_layout", "shell.compare_layout", "bin.columns", "bin.mode")
# Settings rows that belong to this machine: not carried in a package (the default
# interface still sets them aside, so it starts as installed here too).
MACHINE = ("shell.panel_paths", "shell.scale", "shell.warn_desktop_scaled", "media.cache_gb", "transcribe.tools")


def config_dir():
    base = runtime.config_home()
    return os.path.join(base, "editbrain")


def packages_dir():
    return os.path.join(config_dir(), "interfaces")


def backups_dir():
    return os.path.join(packages_dir(), "backups")


def file_dir(kind):
    return os.path.join(config_dir(), kind)


def settings_keys():
    from editbrain_shell import settings as ST
    keys = []
    for row in ST.settings():
        if row.area != "Project":
            keys += [k for k in row.keys if k not in keys]
    return keys


def carried_keys():
    """The preferences a package carries."""
    keys = [k for k in settings_keys() + list(EXTRA) if k not in MACHINE]
    return sorted(set(keys))


def default_keys():
    """The preferences the default interface keeps apart (cleared at its start): what a
    package carries, and this machine's interface settings too."""
    return sorted(set(carried_keys()) | set(MACHINE))


def in_default():
    return os.environ.get(DEFAULT_ENV) == "1"


class DefaultView:
    """The engine as the default interface sees it: its interface settings under PREFIX,
    one's own never read or written; everything else as it is."""

    def __init__(self, engine):
        self._engine = engine
        self.keys = set(default_keys())

    def __getattr__(self, name):
        return getattr(self._engine, name)

    def start_fresh(self):
        """As first installed: the default interface's settings from last time taken away."""
        for k in list(self._engine.preferences(PREFIX)):
            self._engine.set_preference(k, remove=True)

    def preferences(self, prefix=""):
        own = {k: v for k, v in self._engine.preferences(prefix).items() if k not in self.keys and not k.startswith(PREFIX)}
        if prefix.startswith(PREFIX):
            return own
        mine = {k[len(PREFIX):]: v for k, v in self._engine.preferences(PREFIX + prefix).items()}
        return {**own, **mine}

    def set_preference(self, key, value=None, remove=False):
        return self._engine.set_preference(PREFIX + key if key in self.keys else key, value, remove=remove)

    def event(self, ev):
        """A state event as the default interface sees it, or None: its own settings' changes
        under their usual names; one's own interface settings' changes not at all."""
        if not ev.HasField("preference"):
            return ev
        key = ev.preference.key
        if key.startswith(PREFIX):
            ev.preference.key = key[len(PREFIX):]
            return ev
        return None if key in self.keys else ev


# Packages.

def safe_name(name):
    name = "".join(c if c.isalnum() or c in " -_.,()" else "-" for c in str(name)).strip(" .")
    if not name:
        raise ValueError(TX.tr("a package needs a name"))
    return name[:120]


def path_of(name, folder=None):
    return os.path.join(folder or packages_dir(), safe_name(name) + EXT)


def own_files():
    """One's own panels, themes and icons: {kind: [file names]}."""
    out = {}
    for kind in FILE_KINDS:
        d = file_dir(kind)
        out[kind] = sorted(f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f)) and not f.startswith(".")) if os.path.isdir(d) else []
    return out


def save(engine, name, folder=None, files=True):
    """The interface as it is (as `engine` sees it: one's own, or the default interface's
    through a DefaultView) into a package called `name`; its path. Files: one's own panels,
    themes and icons go in, except in the default interface, which has none."""
    prefs = {}
    for k in carried_keys():
        v = engine.preferences(k).get(k)
        if v is not None:
            prefs[k] = v
    listed = own_files() if files and not isinstance(engine, DefaultView) else {k: [] for k in FILE_KINDS}
    path = path_of(name, folder)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("interface.json", json.dumps({"format": FORMAT, "version": VERSION, "name": name, "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                 "machine": socket.gethostname(), "prefs": prefs, "files": listed}, indent=1, sort_keys=True))
        for kind, names in listed.items():
            for f in names:
                z.write(os.path.join(file_dir(kind), f), f"{kind}/{f}")
    os.replace(part, path)
    return path


def read(path):
    """A package's description (interface.json), checked."""
    with zipfile.ZipFile(path) as z:
        info = json.loads(z.read("interface.json"))
    if info.get("format") != FORMAT:
        raise ValueError(TX.tr("{file} is not an editbrain interface package", file=os.path.basename(path)))
    if int(info.get("version", 0)) > VERSION:
        raise ValueError(TX.tr("{file} was made by a newer editbrain (version {version})", file=os.path.basename(path), version=info.get("version")))
    return info


def listed():
    """The packages there are: [(name, path)], the built-in default first (path None)."""
    out = [(DEFAULT_NAME, None)]
    d = packages_dir()
    if os.path.isdir(d):
        for f in sorted(os.listdir(d), key=str.lower):
            if f.endswith(EXT):
                try:
                    out.append((read(os.path.join(d, f)).get("name") or f[:-len(EXT)], os.path.join(d, f)))
                except Exception:  # noqa: BLE001  (not a package: not listed)
                    pass
    return out


def foreign_panels(info):
    """The panels a package from another machine brings, which are asked about first."""
    if info.get("machine") == socket.gethostname():
        return []
    return list((info.get("files") or {}).get("panels") or [])


def load(engine, path, panels=True):
    """Make package `path` the interface (None: the built-in default): what was there
    saved first as a package in backups, one's own files moved aside there (never
    deleted), the package's files put in place (its panels only with `panels`), and every
    carried preference set to the package's or taken away. Gives the backup's path."""
    info = read(path) if path else {"name": DEFAULT_NAME, "prefs": {}, "files": {}}
    stamp = time.strftime("%Y-%m-%d %H.%M.%S")
    backup = save(engine, TX.tr("Before {name} {stamp}", name=info.get("name", TX.tr("a package")), stamp=stamp), folder=backups_dir())
    aside = os.path.join(backups_dir(), f"files {stamp}")
    for kind, names in own_files().items():
        for f in names:
            os.makedirs(os.path.join(aside, kind), exist_ok=True)
            shutil.move(os.path.join(file_dir(kind), f), os.path.join(aside, kind, f))
    if path:
        with zipfile.ZipFile(path) as z:
            for kind in FILE_KINDS:
                if kind == "panels" and not panels:
                    continue
                for f in (info.get("files") or {}).get(kind) or []:
                    f = os.path.basename(f)  # a name, never a path out of the folder
                    os.makedirs(file_dir(kind), exist_ok=True)
                    with z.open(f"{kind}/{f}") as src, open(os.path.join(file_dir(kind), f), "wb") as dst:
                        shutil.copyfileobj(src, dst)
    prefs = info.get("prefs") or {}
    for k in carried_keys():
        if k in prefs:
            engine.set_preference(k, prefs[k])
        elif engine.preferences(k).get(k) is not None:
            engine.set_preference(k, remove=True)
    return backup


def adopt_default(view):
    """Make the default interface, as it is now, one's own: one's own saved as a package
    first (load does), then the default interface's settings set as one's own."""
    engine = view._engine
    prefs = {k: v for k in carried_keys() if (v := view.preferences(k).get(k)) is not None}
    tmp = os.path.join(backups_dir(), "adopting" + EXT)
    os.makedirs(backups_dir(), exist_ok=True)
    with zipfile.ZipFile(tmp, "w") as z:
        z.writestr("interface.json", json.dumps({"format": FORMAT, "version": VERSION, "name": TX.tr("the default interface as it was"),
                                                 "machine": socket.gethostname(), "prefs": prefs, "files": {}}))
    try:
        return load(engine, tmp)
    finally:
        os.remove(tmp)
