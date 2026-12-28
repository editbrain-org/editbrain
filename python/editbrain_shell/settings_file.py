"""Settings in a file: export them to carry to another machine (or leave on a server),
import them to have that machine set up the same way.

A settings file (.ebsettings, JSON) has two parts. The engine's (ExportSettings,
ImportSettings: docs/engine.md, Settings in a file) is its settings, the preferences it
reads and the render presets of one's own; which there are, which are this machine's own
and the section each is in are the engine's to say (GetSettingsTable). The shell's is
added to the same file here: its own preferences (keymaps, layouts with their toolbars,
colors, every panel's settings), the themes in ~/.config/editbrain/themes and one's own
icons in ~/.config/editbrain/icons. Of the shell's own, what belongs to one machine
never goes in (MACHINE), nor what the shell publishes for others to read (PUBLISHED).

Importing shows the sections the file holds, all ticked; the ticked ones replace this
machine's, the rest stay. The engine takes its part, keeping the settings as they were
in a backup file first (settings-backups beside the settings), to which the shell's
part as it was is added, so importing that puts them back. The shell's preferences are
set through the engine, so the shell follows at once: keys, layout, theme and sizes
change as they are imported.
"""

import base64
import json
import os

from PySide6 import QtWidgets

from . import actions as A
from . import icons as I
from . import settings as S
from . import theme as T
from editbrain import runtime
from editbrain import text as TX
from .actions import action

EXT = ".ebsettings"
# What of a file is the engine's: sent to it, the rest left here.
ENGINE_PARTS = ("format", "version", "made", "machine", "preferences", "engine", "render_presets")

# The shell's own Settings rows (area, title) that belong to this machine: never exported.
MACHINE = {  # not text
    ("General", "Panel folders"): "folders on this machine",
    ("Media and ingest", "Files dropped on a bin go into"): "a library on this machine",
}
# Preferences the shell publishes, made again at every start.
PUBLISHED = {k for k, why in S.NOT_SETTINGS.items() if why.startswith("published")}

# The sections the shell's own rows are in: (name, the rows in it as (area, title), or an
# area). Rows not named in one are in their area's section. The names and their order
# are the engine's (GetSettingsTable).
SECTIONS = [  # not text
    ("Keyboard", ["Keyboard"]),
    ("Layouts and toolbars", [("Appearance and scale", "Layout"), ("Appearance and scale", "Default layout"),
                              ("Appearance and scale", "Toolbars and buttons")]),
    ("Colors", [("Appearance and scale", "Theme"), "Interface colors"]),
    ("Interface size and text", [("Appearance and scale", "Interface size"), ("Appearance and scale", "Warn about a scaled desktop"),
                                 ("Appearance and scale", "Bins' text"), ("Appearance and scale", "Timeline's text"),
                                 ("Appearance and scale", "Help's text")]),
    ("Monitors", ["Appearance and scale"]),
    ("General", ["General"]),
    ("Editing", ["Editing"]),
    ("Timeline", ["Timeline"]),
    ("Media and ingest", ["Media and ingest"]),
    ("Playback", ["Playback", "Render cache"]),
    ("System analytics", ["System analytics"]),
    ("Sound", ["Sound"]),
    ("Plugins", ["Plugins"]),
    ("Color", ["Color"]),
    ("Output and render presets", ["Output"]),
    ("Generative AI", ["Generative AI"]),
    ("Icons", [("Appearance and scale", "Icons")]),
]
# Preferences no row shows: what was last used, offered again.
OTHER = "Choices remembered"  # not text


def section_of(s):
    """The section a Settings row is in."""
    for name, parts in SECTIONS:
        if (s.area, s.title) in parts:
            return name
    for name, parts in SECTIONS:
        if s.area in parts:
            return name
    return OTHER


def rows():
    """The Settings rows whose preferences a file holds: each not this machine's."""
    return [s for s in S.settings() if (s.area, s.title) not in MACHINE and s.keys]


def machine_keys():
    """Preferences only this machine's rows reach."""
    mine = {k for s in S.settings() if (s.area, s.title) in MACHINE for k in s.keys}
    return mine - {k for s in rows() for k in s.keys}


def left_out(e):
    """Preferences that are not the shell's to put in a file or take from one: the
    engine's (it carries its own), this machine's, and those published."""
    return PUBLISHED | machine_keys() | {p["key"] for p in e.settings_table()["preferences"]}


def backups_dir():
    base = os.environ.get("EDITBRAIN_CONFIG") or os.path.join(runtime.config_home(), "editbrain")
    return os.path.join(base, "settings-backups")


def add_own(ctx, data):
    """The shell's part as it is now, added to a file's contents."""
    leave = left_out(ctx.engine)
    data.setdefault("preferences", {}).update({k: v for k, v in ctx.engine.preferences().items() if k not in leave})
    themes = {}
    if os.path.isdir(T.themes_dir()):
        for f in sorted(os.listdir(T.themes_dir())):
            if f.endswith(".json"):
                with open(os.path.join(T.themes_dir(), f), encoding="utf-8") as fh:
                    themes[f[:-5]] = json.load(fh)
    icons = {}
    for path in I.mine().values():
        if not os.path.isfile(path):  # gone since the folder was read
            continue
        with open(path, "rb") as fh:
            raw = fh.read()
        name = os.path.basename(path)
        icons[name] = {"svg": raw.decode("utf-8", "replace")} if name.lower().endswith(".svg") else {"png": base64.b64encode(raw).decode()}
    data["themes"], data["icons"] = themes, icons
    return data


def gather(ctx):
    """This machine's settings as a file holds them: the engine's part, and the shell's."""
    return add_own(ctx, ctx.engine.export_settings()["data"])


def write(path, data):
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def read(path):
    """A file's contents; ValueError if it is not JSON. Whether it is a settings file this
    editbrain reads is the engine's to say (sections)."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as ex:
        raise ValueError(TX.tr("{file} is not a settings file: {problem}", file=os.path.basename(path), problem=ex)) from None


def engine_part(data):
    return {k: data[k] for k in ENGINE_PARTS if k in data} if isinstance(data, dict) else data


def sections(e, data, name=""):
    """{section: what of `data` it holds}: preference keys, engine settings, themes,
    presets, icons. Only sections holding something are given, in the order offered. The
    engine says its part (and refuses a file that is not one, or is a newer editbrain's);
    the shell's own preferences, the themes and the icons are added. `name`: what a
    refusal calls the file."""
    theirs = e.import_settings(data=engine_part(data), dry_run=True, name=name)["sections"]
    out = {name: {"preferences": list(p["preferences"]), "engine": list(p["engine"]), "themes": False, "render_presets": bool(p["render_presets"]), "icons": False}
           for name, p in theirs.items()}

    def part(name):
        return out.setdefault(name, {"preferences": [], "engine": [], "themes": False, "render_presets": False, "icons": False})

    by_key = {}
    for s in rows():
        for k in s.keys:
            by_key.setdefault(k, section_of(s))
    # As gather leaves them out: a file made by hand (or by another version) naming this
    # machine's own (the folders panels are loaded from) sets none.
    leave = left_out(e)
    for k in data.get("preferences", {}):
        if k not in leave:
            part(by_key.get(k, OTHER))["preferences"].append(k)
    if data.get("themes"):
        part("Colors")["themes"] = True  # not text
    if data.get("icons"):
        part("Icons")["icons"] = True  # not text
    order = e.settings_table()["sections"]
    return {n: out[n] for n in order if n in out}


def take(ctx, data, chosen, parts=None):
    """Put the sections `chosen` of `data` in place. The engine takes its part and keeps
    the settings as they were in a backup, to which the shell's part as it was is added;
    then the shell's: themes first (so a theme named is there), its preferences, its
    icons. {"backup": the backup's path, "problems": what could not be set, as
    [(what, why)]}."""
    e = ctx.engine
    parts = sections(e, data) if parts is None else parts
    leave = left_out(e)
    got = e.import_settings(data=engine_part(data), sections=list(chosen))
    write(got["backup"], add_own(ctx, read(got["backup"])))
    problems = [tuple(p) for p in got["problems"]]
    for name in chosen:
        if parts.get(name, {}).get("themes"):
            os.makedirs(T.themes_dir(), exist_ok=True)
            for theme, values in data["themes"].items():
                if "/" in theme or os.sep in theme or theme.startswith("."):
                    problems.append((TX.tr("theme {name}", name=theme), TX.tr("not a name a file can have")))
                    continue
                write(os.path.join(T.themes_dir(), f"{theme}.json"), values)
    for name in chosen:
        for k in parts.get(name, {}).get("preferences", []):
            if k in leave:  # the engine's: taken already
                continue
            try:
                e.set_preference(k, data["preferences"][k])
            except Exception as ex:  # noqa: BLE001
                problems.append((k, str(ex)))
    if "Icons" in chosen and parts.get("Icons", {}).get("icons"):
        # The file's icons replace this machine's own (they are in the backup); the
        # built-in ones are drawn for the rest. Read first: a file whose icons can't be
        # used takes none of this machine's away.
        from PySide6 import QtGui
        good = []
        for name, body in data["icons"].items():
            stem, ext = os.path.splitext(name)
            if "/" in name or os.sep in name or name.startswith(".") or ext.lower() not in I.KINDS:
                problems.append((TX.tr("icon {name}", name=name), TX.tr("not a name an icon file can have")))
                continue
            try:
                raw = body["svg"].encode() if "svg" in body else base64.b64decode(body["png"])
            except (KeyError, ValueError, TypeError) as ex:
                problems.append((TX.tr("icon {name}", name=name), TX.tr("not an icon the file can hold: {problem}", problem=ex)))
                continue
            if b"<svg" not in raw if ext.lower() == ".svg" else QtGui.QImage.fromData(raw).isNull():
                problems.append((TX.tr("icon {name}", name=name), TX.tr("not a picture")))
                continue
            good.append((name, raw))
        if good:
            for path in I.mine().values():
                os.remove(path)
            os.makedirs(I.icons_dir(), exist_ok=True)
            for name, raw in good:
                with open(os.path.join(I.icons_dir(), name), "wb") as fh:
                    fh.write(raw)
            ctx.shell.icons_changed()
    if "Colors" in chosen and parts.get("Colors", {}).get("themes"):
        ctx.shell.load_theme()  # a theme of the same name, its colors read again
    return {"backup": got["backup"], "problems": problems}


class ImportDialog(QtWidgets.QDialog):
    """The sections a settings file holds, each ticked: those ticked are imported."""

    def __init__(self, parent, path, data, parts):
        super().__init__(parent)
        self.setWindowTitle(TX.tr("Import settings"))
        lay = QtWidgets.QVBoxLayout(self)
        if data.get("machine"):
            head = QtWidgets.QLabel(TX.tr("<b>{file}</b><br>Made {made} on {machine}."
                                          "<br>The ticked settings replace this machine's; the rest stay as they are. "
                                          "This machine's own (its folders, drives, screen and sound timing) are never in a settings file.",
                                          file=os.path.basename(path), made=data.get("made", "?"), machine=data["machine"]))
        else:
            head = QtWidgets.QLabel(TX.tr("<b>{file}</b><br>Made {made} on a machine."
                                          "<br>The ticked settings replace this machine's; the rest stay as they are. "
                                          "This machine's own (its folders, drives, screen and sound timing) are never in a settings file.",
                                          file=os.path.basename(path), made=data.get("made", "?")))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.ticks = {}
        for name, part in parts.items():
            n = len(part["preferences"]) + len(part["engine"]) + bool(part["themes"]) + bool(part["render_presets"]) + bool(part["icons"])
            t = QtWidgets.QCheckBox(f"{name} ({n})")
            t.setChecked(True)
            self.ticks[name] = t
            lay.addWidget(t)
        lay.addWidget(QtWidgets.QLabel(TX.tr("Your settings now are saved in a backup first.")))
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = box.addButton(TX.tr("Import"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.clicked.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def chosen(self):
        return [n for n, t in self.ticks.items() if t.isChecked()]


def parent_of(ctx):
    return QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0]


@action("settings.export", "Export settings…")
def export_settings(ctx, path=None):
    """Save this machine's settings into a file to take to another (or leave on a
    server): keymaps, layouts and their toolbars, colors and themes, sizes, every
    setting and render preset of your own; not this machine's folders, drives or timing.
    path: the file (else asked)."""
    if path is None:
        start = os.path.join(os.path.expanduser("~"), f"editbrain settings{EXT}")
        from . import choosers as CH
        path = CH.file(ctx, TX.tr("Export settings"), start, TX.tr("editbrain settings (*{EXT})", EXT=EXT), save=True, over=parent_of(ctx))
        if not path:
            return None
        if not path.endswith(EXT):
            path += EXT
    write(path, gather(ctx))
    ctx.shell.say(TX.tr("Settings exported to {path}", path=path))
    return path


@action("settings.import", "Import settings…")
def import_settings(ctx, path=None, only=None):
    """Use the settings in a file exported from editbrain: the sections ticked replace
    this machine's (only: their names, else asked), the rest stay. The settings as
    they were go into a backup file first; import it to go back. path: the file (else
    asked)."""
    if path is None:
        from . import choosers as CH
        path = CH.file(ctx, TX.tr("Import settings"), os.path.expanduser("~"), TX.tr("editbrain settings (*{EXT});;All files (*)", EXT=EXT), over=parent_of(ctx))
        if not path:
            return None
    data = read(path)
    parts = sections(ctx.engine, data, os.path.basename(path))
    if only is None:
        d = ImportDialog(parent_of(ctx), path, data, parts)
        if not d.exec():
            return None
        only = d.chosen()
    unknown = [n for n in only if n not in parts]
    if unknown:
        raise ValueError(TX.tr("the file has no {unknown}: it has {parts}", unknown=", ".join(unknown), parts=", ".join(parts)))
    if not only:
        return None
    got = take(A.Context(ctx.shell, None), data, only, parts)
    if got["problems"]:
        text = TX.tr("Settings imported ({sections}); the ones before are in {backup}. Not set: {problems}", sections=", ".join(only), backup=got["backup"],
                     problems="; ".join(f"{w} ({why})" for w, why in got["problems"]))
    else:
        text = TX.tr("Settings imported ({sections}); the ones before are in {backup}", sections=", ".join(only), backup=got["backup"])
    ctx.shell.say(text)
    return got
