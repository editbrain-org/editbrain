"""The Settings window (Ctrl+,): every setting in one place, by area, searchable.

Each setting is a row here (settings()): what it is called, what it does, and a control
that changes it at once. Behind each is a preference (SetPreference, kept on this
machine) or an engine command, so every one is also a command for scripts; a row's
tooltip says which. The window follows changes made anywhere else (a script, a key, a
menu) as they come on the state stream.

A new setting gets a row here in the same commit: settings_check fails on a preference
the shell reads or writes, or a field of the engine's settings, that no row reaches
(NOT_SETTINGS lists those that are not settings, and why).
"""

import os
import sys
import time
from dataclasses import dataclass, field

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime
from editbrain import text as TX

from . import actions as A
from . import colours as CO
from . import words as W
from .actions import action
from editbrain_shell.overflow import FlowLayout

# Every area a Setting names is listed here (Render cache and System analytics were missing,
# showing only through Find).
AREAS = [TX.tr_later("General"), TX.tr_later("Project"), TX.tr_later("Editing"), TX.tr_later("Timeline"), TX.tr_later("Media and ingest"), TX.tr_later("Playback"), TX.tr_later("Render cache"), TX.tr_later("Sound"), TX.tr_later("Plugins"), TX.tr_later("Color"), TX.tr_later("Output"), TX.tr_later("System analytics"),
         TX.tr_later("Generative AI"), TX.tr_later("Keyboard"), TX.tr_later("Appearance and scale"), TX.tr_later("Interface colors")]
SAMPLES_PER_MS = 48


def _keys_summary(ctx):
    from . import actions as A
    n = sum(len(keys) for keys in getattr(ctx.shell, "changes", {}).values())
    preset = TX.tr(A.PRESET_TITLES[A.BASE])
    return TX.trn("{preset}, {n} key changed", "{preset}, {n} keys changed", n, preset=preset) if n else preset


def _assistant_models(ctx):
    """Every service's models as last listed by the service, and the one chosen."""
    from editbrain_ai import services as SV
    out = [(mid, f"{SV.SERVICES[s]['name']} · {name}") for s in SV.SERVICES for mid, name in SV.offered(s)]
    try:
        chosen = ctx.engine.preferences(SV.MODEL_PREFERENCE).get(SV.MODEL_PREFERENCE) if ctx is not None else None
        if chosen and chosen not in [m for m, _ in out]:
            out.append((chosen, f"{SV.SERVICES[SV.service_of(chosen)]['name']} · {SV.model_name(chosen)}"))
    except Exception:  # noqa: BLE001
        pass
    return out


def _languages(ctx):
    """The languages there are; the test language too, while it is the one chosen."""
    chosen = ctx.engine.preferences("language").get("language") if ctx is not None else None
    return TX.languages() + ([(TX.TEST, TX.TEST_NAME)] if chosen == TX.TEST else [])


@dataclass
class Setting:
    area: str
    title: str
    help: object  # a text, or a function giving it in the language (one made with a value in it)
    control: str  # "toggle", "choice", "number", "text", "folder", "folders", "paths", "guides", "buttons", "colours", "storage", "location_proxies", "speakers"
    keys: tuple = ()  # the preferences it reaches
    engine: tuple = ()  # the engine settings it reaches (crates/engine/src/settings.rs)
    script: str = ""  # how a script sets it
    default: object = None
    choices: object = ()  # [(value, label)], or a function of ctx giving them
    on_text: str = "On"
    lo: float = 0
    hi: float = 100
    step: float = 1
    unit: str = ""
    get: object = None  # ctx -> value; else the preference keys[0], or default
    put: object = None  # (ctx, value); else SetPreference keys[0]
    buttons: tuple = ()  # (label, action name or function of ctx)
    summary: object = None  # ctx -> text shown beside buttons; on another row, a dim line under its help
    subtitle: str = ""  # what it covers, in a few words, under its name
    enabled: object = None  # ctx -> whether it can be changed here (what it turns on is there)
    words: str = field(default="", repr=False)  # extra words search finds it by
    vendor: str = ""  # a "key" row's service (editbrain_gen/services.py)
    title_as: object = None  # a function giving the title in the language, where it has a value in it

    def value(self, ctx):
        if self.get is not None:
            return self.get(ctx)
        if not self.keys:  # buttons alone: nothing to show
            return None
        k = self.keys[0]
        v = ctx.engine.preferences(k).get(k)
        return self.default if v is None else v

    def set(self, ctx, v):
        if self.put is not None:
            self.put(ctx, v)
        else:
            ctx.engine.set_preference(self.keys[0], v)

    def title_shown(self):
        """Its title in the language (the title itself is its name in a settings file)."""
        return TX.shown(self.title_as or self.title)

    def help_shown(self):
        return TX.shown(self.help)

    def options(self, ctx):
        # A function gives its labels in the language; a list written here is marked.
        return self.choices(ctx) if callable(self.choices) else [(v, TX.tr(label)) for v, label in self.choices]

    def text(self):
        """What Find looks through: as shown, and the English a script or a note may name."""
        said = [TX.tr(self.area), self.title_shown(), self.help_shown()]
        return " ".join([self.area, self.title, *said, self.script, self.words, *self.keys, *self.engine]).lower()


# The languages the transcriber can be told (whisper's codes), English first; "auto" for
# whisper to guess (Settings ▸ Media and ingest ▸ Transcription language).
TRANSCRIBE_LANGUAGES = [("en", TX.tr_later("English")), ("auto", TX.tr_later("Guess from each clip")), ("ar", TX.tr_later("Arabic")), ("zh", TX.tr_later("Chinese")), ("cs", TX.tr_later("Czech")),
                        ("da", TX.tr_later("Danish")), ("nl", TX.tr_later("Dutch")), ("fi", TX.tr_later("Finnish")), ("fr", TX.tr_later("French")), ("de", TX.tr_later("German")), ("el", TX.tr_later("Greek")),
                        ("he", TX.tr_later("Hebrew")), ("hi", TX.tr_later("Hindi")), ("it", TX.tr_later("Italian")), ("ja", TX.tr_later("Japanese")), ("ko", TX.tr_later("Korean")), ("no", TX.tr_later("Norwegian")),
                        ("pl", TX.tr_later("Polish")), ("pt", TX.tr_later("Portuguese")), ("ru", TX.tr_later("Russian")), ("es", TX.tr_later("Spanish")), ("sv", TX.tr_later("Swedish")), ("tr", TX.tr_later("Turkish")),
                        ("uk", TX.tr_later("Ukrainian"))]


def _modern():
    from .shells import modern
    return modern


def _faces_workers(ctx):
    """Faces: files at once, as set; unset, the engine's own count for this machine."""
    v = ctx.engine.preferences("faces.workers").get("faces.workers")
    return v if v is not None else ctx.engine.status().faces.workers


def _segment_home():
    import os
    return os.environ.get("EDITBRAIN_SEGMENT") or os.path.join(runtime.data_home(), "editbrain", "segment")


def _segment_summary(ctx):
    """Which automatic mask models are set up here."""
    import os
    home = _segment_home()
    if not os.path.exists(runtime.venv_python(os.path.join(home, "venv"))):
        return TX.trc("automatic masks", "Not set up")
    have = [name for name, f in ((TX.tr("Small"), "sam2.1_hiera_small.pt"), (TX.tr("Base plus"), "sam2.1_hiera_base_plus.pt")) if os.path.exists(os.path.join(home, "models", f))]
    return ", ".join(have) if have else TX.tr("Set up, no models")


def _segment_install(ctx):
    """How to set automatic masks up (a download of about 3.5 GB, so it is asked for in a terminal)."""
    from PySide6 import QtGui
    text = TX.tr("Automatic masks need PyTorch and SAM 2.1's two models, about 3.5 GB, downloaded once into {folder}.\n\n"
                 "In a terminal, in editbrain's folder, run scripts/segment_setup.sh, then open Settings again.", folder=_segment_home())
    if ctx.ask(text, {"copy": TX.tr("Copy the command")}) == "copy":
        QtGui.QGuiApplication.clipboard().setText("scripts/segment_setup.sh")
        ctx.say(TX.tr("Copied: {command}", command="scripts/segment_setup.sh"))


def _idle(f, default):
    """A part of the open project's idle release, from status: `default` with none open."""
    return lambda s: f(s.idle_release) if s.HasField("idle_release") else default


def _not_mine(ctx):
    """Whether bins someone else made are hidden from this user (off with no project)."""
    try:
        return bool(ctx.engine.bin_view().get("not_mine"))
    except Exception:  # noqa: BLE001
        return False


def _put_location_proxies(ctx, v):
    """One location's change from the row: (name, mode, None), (name, None, ingest) or
    (name, "measure", None). (A settings file's table is the engine's to bring in:
    ImportSettings.)"""
    e = ctx.engine
    name, mode, ingest = v[:3]
    return e.measure_location(name) if mode == "measure" else e.set_location_proxy(name, mode, ingest)


def _character_rule(ctx):
    """The open project's rule for who is a character ({} with no project open)."""
    try:
        return ctx.engine.characters().get("rule") or {}
    except Exception:  # noqa: BLE001
        return {}


def _character_rule_said(ctx):
    """What the rule comes to in the open project now, and how many it keeps."""
    try:
        got = ctx.engine.characters()
    except Exception:  # noqa: BLE001
        return TX.tr("No project is open.")
    from .characters import rule_words
    n, few = len(got["characters"]), got.get("occasional", 0)
    if not (got.get("rule") or {}).get("most"):
        return TX.tr("No faces found in this project yet (the Characters panel: Find faces).")
    return TX.tr("{rule} {characters}, {faces}.", rule=rule_words(got.get("rule")), characters=TX.trn("{n} character", "{n} characters", n),
                 faces=TX.trn("{n} occasional face", "{n} occasional faces", few))


def _owner(ctx):
    """The open project's owner's name ("" with none, or no project open)."""
    try:
        return (ctx.engine.people().get("owner") or {}).get("name") or ""
    except Exception:  # noqa: BLE001
        return ""


SLATE_STYLES = [("us", TX.tr_later("US: 36A-2 is scene 36, setup A, take 2")), ("uk", TX.tr_later("UK: 2A_4_1 is scene 2A, slate 4, take 1"))]
SLATE_STARTER = "{scene}_{slate}_{take}"  # the pattern "Its own pattern" starts from


def _slates(ctx):
    """The open project's own slates: {"style", "pattern"}, {} when it goes by the machine's."""
    try:
        p = ctx.engine.project(header=True)
        return (p.get("props") or {}).get("editbrain.slates") or {} if p.get("open") else {}
    except Exception:  # noqa: BLE001
        return {}


def _put_slates(ctx, style=None, pattern=None):
    if not ctx.engine.project(header=True).get("open"):
        raise RuntimeError(TX.tr("open the project first: this is the project's own setting"))
    now = _slates(ctx)
    style = now.get("style", "") if style is None else style
    if pattern is None:
        pattern = now.get("pattern") or SLATE_STARTER
    ctx.engine.set_slates(style, pattern if style == "pattern" else "")


def _color_management(ctx):
    """The open project's color management ("off" with no project open)."""
    try:
        return ctx.engine.color_management()["mode"]
    except Exception:  # noqa: BLE001
        return "off"


def _put_color_management(ctx, mode):
    """Turn ACES on (asked first: it changes how the whole project looks) or off."""
    if mode == _color_management(ctx):
        return
    if mode == "aces":
        text = TX.tr("Work in ACES in this project, for everyone in it?\n\n"
                "Every sequence is composited in ACEScct and shown through the ACES output transform. "
                "Corrections already made will look different, since the same controls now act on different numbers. "
                "Dissolves and blends are worked out as scene light. Timeline renders are made again, and sub-masters show out of date. "
                "Clips set to a camera LUT stay so, with the highlights their LUT clips gone: Clip ▸ Input color ▸ Camera LUTs back to Automatic… lists them.\n\n"
                "Nothing in a sequence is rewritten: turning it off, or Undo, gives back what was there.")
        if ctx.ask(text, {"aces": TX.tr("Work in ACES")}) != "aces":
            return
    ctx.engine.set_color_management(mode)


def _put_media_location(ctx, kv):
    """A location set or removed; one that is read-only stays so when its folder moves.
    A new one the engine made read-only (a network share with no library in it) is said."""
    name, path = kv
    st = ctx.engine.status()
    if path and name not in st.media_locations:
        ctx.engine.set_media_location(name, path, read_only=None)
        if name in set(ctx.engine.status().read_only_locations):
            ctx.say(TX.tr("{name} is on a network share: added read-only. Untick Read-only to keep libraries there.", name=name))
        return
    ctx.engine.set_media_location(name, path, read_only=bool(path) and name in set(st.read_only_locations))


LUT_FILE = "\0file"  # the Viewing LUT list's "Choose a LUT file…"


def _viewing(ctx):
    """What the open project says of its viewing LUT ({} with no project open)."""
    try:
        return ctx.engine.color_management().get("viewing_lut") or {}
    except Exception:  # noqa: BLE001
        return {}


def _viewing_choices(ctx):
    v = _viewing(ctx)
    names = list(v.get("luts") or [])
    if v.get("name") and v["name"] not in names:
        names.append(v["name"])
    return [("", TX.trc("no viewing LUT", "None"))] + [(n, n) for n in names] + [(LUT_FILE, TX.tr("Choose a LUT file…"))]


def _put_viewing_lut(ctx, name):
    """The project's viewing LUT: one in its library, none, or a file copied in (asked
    what picture it was made for)."""
    if name == LUT_FILE:
        from . import choosers as CH
        from . import correction as COR
        path = CH.file(ctx, TX.tr("A viewing LUT"), None, TX.tr("LUTs (*.cube *.3dl)"), over=QtWidgets.QApplication.activeWindow())
        if not path:
            return
        made_for = COR.ask_made_for(ctx, os.path.basename(path), what=TX.tr("viewing LUT"))
        if made_for is None:
            return
        ctx.engine.import_lut(path, takes=made_for, gives="rec709", viewing=True)
        return
    ctx.engine.set_viewing_lut(name or "")


def _bug_notes_stay(ctx):
    """Whether the open project keeps its bug notes on the machine (False with none open)."""
    from . import bug_send
    return bug_send.stays(ctx.shell)


def _put_bug_notes_stay(ctx, on):
    from . import bug_send
    p = ctx.engine.project(header=True)
    if not p.get("open"):
        raise RuntimeError(TX.tr("open the project first: this is the project's own setting"))
    if on:
        ctx.engine.set_property(p["id"], bug_send.STAY, True)
    else:
        ctx.engine.set_property(p["id"], bug_send.STAY, remove=True)


def _version_up(ctx):
    """Whether the open project versions up its sequences (False with none open)."""
    try:
        return bool((ctx.engine.version_up().get("version_up") or {}).get("on"))
    except Exception:  # noqa: BLE001
        return False


def _put_version_up(ctx, on):
    ctx.engine.set_version_up(bool(on))


def _put_owner(ctx, name):
    """The open project handed to `name`: by its owner (asked first: it can't be taken
    back without the password), by anyone while it has none, or with the production's
    password."""
    name = (name or "").strip()
    if not name:
        raise ValueError(TX.tr("an owner is a person's name"))
    d = ctx.engine.people()
    owner, you = (d.get("owner") or {}).get("name"), d.get("you")
    if name == owner:
        return
    password = ""
    if owner and owner != you:
        password = ctx.shell.type_in(TX.tr("Owner"), TX.tr("{owner} owns this project. To hand it to {name} without them, type the production's password:", owner=owner, name=name), password=True)
        if password is None:
            return
    elif owner and ctx.shell.ask(TX.tr("Make {name} this project's owner? Only {name}, or someone with the production's password, can then delete its media or hand it on.", name=name),
                                 {"yes": TX.tr("Make owner")}) != "yes":
        return
    ctx.engine.set_project_owner(name, password=password)
    ctx.shell.say(TX.tr("{name} owns the project now", name=name))


def _set_idle(ctx, on=None, minutes=None):
    st = ctx.engine.status()
    if not st.HasField("idle_release"):
        raise RuntimeError(TX.tr("open a project first: idle release is kept in it"))
    ir = st.idle_release
    ctx.engine.set_idle_release(ir.on if on is None else bool(on), ir.minutes if minutes is None else minutes)


class PreferencesRead:
    """The engine, its preferences read once: `preferences(prefix)` answered from that
    read, everything else passed through (Settings shows every row's value from it)."""

    def __init__(self, engine):
        self._engine = engine
        self._all = engine.preferences()  # all of them

    def preferences(self, prefix=""):
        return {k: v for k, v in self._all.items() if k.startswith(prefix)}

    def __getattr__(self, name):
        return getattr(self._engine, name)


def pref(key, sub, default):
    """A row for one part of a preference holding an object."""
    def get(ctx):
        return (ctx.engine.preferences(key).get(key) or {}).get(sub, default)

    def put(ctx, v):
        kept = dict(ctx.engine.preferences(key).get(key) or {})
        kept[sub] = v
        ctx.engine.set_preference(key, kept)
    return get, put


def text_size(kind):
    def get(ctx):
        return (ctx.engine.preferences("shell.text_size").get("shell.text_size") or {}).get(kind, 100)

    def put(ctx, v):
        kept = dict(ctx.engine.preferences("shell.text_size").get("shell.text_size") or {})
        kept.pop(kind, None)
        if v != 100:
            kept[kind] = v
        ctx.engine.set_preference("shell.text_size", kept)
    return get, put


def interface_size(ctx):
    """The "shell.scale" preference, else the size the shell starts at without one: 100,
    or the desktop's own on XWayland (shell.desktop_scale)."""
    from .shell import desktop_scale
    v = ctx.engine.preferences("shell.scale").get("shell.scale")
    return desktop_scale() if v is None else v


def themes(ctx):
    from . import theme as T
    names = sorted(f[:-5] for f in os.listdir(T.themes_dir()) if f.endswith(".json")) if os.path.isdir(T.themes_dir()) else []
    return [("dark", TX.tr("Dark (built in)"))] + [(n, n) for n in names if n != "dark"]


def libraries(ctx):
    rows = [("", TX.tr("The project's own"))]
    for lib in ctx.engine.libraries():
        name = (lib.get("project") or {}).get("name") or os.path.basename(lib["path"].rstrip("/")) or lib["path"]
        rows.append((lib["id"], f"{name} ({lib['path']})"))
    return rows


def caps_text(ctx):
    return ", ".join(f"{c.min_height}:{c.pictures_per_second}" for c in ctx.status().shuttle_caps)


def put_caps(ctx, text):
    caps = {}
    for part in filter(None, (p.strip() for p in text.replace(";", ",").split(","))):
        h, _, n = part.partition(":")
        if not (h.strip().isdigit() and n.strip().isdigit()):
            raise ValueError(TX.tr("{part}: a cap is height:pictures a second, as 2160:12", part=repr(part)))
        caps[int(h)] = int(n)
    ctx.engine.set_shuttle(caps=caps, save_as_default=True)


def guides(role):
    from . import titles as TI

    def get(ctx):
        return TI.guides_of(ctx, role)

    def put(ctx, g):
        A.run(ctx, {"action": "monitor.guides", "args": dict(monitor=role, **g)})
    return get, put


def waveform():
    """The source monitor's waveform: (its parts, set some)."""
    from . import waves as WV

    def put(ctx, **parts):
        A.run(ctx, {"action": "monitor.waveform", "args": parts})
    return WV.waveform_of, put


def _waves():
    from . import waves as WV
    return WV


def zoom_summary(ctx):
    p = ctx.engine.preferences("timeline.zoom_presets").get("timeline.zoom_presets") or {}
    f = 705_600_000
    return "medium {:g} s, close {:g} s".format(p.get("medium", 30 * f) / f, p.get("close", 2 * f) / f)


def _sett():
    from . import transitions as TR
    from .actions import MATCH_CHOICES, UNMARKED_CHOICES, UNPATCHED_CHOICES
    from .shell import SCALES
    from .panels import TEXT_SIZES

    bmap_get, bmap_put = {}, {}
    for sub, default in (("on", False), ("corner", "br"), ("width", 200)):
        bmap_get[sub], bmap_put[sub] = pref("bin.map", sub, default)
    tget, tput = {}, {}
    for sub in TR.PARTS:
        # Shown as the engine has it: the preference over its own defaults.
        tget[sub], tput[sub] = (lambda ctx, sub=sub: ctx.engine.transition_defaults()[sub]), pref(TR.DEFAULTS, sub, None)[1]
    cget, cput = {}, {}
    for sub in ("source", "record"):
        cget[sub], cput[sub] = pref(A.TIMELINE_COLUMNS, sub, A.USUAL_COLUMNS[sub])
    lengths = lambda rows: [(v, label) for label, v in rows]  # noqa: E731
    sizes = [(s, f"{s}%") for s in TEXT_SIZES]
    def st(f):  # a value from the engine's status: shown again as status changes
        g = lambda ctx: f(ctx.status())  # noqa: E731
        g.from_status = True
        return g
    return [
        # General
        Setting(TX.tr_later("General"), TX.tr_later("Open the last project at start"), TX.tr_later("On: editbrain starts in the project you had open last. Off: before the editor comes up, a window lists your projects (the recent ones first) to choose the one to open. That window also shows whenever the last project is gone or won't open."),
                "toggle", keys=("shell.startup",), default=True, script="shell.startup last|projects",
                get=lambda ctx: (ctx.engine.preferences("shell.startup").get("shell.startup") or "last") == "last",
                put=lambda ctx, v: ctx.engine.set_preference("shell.startup", "last" if v else "projects"), words="startup start open last project list choose"),
        Setting(TX.tr_later("General"), TX.tr_later("Language"), TX.tr_later("The language editbrain's own text is in: its menus, buttons and messages. It changes the next time editbrain starts. "
                "A text a language has no translation for yet shows in English."),
                "choice", keys=("language",), default=TX.ENGLISH, script="SetPreference language en|<a catalog's code>",
                choices=_languages, words="language translate translation locale english"),
        Setting(TX.tr_later("General"), TX.tr_later("Check for updates at start"), TX.tr_later("On: as editbrain starts it asks editbrain.org whether a newer editbrain is out, and says so only when one is: "
                "asked the first time, with its release page to open, and in the status bar after that. The request sends nothing about this machine, and nothing is "
                "downloaded or installed. Off: the website is asked only when you choose Help ▸ Check for updates…."),
                "toggle", keys=("shell.update_check",), default=True, script="SetPreference shell.update_check true|false", words="update updates new version release newer startup start website online"),
        Setting(TX.tr_later("General"), TX.tr_later("Your name"), TX.tr_later("Who you are, as a project's People list and its lock say it to others (\"open on edit1 (Sam)\"). First your full name as this computer has it."),
                "text", script="SetUserName name", get=st(lambda s: s.user), put=lambda ctx, v: ctx.engine.set_user_name(v), words="user person people lock"),
        Setting(TX.tr_later("General"), TX.tr_later("Slates by default"), TX.tr_later("How clip names are read as slates in a project that has not set its own (Project ▸ Slates). "
                "US: 36A-2 is scene 36, setup A, take 2. UK: 2A_4_1 is scene 2A, slate 4, take 1."),
                "choice", keys=("slates.default",), default="us", choices=SLATE_STYLES, script="SetPreference slates.default",
                words="slate slates scene setup take name naming uk us american british default"),
        Setting(TX.tr_later("General"), TX.tr_later("Project folders"), TX.tr_later("Named folders projects are kept in on this machine. The Projects and libraries window lists the projects in them."),
                "folders", engine=("project_folders", "recent_projects"), script="SetProjectFolder name path",
                get=lambda ctx: ctx.engine.projects()["folders"], put=lambda ctx, kv: ctx.engine.set_project_folder(*kv)),
        Setting(TX.tr_later("General"), TX.tr_later("Panel folders"), TX.tr_later("Folders of panel files of your own, beside ~/.config/editbrain/panels. A file saved there is used at once."),
                "paths", keys=("shell.panel_paths",), default=[]),
        # Project: kept in the open project, the same for everyone working in it.
        Setting(TX.tr_later("Project"), TX.tr_later("Give up locks when idle"), TX.tr_later("Sharing: when nobody has touched editbrain on a machine for the time below, it lets go of the bins and sequences it holds, "
                "so others can have them. They stay open there, and the next change takes each back if it's still free. A project setting, the same for everyone "
                "working in it (anyone may change it for now, and everyone is told who did)."),
                "toggle", script="SetIdleRelease on minutes", get=st(_idle(lambda ir: ir.on, True)), put=lambda ctx, v: _set_idle(ctx, on=v),
                words="sharing lock locks idle release project"),
        Setting(TX.tr_later("Project"), TX.tr_later("Give up locks after"), TX.tr_later("Sharing: how long a machine is left untouched before it lets go of what it holds."),
                "number", script="SetIdleRelease on minutes", lo=1, hi=1440, unit=TX.tr_later("minutes"), get=st(_idle(lambda ir: ir.minutes, 30)),
                put=lambda ctx, v: _set_idle(ctx, minutes=int(v)), words="sharing lock locks idle release project"),
        Setting(TX.tr_later("Project"), TX.tr_later("Version up a sequence when it is first changed"), TX.tr_later("For the open project: a sequence that is there when this is turned on, changed for the "
                "first time after, is given its next version's name in that same step (Reel 5 v12 becomes Reel 5 v13; a name with no number gets v2), so what "
                "was there before is never written over when the project is brought back. A sequence made after, and one versioned up already, is left "
                "alone. A travel copy (Copy project and media…) has it on."),
                "toggle", script="SetVersionUp on", get=_version_up, put=_put_version_up, words="version up travel copy sequence original rename bring back"),
        Setting(TX.tr_later("Project"), TX.tr_later("Keep bug notes on this machine"), TX.tr_later("For the open project, on every machine that opens it: a bug note made in it (Help ▸ Note a bug…) "
                "can be saved as a file but not sent from editbrain, to editbrain.org or as a GitHub issue. A cleaned note names no clip, bin or folder, "
                "but what is typed in it, and the picture if it is sent, are the production's to keep."),
                "toggle", script="SetProperty editbrain.bug_notes_stay", get=_bug_notes_stay, put=_put_bug_notes_stay, on_text=TX.tr_later("Not sent from editbrain"),
                words="bug note send report relay github issue private confidential production"),
        Setting(TX.tr_later("Project"), TX.tr_later("Owner"), TX.tr_later("Who owns the open project: whoever made it, until they hand it on. Only its owner, or someone with the production's password "
                "(AI on your terms), deletes its media. Type a name to hand it on: its owner is asked first, anyone else needs the password, "
                "and a project with no owner takes the first name given."),
                "text", script="SetProjectOwner owner path password", get=_owner, put=_put_owner, words="owner owns delete media hand password project sharing"),
        Setting(TX.tr_later("Project"), TX.tr_later("Slates"), TX.tr_later("How the open project's clip names are read as slates, for the Page's setups, scenes, performances and the sync map. "
                "US: the setup is the scene and a letter. UK: slates are numbered on their own, each slate a column on the Page. Its own pattern: as the "
                "next setting says. A project setting, the same for everyone working in it; until it is set the project goes by this machine's default "
                "(General ▸ Slates by default). What follows a slate in brackets, as in 2A_4_1 (synced), is never read."),
                "choice", script="SetSlates style pattern", choices=[("", TX.tr_later("This machine's default")), *SLATE_STYLES, ("pattern", TX.tr_later("Its own pattern"))],
                get=lambda ctx: _slates(ctx).get("style", ""), put=lambda ctx, v: _put_slates(ctx, style=v),
                words="slate slates scene setup take name naming uk us american british pattern page"),
        Setting(TX.tr_later("Project"), TX.tr_later("Slate pattern"), TX.tr_later("The project's own way of naming takes, for Slates set to Its own pattern. Write the name as it is, with {scene}, "
                "{setup} (a setup's letters), {slate} (a slate's number) and {take} where they come, and {any} for a part to pass over: "
                "{scene}_{slate}_{take} reads 2A_4_1, S{scene} T{take} reads S12 T3, {any}-{scene}{setup}-{take} reads KF-36A-2. It needs {take}, and "
                "{scene} or {slate}. A name it doesn't fit is read the US way."),
                "text", script="SetSlates style pattern", get=lambda ctx: _slates(ctx).get("pattern", ""), put=lambda ctx, v: _put_slates(ctx, style="pattern", pattern=v),
                enabled=lambda ctx: _slates(ctx).get("style") == "pattern", words="slate slates pattern scene setup take name naming"),
        Setting(TX.tr_later("Project"), TX.tr_later("Color management"), TX.tr_later("Off: each sequence is composited in its own color (Rec. 709, or Rec. 2100 for HDR). ACES: every sequence of the project "
                "is composited in ACEScct, each picture taken there from what it was recorded as, and shown, saved as pictures and rendered through the ACES output transform. "
                "A project setting, the same for everyone working in it. Nothing in a sequence is rewritten, so turning it off gives back what was there."),
                "choice", script="SetColorManagement mode", choices=[("off", TX.tr_later("Off")), ("aces", TX.tr_later("ACES"))], get=_color_management, put=_put_color_management,
                words="aces acescct color colour management working space odt rrt output transform project"),
        Setting(TX.tr_later("Project"), TX.tr_later("Viewing LUT"), TX.tr_later("A LUT the monitors show every sequence through, and nothing else does: not renders, sub-masters, exported frames "
                "or the scopes. Kept in the project's own library, the same for everyone working in it. One made for Rec. 709 comes after an ACES project's "
                "output transform; one made for ACEScct takes its place."),
                "choice", script="SetViewingLut name", choices=_viewing_choices, get=lambda ctx: _viewing(ctx).get("name") or "", put=_put_viewing_lut,
                words="viewing lut show look monitor display color colour management aces"),
        Setting(TX.tr_later("Project"), TX.tr_later("Show through the viewing LUT"), TX.tr_later("Off: this machine's monitors show the picture without the project's viewing LUT, which stays set."),
                "toggle", keys=("color.viewing_lut_off",), script="SetPreference color.viewing_lut_off",
                get=lambda ctx: not ctx.engine.preferences("color.viewing_lut_off").get("color.viewing_lut_off"),
                put=lambda ctx, v: ctx.engine.set_preference("color.viewing_lut_off", remove=True) if v else ctx.engine.set_preference("color.viewing_lut_off", True),
                words="viewing lut show look monitor display on off"),
        Setting(TX.tr_later("Project"), TX.tr_later("A character is seen at least"), TX.tr_later("Who is a character, and who an occasional face (a bit player, an extra, crew caught in a shot). "
                "A character's face is found at least this often, as a percentage of how often the most seen person's is: at 5%, with the lead seen 3,000 times, "
                "someone seen fewer than 150 times is an occasional face. They must also be in enough takes (the next setting). "
                "An occasional face is left out of the Characters panel, of how many are in a shot (a two-shot stays a two-shot when crew walk through), "
                "of on and off camera and of every search; none is deleted, and Show occasional faces in the Characters panel lists them. "
                "Whatever the rule says, someone you name is a character, and so is anyone you mark one; someone marked Not a character is not. "
                "A project setting, the same for everyone working in it."),
                "number", script="SetCharacter rule_share", lo=0, hi=100, step=1, unit=TX.tr_later("%"), get=lambda ctx: _character_rule(ctx).get("share", 5),
                put=lambda ctx, v: ctx.engine.set_character_rule(share=float(v)), summary=_character_rule_said,
                words="characters cast bit player extra crew occasional face threshold rule people faces"),
        Setting(TX.tr_later("Project"), TX.tr_later("A character is in at least"), TX.tr_later("The other half of the rule above: a character's face is found in at least this many takes. "
                "The takes are counted once twice this many have been read for faces: in a project just begun, how often someone is seen decides alone. A project setting, the same for everyone working in it."),
                "number", script="SetCharacter rule_takes", lo=1, hi=1000, step=1, unit=TX.tr_later("takes"), get=lambda ctx: _character_rule(ctx).get("takes", 5),
                put=lambda ctx, v: ctx.engine.set_character_rule(takes=int(v)), summary=_character_rule_said,
                words="characters cast bit player extra crew occasional face threshold rule people faces takes"),
        Setting(TX.tr_later("Project"), TX.tr_later("Hide bins I didn't make"), TX.tr_later("Your view of the project's bins: bins someone else made are left out (Bin ▸ View ▸ Show all bins shows them). "
                "Kept in the project under your name, so it follows you to every machine. Bins from before bins recorded who made them are everyone's."),
                "toggle", script="SetBinView not_mine", get=_not_mine,
                put=lambda ctx, v: ctx.engine.set_bin_view(not_mine=bool(v)), words="bins hide hidden filter view mine others sharing"),
        # Editing
        Setting(TX.tr_later("Editing"), TX.tr_later("Sync rules"), TX.tr_later("Edits keep picture and sound in sync by the engine's rules (sync locks, sync points)."),
                "toggle", engine=("sync_rules",), script="SetSyncRules enabled save_as_default",
                get=st(lambda s: s.sync_rules), put=lambda ctx, v: ctx.engine.set_sync_rules(v, save_as_default=True)),
        Setting(TX.tr_later("Editing"), TX.tr_later("First clip of another format"), TX.tr_later("The first clip cut into an empty sequence whose size or rate differs."),
                "choice", keys=("shell.match_first_clip",), default="ask", choices=list(MATCH_CHOICES.items())),
        Setting(TX.tr_later("Editing"), TX.tr_later("Edits with no out"), TX.tr_later("A Splice-in or Overwrite with no out marked, on the source or on the record with an in: "
                "refused, or the source cut in from its in (else its playhead) to its end."),
                "choice", keys=("shell.unmarked_edit",), default="refuse", choices=list(UNMARKED_CHOICES.items()),
                words="splice insert overwrite marks mark in out playhead three point unmarked"),
        Setting(TX.tr_later("Editing"), TX.tr_later("A super track's trim, at a cut only some of its tracks have"), TX.tr_later("A collapsed super track's cut trimmed shorter, past a cut that only some of its tracks have: "
                "the clip beyond that cut is trimmed too, on every track of the lane, or the trim stops at it."),
                "choice", keys=("timeline.super_partial_cut",), default="trim", choices=[("trim", TX.tr_later("Trim that clip too")), ("stop", TX.tr_later("Stop at it"))],
                script="SetPreference timeline.super_partial_cut", words="super track lane trim partial cut stop collapse"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Still length"), TX.tr_later("How long a picture (a still) is when it comes into a bin. Cut in, it runs as long as you trim it."),
                "number", keys=("editing.still_seconds",), default=5.0, lo=0.5, hi=600.0, step=0.5, unit=TX.tr_later(" s"),
                script="SetPreference editing.still_seconds", words="still picture photo image length duration import"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Transition"), TX.tr_later("What \\ puts at a cut."), "choice", keys=(TR.DEFAULTS,), choices=list(TR.KINDS.items()),
                get=tget["kind"], put=tput["kind"], script=f"SetPreference {TR.DEFAULTS} {{\"kind\"}}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Transition alignment"), TX.tr_later("Where a new transition sits at its cut."), "choice", keys=(TR.DEFAULTS,),
                choices=list(TR.ALIGNS.items()), get=tget["align"], put=tput["align"], script=f"SetPreference {TR.DEFAULTS} {{\"align\"}}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Picture transition length"), TX.tr_later("A new picture transition's length."), "choice", keys=(TR.DEFAULTS,),
                choices=lengths(TR.PICTURE_LENGTHS), get=tget["picture"], put=tput["picture"], script=f"SetPreference {TR.DEFAULTS} {{\"picture\"}}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Sound dissolve length"), TX.tr_later("A new sound dissolve's length."), "choice", keys=(TR.DEFAULTS,),
                choices=lengths(TR.SOUND_LENGTHS), get=tget["sound"], put=tput["sound"], script=f"SetPreference {TR.DEFAULTS} {{\"sound\"}}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Sound dissolve curve"), TX.tr_later("How a sound dissolve fades."), "choice", keys=(TR.DEFAULTS,),
                choices=list(TR.CURVES.items()), get=tget["curve"], put=tput["curve"], script=f"SetPreference {TR.DEFAULTS} {{\"curve\"}}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Bin frames' gap"), TX.tr_later("The gap frames snap to when dragged in a bin's frame view."), "number",
                keys=("bin.snap_gap",), default=8, lo=0, hi=60, unit=TX.tr_later(" px")),
        Setting(TX.tr_later("Editing"), TX.tr_later("Clips' color to start with"), TX.tr_later("The color round every clip's frame in a bin (on the map and in the Color column too) until it is given one of its own: right-click a clip, Color."),
                "choice", keys=("bin.clip_colour",), default="#6a6a6a", choices=[(h, n) for n, h in CO.SWATCHES], script="SetPreference bin.clip_colour \"#rrggbb\""),
        Setting(TX.tr_later("Editing"), TX.tr_later("Bin map"), TX.tr_later("In a bin's frame view, the whole of its frames in small in a corner, the part in view marked: click or drag in it to look elsewhere. For every bin (Alt+M, or the Map button)."),
                "toggle", keys=("bin.map",), get=bmap_get["on"], put=bmap_put["on"], on_text=TX.tr_later("Shown"), script="SetPreference bin.map {\"on\"}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Bin map corner"), TX.tr_later("The corner the bin map sticks to (or drag its edge to another)."), "choice", keys=("bin.map",),
                choices=[("br", TX.tr_later("Bottom right")), ("bl", TX.tr_later("Bottom left")), ("tr", TX.tr_later("Top right")), ("tl", TX.tr_later("Top left"))],
                get=bmap_get["corner"], put=bmap_put["corner"], script="SetPreference bin.map {\"corner\"}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Bin map width"), TX.tr_later("How wide the bin map is (or drag its free corner)."), "number", keys=("bin.map",),
                lo=100, hi=600, step=10, unit=TX.tr_later(" px"), get=bmap_get["width"], put=bmap_put["width"], script="SetPreference bin.map {\"width\"}"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Compare: A and B handles"), TX.tr_later("On the Compare page, how long before and after a change its loop plays in the source monitor, A's or B's."),
                "number", keys=("compare.handles",), default=2.0, lo=0.0, hi=30.0, step=0.5, unit=TX.tr_later(" s"), words="compare merge versions loop handles"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Compare: result pre-roll"), TX.tr_later("On the Compare page, how long before a taken change the record monitor's loop of the result starts."),
                "number", keys=("compare.result_preroll",), default=2.0, lo=0.0, hi=30.0, step=0.5, unit=TX.tr_later(" s"), words="compare merge result pre-roll preroll"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Compare: result post-roll"), TX.tr_later("And how long after the taken change it plays on before going round again."),
                "number", keys=("compare.result_postroll",), default=2.0, lo=0.0, hi=30.0, step=0.5, unit=TX.tr_later(" s"), words="compare merge result post-roll postroll"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Multicam: tiles a page"), TX.tr_later("How many angles the multicam grid shows at once on the source monitor (also on the grid's bar)."),
                "choice", keys=("multicam.layout",), default=9, choices=[(1, TX.tr_later("1")), (4, TX.tr_later("4")), (9, TX.tr_later("9")), (16, TX.tr_later("16"))], words="multicam grid tiles angles layout page"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Multicam: letting go of the step keys"), TX.tr_later("Stepping through angles with Up and Down previews each; letting go of the key either keeps the angle previewed or goes back."),
                "toggle", keys=("multicam.release_keeps",), default=False, on_text=TX.tr_later("Keeps the preview"), words="multicam step preview arrow up down release"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Multicam: switching latency"), TX.tr_later("Frames a live pass's switches are moved back by, for the time between seeing and pressing (the grid's Latency… dialog measures it)."),
                "number", keys=("multicam.latency_frames",), default=0, lo=0, hi=30, unit=TX.tr_later(" frames"), words="multicam live pass latency delay reaction"),
        # Timeline
        Setting(TX.tr_later("Timeline"), TX.tr_later("Snapping"), TX.tr_later("Moves, trims, drops and the playhead stop on cuts, marks and the playhead when near them."),
                "toggle", keys=("timeline.snap",), default=True, on_text=TX.tr_later("On (N turns it the other way while held)")),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Tools strip"), TX.tr_later("The timeline's tools (Arrow, Track select, Ripple, Roll, Overwrite trim, Slip, Slide, Blade, Hand, Zoom) in a strip at its left, beside the track selectors. Hidden, they are still in the Timeline menu's Tools."),
                "toggle", keys=("timeline.tools",), default=True, on_text=TX.tr_later("Shown"), words="tool toolbar arrow blade razor ripple roll slip slide hand zoom"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Linked selection"), TX.tr_later("Choosing a clip in the timeline chooses the sound or picture placed with it too, and trimming one side trims theirs. Off: just the piece clicked (Alt-click takes a piece alone either way)."),
                "toggle", keys=("timeline.linked",), default=True, on_text=TX.tr_later("On"), words="link linked sync"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Dragging"), TX.tr_later("What dragging pieces, clips from a bin or the source's picture does. Overwrite: what is under is replaced, "
                "nothing moves, a moved piece leaves a gap. Insert: room opens where it lands, on its tracks and every sync-locked one, and a moved "
                "piece's gap closes. Ctrl held while dragging does the other; the button beside Snap under the timeline shows which."), "choice",
                keys=("timeline.edit_mode",), default="overwrite", choices=[("overwrite", TX.tr_later("Overwrite")), ("insert", TX.tr_later("Insert"))],
                words="drag drop move overwrite insert splice ripple mode"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Trim shows"), TX.tr_later("What the monitors show while edit points are chosen. Both sides: the source monitor the last frame "
                "before the watched cut, the record monitor the first after it (Avid's way); the source monitor's clip comes back when you let go. "
                "This side: the record monitor the frame being trimmed, the source monitor left as it is. Off: neither changes. Also in each "
                "monitor's header while edit points are chosen."), "choice", keys=("timeline.trim_shows",), default="both",
                choices=[("both", TX.tr_later("Both sides")), ("this", TX.tr_later("This side")), ("off", TX.tr_later("Off"))], words="trim monitors two up both sides outgoing incoming A B"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Trim plays both pictures"), TX.tr_later("Trimming a roll by playing (J, K, L with both sides of a cut taken): both monitors "
                "play in step, the end before the cut on the left and the start after it on the right, and the watched side is heard. Off, only "
                "the watched side plays. The watched side is the picture the pointer was over last."), "toggle", keys=("timeline.trim_dual",),
                default=False, words="trim dual image play both pictures roll J K L outgoing incoming A B"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Trim loop: before the cut"), TX.tr_later("How long before the watched cut the trim loop starts (Space with edit points chosen, "
                "and the loop a trim from the keys plays)."), "number", keys=("timeline.trim_preroll",), default=2.0, lo=0.0, hi=60.0, step=0.5, unit=TX.tr_later(" s"),
                words="trim loop pre-roll preroll before cut"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Trim loop: after the cut"), TX.tr_later("And how long after it the loop plays on before going round again."), "number",
                keys=("timeline.trim_postroll",), default=2.0, lo=0.0, hi=60.0, step=0.5, unit=TX.tr_later(" s"), words="trim loop post-roll postroll after cut"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Snap distance"), TX.tr_later("How near something must be before it snaps."), "number",
                keys=("timeline.snap_px",), default=8, lo=2, hi=40, unit=TX.tr_later(" px")),
        Setting(TX.tr_later("Timeline"), TX.tr_later("While playing"), TX.tr_later("Scroll keeps the playhead in the middle; page jumps a screen at a time."), "choice",
                keys=("timeline.follow",), default="page", choices=[("scroll", TX.tr_later("Scroll under the playhead")), ("page", TX.tr_later("Turn the page"))]),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Source tracks with nowhere to go"), TX.tr_later("When a cut has picture or sound for which no record track is patched."),
                "choice", keys=("shell.unpatched",), default="leave_out", choices=[(k, UNPATCHED_CHOICES[k]) for k in ("ask", "add", "leave_out")]),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Auto-patching"), TX.tr_later("The source's tracks follow the record tracks chosen: patched to those whose selectors are on and "
                "that aren't locked, picture and sound each in order from the lowest, again as soon as a selector, a lock, a source track "
                "or the source's clip changes. A source track with nowhere left to go isn't cut in. A patch dragged by hand stands until then."),
                "toggle", keys=("timeline.auto_patch",), default=False, on_text=TX.tr_later("On"), words="patch patching auto source record track selector lock"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Track numbers"), TX.tr_later("When a track is deleted, the others keep their numbers, or those above it move down to close the gap."),
                "choice", keys=(A.TRACK_NUMBERS,), default="keep", choices=list(A.TRACK_NUMBER_CHOICES.items()), words="renumber gaps"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Video thumbnails"),
                TX.tr_later("Pictures in the clips on picture tracks tall enough to show them: one at each clip's head, at its head and tail, or side by side along it."),
                "choice", keys=("timeline.thumbnails",), default="off",
                choices=[("off", TX.tr_later("Off")), ("head", TX.tr_later("Head")), ("head_tail", TX.tr_later("Head and tail")), ("continuous", TX.tr_later("Continuous"))],
                words="thumbnails pictures frames filmstrip clips video track"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Keyframe values"), TX.tr_later("In the sound tracks' keyframe drawers, each level and pan keyframe's value is written beside it; click it to type "
                "a new one (-6 dB, L30). Picture keyframes are typed in the Inspector."),
                "toggle", keys=("timeline.key_values",), default=True, on_text=TX.tr_later("Shown"), words="keyframe value level pan drawer type audio sound number"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Go to edit on every track"),
                TX.tr_later("Off: Go to previous edit and Go to next edit stop at the edits of the tracks whose selectors are on. On: "
                "at every track's edits, whatever the selectors say."),
                "toggle", keys=("timeline.edits_every_track",), default=False, words="previous next edit cut track selector ignore every all go to"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Playhead past the end"),
                TX.tr_later("Off: the playhead stops at the sequence's end, and the room after the last clip is shaded. On: it can be "
                "parked in that room, to mark and cut into it; the sequence grows when something lands there."),
                "toggle", keys=("timeline.past_end",), default=False, words="playhead end sequence past beyond empty space park"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Medium and close zoom"), TX.tr_later("The medium and close zoom keys go to these."), "buttons",
                keys=("timeline.zoom_presets",), summary=zoom_summary,
                buttons=((TX.tr_later("Medium from now"), "timeline.keep_medium"), (TX.tr_later("Close from now"), "timeline.keep_close"),
                         (TX.tr_later("Reset"), lambda ctx: ctx.engine.set_preference("timeline.zoom_presets", remove=True)))),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Time bar height"), TX.tr_later("How tall the time bar is, the timecodes over the tracks (or drag its bottom edge; double-click puts it back)."),
                "number", keys=(A.RULER_HEIGHT,), default=A.USUAL_RULER, lo=A.RULER_LEAST, hi=A.RULER_MOST, unit=TX.tr_later(" px"), words="ruler timecode height tall short"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Lock the time bar's height"), TX.tr_later("The time bar's bottom edge can't be dragged, so a click near it only moves the playhead. "
                "Also in Timeline ▸ Show and on the ruler's right-click."), "toggle", keys=(A.RULER_LOCKED,), default=False, on_text=TX.tr_later("Locked"),
                words="ruler timecode height lock fixed size drag"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Source track column"), TX.tr_later("How wide the source tracks' column is, at the timeline's left (or drag its edge; double-click puts it back)."),
                "number", keys=(A.TIMELINE_COLUMNS,), get=cget["source"], put=cput["source"], lo=18, hi=400, unit=TX.tr_later(" px"), words="width selectors"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Record track column"), TX.tr_later("How wide the record tracks' column is, their boxes and names (or drag its edge; double-click puts it back)."),
                "number", keys=(A.TIMELINE_COLUMNS,), get=cget["record"], put=cput["record"], lo=30, hi=400, unit=TX.tr_later(" px"), words="width selectors header names"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Timecode along the foot"), TX.tr_later("A second timecode bar along the timeline's foot, under the last tracks in view. A click in it moves the playhead. "
                "Also in Timeline ▸ Show and on the ruler's right-click."), "toggle", keys=("timeline.bottom_ruler",), default=False, on_text=TX.tr_later("Shown"),
                words="ruler timecode bottom foot second bar tracks"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Waveforms"), TX.tr_later("Sound items show their waveforms, on tracks tall enough."), "toggle",
                keys=("timeline.waveforms",), default=True),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Word tips"), TX.tr_later("Hovering a clip that has a transcript shows what is said there: the sentence, the word under the mouse marked, and its timecode. The tip follows the mouse from word to word."),
                "toggle", keys=("timeline.word_tips",), default=True, on_text=TX.tr_later("Shown"), words="transcript words sentence dialogue hover tip"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Show the cadence"), TX.tr_later("In the Transcript panel and the Edit list, the space between words grows with the pause between them, "
                "and a pause of 0.4 s or more shows its length. Off: plain, evenly spaced text (the Transcript panel's Cadence button)."),
                "toggle", keys=(W.CADENCE,), default=True, on_text=TX.tr_later("Shown"), words="transcript cadence pauses spacing rhythm readability"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Auto mark in the Transcript panel"), TX.tr_later("Choosing words in the Transcript panel marks in and out round them at once, in the clip or "
                "sequence they are in, so its Insert, Overwrite, Lift and Delete are a click away (its Auto mark tick box)."),
                "toggle", keys=(W.AUTO_MARK,), default=False, on_text=TX.tr_later("On"), words="transcript auto mark in out words choose edit"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Search every clip"), TX.tr_later("The Transcript panel's search box finds its words in every clip of the project too, from this machine's index of "
                "transcripts, listed above the words: choosing one loads its clip marked round them. The Transcript panel's Every clip button."),
                "toggle", keys=(W.EVERY_CLIP,), default=False, on_text=TX.tr_later("On"), words="transcript search find every all clips takes line index"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Name speakers from the script"), TX.tr_later("As a take is lined up with its scene, the words of each line it says are named as spoken by "
                "that line's character, and a voice not named yet takes the character most of its lines belong to. What you say by hand is "
                "never changed. Off, only the Transcript panel's Name speakers from the script does it."),
                "toggle", keys=("transcript.speakers_from_script",), default=True, on_text=TX.tr_later("On"), words="transcript speaker voice name character script lines diarize who speaks automatic"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Nearly as written"), TX.tr_later("On the Page, a speech a take says with at least this share of its words as written (words it "
                "added counting against it) shows as nearly as written, striped blue, rather than said differently. The Page's Nearly field."),
                "number", keys=("page.nearly",), default=80, lo=50, hi=100, step=5, unit=TX.tr_later("%"), words="page script takes lined up grade nearly match tight loose"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Thumbnails over the Page's takes"), TX.tr_later("In the Page's grid, a picture over each setup's columns, to tell the angles apart: the take "
                "under the pointer, else the setup's first. A setup narrower than a picture is widened to it. The Page's Thumbnails switch."),
                "toggle", keys=("page.take_thumbnails",), default=False, on_text=TX.tr_later("Shown"), words="page script takes grid columns picture thumbnail angle setup"),
        Setting(TX.tr_later("Editing"), TX.tr_later("The Page's mini map"), TX.tr_later("A narrow strip at the right of the Page's grid with the whole scene at a glance: the setups across, "
                "its lines down across all its pages, a mark wherever a setup says a line and a frame round what is in view. Click or drag in it to go there. The Page's Mini map switch."),
                "toggle", keys=("page.mini_map",), default=True, on_text=TX.tr_later("Shown"), words="page script takes grid columns setup overview map coverage navigate"),
        Setting(TX.tr_later("Editing"), TX.tr_later("The Page's setups in order"), TX.tr_later("How every scene's setups run across the Page's grid: by name (1A, 1B … 2A), or by the first line each "
                "says, the earliest at the left or at the right. A scene whose setups were moved by hand keeps that order. The Page's Order setups menu."),
                "choice", keys=("page.order_setups",), default="name",
                choices=[("name", TX.tr_later("By setup name")), ("start_left", TX.tr_later("By where they start, earliest on the left")), ("start_right", TX.tr_later("By where they start, earliest on the right"))],
                words="page script takes grid columns setup order sort start earliest first line arrange"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Hide the Page's setups with no dialogue"), TX.tr_later("In the Page's grid, a setup none of whose takes says a speech on the page being read is not shown, "
                "and the setups shown follow the page as it scrolls. The button over the grid counts those hidden and shows one again. The Page's Hide without dialogue switch."),
                "toggle", keys=("page.hide_without_dialogue",), default=False, on_text=TX.tr_later("Hidden"), words="page script takes grid columns setup hide dialogue gray empty auto"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Follow on"), TX.tr_later("A clip loaded in the source monitor is searched for the words that come right after the Edit list's last row, "
                "and the first one found is chosen (the playhead stays), so the next line is ready to add. The Transcript panel's Follow on button."),
                "toggle", keys=(W.FOLLOW_ON,), default=True, on_text=TX.tr_later("On"), words="transcript edit list continuation next line take search"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Padding before words"), TX.tr_later("Frames kept before the first word when Mark in/out or Add to edit list marks round words "
                "(and where words are cut out of an edit list row). It stops at the word before if that is nearer, so no other word comes in."),
                "number", keys=(W.PAD_IN,), default=W.PADS[0], lo=0, hi=120, unit=TX.tr_later(" frames"), words="transcript pad padding pause in point handle edit list"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Local generation needs a card of at least"),
                TX.tr_later("Shots and stills are made on this machine (ComfyUI) only with this much card memory; below it, only services elsewhere are offered. "
                "16 GB leaves room for editbrain's own playback beside Wan 2.2 and SDXL; 12 GB is a tighter fit some cards manage. LTX-2.3 needs 24 GB "
                "whichever. While a shot is made here, editing waits: playback is held until it's in the Generated bin and ComfyUI has stopped."),
                "choice", keys=("gen.local_min_gb",), default=16, choices=[(16, TX.tr_later("16 GB (the default)")), (12, TX.tr_later("12 GB: a tighter fit"))],
                words="generate generation comfyui local gpu card vram memory minimum wan ltx sdxl shot still"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("This machine"),
                TX.tr_later("What this machine may make itself, from its card and memory: nothing under the floor above; Wan 2.2 and SDXL from it with 32 GB of memory; "
                "LTX-2.3 from 24 GB with 64 GB. Set up ComfyUI looks first and downloads only what you agree to."),
                "buttons", buttons=((TX.tr_later("Set up ComfyUI…"), "gen.setup"),), summary=lambda ctx: _gen_summary(ctx),
                words="generate generation comfyui local gpu card memory set up install models"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("ComfyUI"),
                TX.tr_later("The ComfyUI editbrain starts to make shots here: started when a shot is asked for and stopped as soon as it is in, so a model never sits "
                "holding the card while you cut. AI ▸ Show jobs lists what was made this session and why one failed."),
                "buttons", buttons=((TX.tr_later("Show jobs"), "gen.jobs"),), summary=lambda ctx: _comfy_summary(ctx),
                words="comfyui install pytorch running jobs"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Services elsewhere"),
                TX.tr_later("Shots made by a service instead of this machine, on your own paid account: every Higgsfield model (Seedance, Kling, Wan, MiniMax, "
                "PixVerse, Hailuo, Happy Horse: read from Higgsfield's own documentation) and fal.ai (Veo 3.1, Kling 3.0 Pro). Keep a key and its models are "
                "in the Generate panel; the price is asked of the service and said before each one. Editing goes on while a service makes one. Keys are "
                "kept only in the system keyring. Update the model list reads Higgsfield's documentation again for models added since."),
                "buttons", buttons=((TX.tr_later("Update the model list"), lambda ctx: _update_models(ctx)),), summary=lambda ctx: _services_summary(ctx),
                words="higgsfield fal runway kling veo seedance cloud service key cost api"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Higgsfield key"),
                TX.tr_later("Higgsfield's API key: a key id and its secret, entered as KEY_ID:KEY_SECRET (console.higgsfield.ai). Its account balance pays for the shots."),
                "key", vendor="higgsfield", words="higgsfield api key secret console"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("fal.ai key"),
                TX.tr_later("fal.ai's API key (fal.ai/dashboard/keys). Its account balance pays for the shots."),
                "key", vendor="fal", words="fal api key"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("ElevenLabs key"),
                TX.tr_later("ElevenLabs's API key (elevenlabs.io: Developers ▸ API keys), for Dialogue's Made by: a voice cloned and lines spoken there. "
                "Its plan's credits pay, by the character. Offered only for a voice whose speaker agreed."),
                "key", vendor="elevenlabs", words="elevenlabs eleven labs voice api key dialogue speech clone"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Ask before footage goes to a service"),
                TX.tr_later("A shot made from a frame sends that frame, a picture from your footage, to the service (Higgsfield, say), outside this machine. "
                "On, editbrain asks each time first; some productions don't allow footage to leave their machines. Words always go to the service."),
                "toggle", keys=("gen.ask_offsite",), default=True, words="privacy upload frame footage off site offsite cloud send"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Spend on services, a month, at most"),
                TX.tr_later("A shot that would take this month's spending past it isn't sent (the price is known before). Shots that fail or are refused aren't charged."),
                "choice", keys=("gen.spend_limit_usd",), default=20,
                choices=[(5, TX.tr_later("$5")), (20, TX.tr_later("$20 (the default)")), (50, TX.tr_later("$50")), (100, TX.tr_later("$100")), (250, TX.tr_later("$250")), (0, TX.tr_later("No limit"))],
                words="money cost budget limit spending dollars month services"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Automatic masks: model"),
                TX.tr_later("The model that makes an automatic mask (SAM 2.1, on this machine): Small is faster (about 11 frames a second here); Base plus is slower and "
                "closer at the edges. A mask keeps the model each run was made with."),
                "choice", keys=("segment.model",), default="small", choices=[("small", TX.tr_later("Small (faster, about 2 GB)")), ("base_plus", TX.tr_later("Base plus (closer edges, about 3 GB)"))],
                words="automatic mask auto masking segment segmentation sam sam2 roto rotoscope model"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Automatic masks: graphics memory"),
                TX.tr_later("How much of the card an automatic mask may use while it propagates. Under 6 GB the model's memory of the frames is kept in the machine's "
                "memory instead (a little slower); playback keeps the rest."),
                "choice", keys=("segment.memory_gb",), default=4, choices=[(2, TX.tr_later("Up to 2 GB")), (4, TX.tr_later("Up to 4 GB (the default)")), (8, TX.tr_later("Up to 8 GB"))],
                words="automatic mask segment sam vram gpu card memory"),
        Setting(TX.tr_later("Generative AI"), TX.tr_later("Automatic masks: installed"),
                TX.tr_later("Automatic masks run Meta's SAM 2.1 (its code and weights Apache-2.0) in an environment of its own on this machine, as the learned tracker "
                "does: PyTorch and the two models, about 3.5 GB, set up once."),
                "buttons", buttons=((TX.tr_later("Install…"), lambda ctx: _segment_install(ctx)),), summary=lambda ctx: _segment_summary(ctx),
                words="automatic mask segment sam sam2 install set up models pytorch"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Assistant model"), TX.tr_later("The model the Assistant talks to (AI ▸ Assistant): Claude's, OpenAI's, Gemini's or Grok's, "
                "each used with your own API key for that service, which the panel asks for the first time."),
                "choice", keys=("assistant.model",), default=_assistant_models(None)[0][0], choices=_assistant_models, script="SetPreference assistant.model",
                words="ai assistant claude openai gpt gemini google grok xai model service key"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Local model server"), TX.tr_later("For the Assistant's Local model service: the address of a server on this machine or your network that "
                "answers as OpenAI's Chat Completions does (Ollama, LM Studio, llama.cpp, vLLM). Empty: Ollama on this machine, http://127.0.0.1:11434. "
                "The model must be one that can call tools."),
                "text", keys=("assistant.local_address",), default="", script="SetPreference assistant.local_address",
                words="ai assistant local model ollama lm studio llama vllm server address gpu offline"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Keep AI edits at once"), TX.tr_later("An AI connected to editbrain (docs/ai-connector.md) shows each change it makes as a preview, "
                "with Keep and Drop across the timeline. On, its changes are kept at once instead, each still one undo step."),
                "toggle", keys=("ai.keep_previews",), default=False, words="ai assistant connector claude preview keep drop ask"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Padding after words"), TX.tr_later("Frames kept after the last word when Mark in/out or Add to edit list marks round words "
                "(and where words are cut out of an edit list row). It stops at the next word if that is nearer, so no other word comes in."),
                "number", keys=(W.PAD_OUT,), default=W.PADS[1], lo=0, hi=120, unit=TX.tr_later(" frames"), words="transcript pad padding pause out point handle edit list"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Show the Inspector when an effect is added"), TX.tr_later("On: adding a blur, sharpening, a vignette or a mosaic brings the "
                "Inspector's tab forward, its Effects open, to set it. Off: the tabs stay as they are."), "toggle",
                keys=("inspector.show_on_effect",), default=True, words="inspector effect blur sharpen vignette mosaic open show automatically"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Waveforms' magnify"), TX.tr_later("Every waveform drawn taller, the timeline's and the source monitor's, to see quiet sound; how it looks only, "
                "never how it sounds. Alt+= taller, Alt+- shorter, Alt+0 as loud as they are."), "number", keys=("audio.wave_zoom",),
                lo=1, hi=16, step=0.5, unit=TX.tr_later("×"), script="SetPreference audio.wave_zoom",
                get=lambda ctx: _waves().zoom_of(ctx), put=lambda ctx, v: _waves().set_wave_zoom(ctx, float(v)), words="audio sound wave height zoom magnify quiet"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Trimming past a clip marker"), TX.tr_later("A trim, slip or slide that takes a clip marker out of an item: it is only out of sight (trimmed back, it shows again), or it is removed from that use of the clip. The clip and its other uses keep it either way."),
                "choice", keys=("timeline.trim_hides_markers",), default=False, choices=[(False, TX.tr_later("Only out of sight")), (True, TX.tr_later("Removed from that use"))], words="markers trim remove"),
        Setting(TX.tr_later("Timeline"), TX.tr_later("Item colors"), TX.tr_later("Items take their track's color, or their clip's."), "choice", keys=("timeline.color_by",),
                default="track", choices=[("track", TX.tr_later("The track's")), ("clip", TX.tr_later("The clip's"))]),
        # Media and ingest
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Media locations"), TX.tr_later("Named folders media lives in on this machine. Moving media to another drive is setting its new folder here. "
                "Read-only: only read from (a camera card, another program's media drive), never written inside. editbrain makes a location itself for media used where it lies, read-only when it is on a network share."),
                "folders", engine=("media_locations",), script="SetMediaLocation name path",
                get=st(lambda s: dict(s.media_locations)), put=_put_media_location),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Proxies by media location"), TX.tr_later("For each media location: what plays from it (this machine's choice, or one of its own, "
                "say Always quarter for a NAS or cloud folder while local drives stay on Auto), and a proxy size made of everything ingested into it, "
                "so the machines that share it read only the small files. Each shows how fast it reads here: Auto measures a location the first time its clips play, "
                "and puts on proxies the originals it can't read fast enough."),
                "location_proxies", engine=("location_proxy", "location_ingest_proxy", "location_read_mb_s"), script="SetLocationProxy location mode ingest",
                get=st(lambda s: [(n, s.location_proxy.get(n, ""), s.location_ingest_proxy.get(n, ""), s.location_read_mb_s.get(n, 0.0), n in s.location_measuring)
                                  for n in sorted(s.media_locations)]),
                put=_put_location_proxies,
                words="proxy proxies nas network shared cloud slow quarter read speed measure"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Files dropped on a bin go into"), TX.tr_later("The library new media is ingested into."), "choice",
                keys=("shell.ingest_library",), default="", choices=libraries),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Files that can be cut as they are"), TX.tr_later("Some files need nothing encoded: DNxHD and DNxHR, ProRes 422 and 4444 in "
                "QuickTime, and sound already in the house format. Ask: each ingest of such files asks. Use where they are: the library points "
                "at the originals and nothing is copied. Copy as they are: each is copied into the library unchanged, for footage on a card or "
                "a drive that will go away. Files outside every media location are always copied."), "choice",
                keys=("ingest.originals",), default="ask", choices=[("ask", TX.tr_later("Ask")), ("in_place", TX.tr_later("Use where they are")), ("copy", TX.tr_later("Copy as they are"))],
                words="ingest original in place copy transcode ProRes DNx encode card drive"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Cut long-GOP files while they are copied"),
                TX.tr_later("Long-GOP files (H.264, HEVC and the like) keep most frames as changes from others, so they cost more to play and scrub than "
                "the library's copies. On: each goes into its bin at once, its pictures read from the original by the long-GOP helper while "
                "its copy is made, and plays from the copy once it is in. Off: each is copied before it can be cut. Files that are turned, "
                "interlaced or resized as they come in are always copied first."),
                "toggle", keys=(LONG_GOP,), default=False, subtitle=TX.tr_later("Phones, action cameras, mirrorless cameras"),
                summary=lambda ctx: _long_gop_summary(ctx), enabled=lambda ctx: _long_gop_state(ctx).get("available", False),
                script=f"SetPreference {LONG_GOP}", words="long-gop gop h264 h.264 hevc h265 phone action camera mirrorless helper cut at once"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Transcribe when ingesting"), TX.tr_later("Each file's speech is transcribed once it is in, for word tips, the Transcript panel and cutting by text. "
                "Off: transcribe chosen files on the Project media tab when you want them."), "toggle", keys=("ingest.transcribe",), default=True,
                script="SetPreference ingest.transcribe", words="transcript speech whisper words dialogue"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Transcription language"), TX.tr_later("The language the transcriber hears speech in. Guess: whisper works it out from each clip, "
                "which on a clip of a few seconds can be wrong and hear no words. English words are placed most exactly; other languages keep whisper's times."),
                "choice", keys=("transcribe.language",), default="en", choices=TRANSCRIBE_LANGUAGES,
                script="SetPreference transcribe.language", words="transcript transcription language whisper english speech words"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Find faces when ingesting"), TX.tr_later("Each file is read for who is in it once it is in, on this machine (two frames a second, "
                "about an eighth as long as the footage), so readings can be told on camera or off and people named once (the People panel). "
                "Off: find them for chosen files on the Project media tab, or every take from the People panel."), "toggle", keys=("faces.on_ingest",), default=True,
                words="faces people recognition who on camera off camera ingest"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Faces: files at once"), TX.tr_later("How many files are read for faces at the same time. Each keeps about 12 of the "
                "processor's cores busy and reads from where the media is; none is started while playing. The default comes from this "
                "machine's cores (6 at most: more were no faster on a NAS)."), "number", keys=("faces.workers",),
                get=_faces_workers, lo=1, hi=16, unit=TX.tr_later("files"), words="faces people workers threads parallel at once speed"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Where ingest puts media"), TX.tr_later("The storage table: media locations in the order ingest fills them, each keeping this much free on its drive. When one has no room, the project's library gets a new part on the next."),
                "storage", engine=("storage",), script="SetStorage destinations",
                get=lambda ctx: [(d["location"], d["keep_free_gb"], d["free_bytes"]) for d in ctx.engine.storage()],
                put=lambda ctx, rows: ctx.engine.set_storage([(n, gb) for n, gb, *_ in rows])),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Local cache size"), TX.tr_later("Waveforms, thumbnails and transcripts read from shared storage (a NAS, a network share, LucidLink) are copied "
                "to this machine and read from the copy until the file changes. Past this size, the copies used least lately go first."),
                "number", keys=("media.cache_gb",), default=20, lo=1, hi=4096, unit=TX.tr_later("GB"), script="SetPreference media.cache_gb",
                words="cache local nas network shared storage space waveform thumbnail transcript"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("This machine's name"), TX.tr_later("Library parts this machine makes are named by it: <project>_<id>_<name>. Parts made before keep theirs."),
                "text", script="SetMachineName name", get=st(lambda s: s.machine), put=lambda ctx, v: ctx.engine.set_machine_name(v)),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Transcriber"),
                lambda: TX.tr("Whisper, which hears the words of what is ingested, in its own Python environment: editbrain installs it in its data folder "
                              "({folder}, about 6 GB, and whisper's model on first use), or gives you the command to run yourself.",
                              folder=os.path.join(runtime.data_home(), "editbrain").replace(os.path.expanduser("~"), "~", 1)),
                "buttons", buttons=((TX.tr_later("Set it up"), lambda ctx: _transcriber_setup(ctx)), (TX.tr_later("Show the command"), lambda ctx: _transcriber_command(ctx)),
                                    (TX.tr_later("Open the folder"), lambda ctx: _transcriber_open(ctx))),
                summary=lambda ctx: _transcriber_summary(ctx), words="transcribe transcription whisper install setup words speech"),
        Setting(TX.tr_later("Media and ingest"), TX.tr_later("Transcription tools"), TX.tr_later("The tools folder the transcriber runs from (whisper in its venv). Empty: $EDITBRAIN_TOOLS, else tools in the test-media location."),
                "folder", keys=("transcribe.tools",), default="", script="SetPreference transcribe.tools", words="transcript whisper venv python"),
        # Playback
        Setting(TX.tr_later("Playback"), TX.tr_later("Full-screen playback on"), TX.tr_later("The screen full-screen playback (Ctrl+`) plays on, so the picture can play on one screen "
                "while you edit on the other. A screen chosen that isn't plugged in: the one editbrain's window is on. Also on its right-click."),
                "choice", keys=("shell.screening_screen",), default="", script="shell.screening_screen name",
                choices=lambda ctx: __import__("editbrain_shell.screening", fromlist=["screen_choices"]).screen_choices(),
                words="second screen monitor display external fullscreen client screening"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Timecode in full-screen playback"), TX.tr_later("The timecode under the picture in full-screen playback (Ctrl+`); right-click there turns it too."),
                "toggle", keys=("shell.screening_timecode",), default=True, script="shell.screening_timecode shown"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Play state in full-screen playback"), TX.tr_later("How the picture plays (▶ 1×, ◀ 2×, ❚❚ still) beside the timecode in full-screen playback."),
                "toggle", keys=("shell.screening_play_state",), default=True, script="shell.screening_play_state shown"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Proxies"), TX.tr_later("Auto plays proxies where originals would take more than this machine has; originals once parked. "
                "Always half, quarter or eighth plays that size, parked too, and where it isn't made the original shows and the monitor says \"No Proxy\". Play ▸ Proxies ▸ Make missing proxies makes them."),
                "choice", engine=("proxy_mode",), script="SetProxy mode save_as_default",
                choices=[("auto", TX.tr_later("Auto")), ("proxies", TX.tr_later("Proxies where made")), ("half", TX.tr_later("Always half size")), ("quarter", TX.tr_later("Always quarter size")),
                         ("eighth", TX.tr_later("Always eighth size")), ("originals", TX.tr_later("Originals"))],
                get=st(lambda s: "originals" if s.proxy in ("off", "originals") else s.proxy.removesuffix("-lb")),
                put=lambda ctx, v: ctx.engine.set_proxy(mode=v, save_as_default=True)),
        Setting(TX.tr_later("Playback"), TX.tr_later("Background rendering"), TX.tr_later("Stretches of the record sequence that may or will drop frames (yellow and red on the render bar, or "
                "where frames dropped when it played) rendered by themselves once you stop, nearest the playhead first, behind any render you ask for. "
                "Playing holds it; an edit takes back what it made stale. Also on the ruler's right-click, Render."),
                "toggle", keys=("renders.background",), default=True, script="renders.background on",
                words="render renders bar yellow red preview cache precompute background"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Render bar"), TX.tr_later("The bar along the timeline ruler's foot: green rendered, yellow may drop frames, red will. Renders still play with it hidden. "
                "Also on the ruler's right-click, Render."), "toggle", keys=("timeline.render_bar",), default=True, script="timeline.render_bar shown",
                words="render bar green yellow red timeline ruler"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Background rendering starts after"), TX.tr_later("How long the picture must be still, and the cut unchanged, before background rendering starts."),
                "number", keys=("renders.background_delay",), default=3.0, lo=0, hi=60, step=0.5, unit=TX.tr_later(" s"), script="renders.background_delay seconds",
                words="render renders background delay wait"),
        # Render cache
        Setting(TX.tr_later("Render cache"), TX.tr_later("Render cache"), TX.tr_later("Timeline renders kept in the project's library. Each sequence claims the renders its cut uses; those no cut "
                "claims go at the next clean-up (while you are stopped, when a project opens, or by hand)."), "buttons",
                buttons=((TX.tr_later("Show the cache…"), "renders.cache"), (TX.tr_later("Delete unused renders"), "renders.delete_unused")),
                summary=lambda ctx: __import__("editbrain_shell.renders_cache", fromlist=["summary"]).summary(ctx),
                words="render renders cache delete unused disk space claim"),
        Setting(TX.tr_later("Render cache"), TX.tr_later("Cache size cap"), TX.tr_later("The most of its drive the render cache keeps: over it, recent renders go oldest first (claimed ones never)."),
                "number", keys=("renders.cap_pct",), default=10.0, lo=1, hi=90, step=1, unit=TX.tr_later(" % of the drive"), script="renders.cap_pct percent"),
        Setting(TX.tr_later("Render cache"), TX.tr_later("Keep recent renders"), TX.tr_later("Renders only undo history or a just-changed cut needs, kept this long."),
                "number", keys=("renders.recent_days",), default=14.0, lo=0, hi=365, step=1, unit=TX.tr_later(" days"), script="renders.recent_days days"),
        Setting(TX.tr_later("Render cache"), TX.tr_later("A sequence not opened lets go after"), TX.tr_later("Its renders are no longer claimed after this long, unless it keeps them "
                "(the ruler's right-click, Render ▸ Keep this sequence's renders)."), "number", keys=("renders.lapse_days",), default=30.0, lo=1, hi=3650, step=1,
                unit=TX.tr_later(" days"), script="renders.lapse_days days"),
        Setting(TX.tr_later("Render cache"), TX.tr_later("Stop rendering below"), TX.tr_later("Rendering stops, with a warning on the render bar, while the cache's drive has less free than this."),
                "number", keys=("renders.stop_pct",), default=10.0, lo=0, hi=90, step=1, unit=TX.tr_later(" % free"), script="renders.stop_pct percent"),
        Setting(TX.tr_later("Render cache"), TX.tr_later("Ask before deleting more than"), TX.tr_later("A clean-up bigger than this asks first."), "number", keys=("renders.ask_gb",), default=50.0,
                lo=0, hi=100000, step=10, unit=TX.tr_later(" GB"), script="renders.ask_gb gigabytes"),
        # System analytics
        Setting(TX.tr_later("System analytics"), TX.tr_later("System analytics"), TX.tr_later("Where this machine's limits are: how many layers of each kind of picture in the "
                "open project play live, from each media location, and what the GPU composites. Measuring takes about half a minute; the render "
                "bar's yellow and red then follow what was measured, refined whenever playback drops frames."), "buttons",
                buttons=((TX.tr_later("Measure this machine"), "analytics.measure"), (TX.tr_later("Show the results…"), "analytics.show")),
                summary=lambda ctx: __import__("editbrain_shell.system_analytics", fromlist=["summary"]).summary(ctx),
                words="system analytics measure machine limits layers performance benchmark stress test realtime render bar decode gpu"),
        Setting(TX.tr_later("Playback"), TX.tr_later("Originals once parked after"), TX.tr_later("Auto: parked this long, originals show in place of proxies (until the engine restarts)."),
                "number", script="SetProxy rest_ms", lo=0, hi=10000, step=50, unit=TX.tr_later(" ms"),
                get=st(lambda s: max(s.proxy_rest_ms, 0)), put=lambda ctx, v: ctx.engine.set_proxy(rest_ms=int(v))),
        Setting(TX.tr_later("Playback"), TX.tr_later("Proxy making pauses while playing"), TX.tr_later("Proxies are made in the background, held still while the picture moves (until the engine restarts)."),
                "toggle", script="SetProxyMaking pause_while_playing", get=st(lambda s: s.proxy_maker.pause_while_playing),
                put=lambda ctx, v: ctx.engine.set_proxy_making(pause_while_playing=v)),
        Setting(TX.tr_later("Playback"), TX.tr_later("Proxy making threads"), TX.tr_later("FFmpeg threads making proxies (until the engine restarts)."), "number",
                script="SetProxyMaking threads", lo=1, hi=32, get=st(lambda s: s.proxy_maker.threads),
                put=lambda ctx, v: ctx.engine.set_proxy_making(threads=int(v))),
        Setting(TX.tr_later("Playback"), TX.tr_later("Fast shuttle shows proxies"), TX.tr_later("Shuttling faster than 1x in auto, the biggest proxy made shows even where it does not cover the screen."),
                "toggle", engine=("shuttle_proxies",), script="SetShuttle proxies save_as_default",
                get=st(lambda s: s.shuttle_proxies), put=lambda ctx, v: ctx.engine.set_shuttle(proxies=v, save_as_default=True)),
        Setting(TX.tr_later("Playback"), TX.tr_later("Fast shuttle caps"), TX.tr_later("At most so many pictures a second when a layer is so tall, as 2160:12, 1080:24. Empty: no caps."),
                "text", engine=("shuttle_caps",), script="SetShuttle caps save_as_default", get=caps_text, put=put_caps),
        Setting(TX.tr_later("Playback"), TX.tr_later("Display latency"), TX.tr_later("How long the screen takes to show a picture, so sound and picture meet."), "number",
                engine=("display_latency",), script="SetDisplayLatency samples save_as_default", lo=-500, hi=500, step=0.5, unit=TX.tr_later(" ms"),
                get=st(lambda s: s.display_latency / SAMPLES_PER_MS),
                put=lambda ctx, v: ctx.engine.set_display_latency(round(v * SAMPLES_PER_MS), save_as_default=True)),
        Setting(TX.tr_later("Playback"), TX.tr_later("Sync offset"), TX.tr_later("For gear downstream: positive holds the sound back, negative the picture."), "number",
                engine=("sync_offset",), script="SetSyncOffset samples save_as_default", lo=-10000, hi=10000, step=1, unit=TX.tr_later(" ms"),
                get=st(lambda s: s.sync_offset / SAMPLES_PER_MS),
                put=lambda ctx, v: ctx.engine.set_sync_offset(samples=round(v * SAMPLES_PER_MS), save_as_default=True)),
        # Sound
        Setting(TX.tr_later("Sound"), TX.tr_later("Fade at sound joins"), TX.tr_later("A crossfade this long at every join, so a cut never ticks; 0 cuts straight."), "number",
                engine=("join_fade_ms",), script="SetSoundJoins fade_ms save_as_default", lo=0, hi=100, step=0.5, unit=TX.tr_later(" ms"),
                get=st(lambda s: s.join_fade_ms), put=lambda ctx, v: ctx.engine.set_sound_joins(fade_ms=v, save_as_default=True)),
        Setting(TX.tr_later("Sound"), TX.tr_later("Sound output"), TX.tr_later("What this machine's sound device is: stereo, or 5.1 or 7.1 for a receiver over HDMI or a surround interface. A sequence's own "
                "mix is its master bus's (the Audio Mixer): a 5.1 mix on a stereo output is folded down, a stereo mix on a 5.1 output plays from the front left "
                "and right. If the device takes fewer channels, stereo is used and the engine page says why."), "choice", keys=("audio.output",), default="stereo",
                choices=[("stereo", TX.tr_later("Stereo")), ("5.1", TX.tr_later("5.1")), ("7.1", TX.tr_later("7.1"))],
                get=lambda ctx: ctx.engine.preferences("audio.output").get("audio.output") or "stereo",
                put=lambda ctx, v: ctx.engine.set_preference("audio.output", v),
                script="audio.output stereo|5.1|7.1", words="surround 5.1 7.1 hdmi receiver speakers output channels stereo"),
        Setting(TX.tr_later("Sound"), TX.tr_later("Speaker test"), TX.tr_later("Click a speaker: noise comes from that one alone, so you can tell which is which and that none are swapped. "
                "Click it again to stop. It plays over whatever is loaded in the active monitor, playing or parked, so load a clip or a sequence first."),
                "speakers", script="audio.speaker_test channel", get=lambda ctx: __import__("editbrain_shell.surround", fromlist=["output"]).output(ctx),
                words="surround 5.1 7.1 speakers test noise channel left right center lfe subwoofer swapped hdmi receiver"),
        Setting(TX.tr_later("Sound"), TX.tr_later("Automation keyframes"), TX.tr_later("How hard a mix pass from the Audio Mixer is reduced as it records: the hand's wobble smoothed and only "
                "the keyframes the move's shape needs kept, more error allowed the quieter the level. Reduce keyframes in a drawer does the same later."),
                "choice", keys=("audio.automation_reduce",), default="medium", choices=[("light", TX.tr_later("Light (closest to the move)")), ("medium", TX.tr_later("Medium")), ("heavy", TX.tr_later("Heavy (fewest keys)"))],
                words="automation mixer keyframes reduce thin fewer simplify fader write latch touch"),
        # Plugins (docs/compositing-audio-spec.md, step 10; plugins_ui.py)
        Setting(TX.tr_later("Plugins"), TX.tr_later("Plugins"), TX.tr_later("Audio plugins (CLAP, LV2 and VST3) found in the folders below, each run in a process of its own: one that "
                "crashes stops only itself. A scan looks only at plugins new or changed since the last; Scan every plugin again looks at all of them."),
                "buttons", buttons=((TX.tr_later("Scan for plugins"), "plugins.scan"), (TX.tr_later("Scan every plugin again"), "plugins.scan_all")),
                summary=lambda ctx: __import__("editbrain_shell.plugins_ui", fromlist=["summary"]).summary(ctx),
                script="ScanPlugins all", words="plugins plugin clap lv2 vst3 vst scan effects third party"),
        *[Setting(TX.tr_later("Plugins"), f"{name} folders",  # not text
                  lambda name=name, std=std, var=var: TX.tr("Folders of your own with {format} plugins, looked through as well as the standard ones "
                                                            "({standard}, and {variable} when set).", format=name, standard=std, variable=var),
                  "paths", title_as=lambda name=name: TX.tr("{format} folders", format=name), script=f"SetPluginFolders {fmt} folders",
                  get=lambda ctx, fmt=fmt: __import__("editbrain_shell.plugins_ui", fromlist=["user_folders"]).user_folders(ctx, fmt),
                  put=lambda ctx, v, fmt=fmt: (ctx.engine.set_plugin_folders(fmt, list(v)), __import__("editbrain_shell.plugins_ui", fromlist=["_read"])._read.update(v=None)),
                  words=f"plugins {fmt} folder path")
          for fmt, name, std, var in (("clap", "CLAP", "~/.clap, /usr/lib/clap", "CLAP_PATH"), ("lv2", "LV2", "~/.lv2, /usr/lib/lv2", "LV2_PATH"),
                                      ("vst3", "VST3", "~/.vst3, /usr/lib/vst3", "VST3_PATH"))],
        Setting(TX.tr_later("Plugins"), TX.tr_later("Plugins that failed"), TX.tr_later("Plugin files that crashed or wouldn't load when scanned, each with why. They aren't offered in "
                "Add insert until they scan cleanly."), "buttons", buttons=((TX.tr_later("Try them again"), "plugins.retry_failed"),),
                summary=lambda ctx: __import__("editbrain_shell.plugins_ui", fromlist=["failed_summary"]).failed_summary(ctx),
                words="plugins failed broken crashed scan"),
        Setting(TX.tr_later("Plugins"), TX.tr_later("Look for new plugins when editbrain starts"), TX.tr_later("At start, plugin files new or changed since the last scan are looked at, "
                "in the background."), "toggle", keys=("plugins.no_scan_at_start",),
                get=lambda ctx: not bool(ctx.engine.preferences("plugins.no_scan_at_start").get("plugins.no_scan_at_start")),
                put=lambda ctx, v: ctx.engine.set_preference("plugins.no_scan_at_start", not v),
                script="plugins.no_scan_at_start true|false", words="plugins scan start startup"),
        Setting(TX.tr_later("Plugins"), TX.tr_later("Look for new OpenFX plugins when editbrain starts"), TX.tr_later("At start, OpenFX picture effect plugins new or changed since the last scan are "
                "looked at, in the background (the Inspector's OpenFX section scans by hand)."), "toggle", keys=("ofx.no_scan_at_start",),
                get=lambda ctx: not bool(ctx.engine.preferences("ofx.no_scan_at_start").get("ofx.no_scan_at_start")),
                put=lambda ctx, v: ctx.engine.set_preference("ofx.no_scan_at_start", not v),
                script="ofx.no_scan_at_start true|false", words="openfx ofx plugins picture effects scan start startup"),
        # Color
        Setting(TX.tr_later("Color"), TX.tr_later("Working space"), TX.tr_later("The compositor's float format: half is exact up to 10-bit sources, full for 12-bit."), "choice",
                engine=("working_space",), script="SetWorkingSpace space save_as_default",
                choices=[("full", TX.tr_later("Full (32-bit float)")), ("half", TX.tr_later("Half (16-bit float)"))],
                get=st(lambda s: "half" if s.working_space == 1 else "full"),
                put=lambda ctx, v: ctx.engine.set_working_space(v, save_as_default=True)),
        # Output
        Setting(TX.tr_later("Output"), TX.tr_later("Renders go to"), TX.tr_later("Where renders go when not given a file. Empty: ~/Movies.") if sys.platform == "darwin" else TX.tr_later("Where renders go when not given a file. Empty: ~/Videos."), "folder",
                engine=("output_folder",), script="SetOutput folder", get=st(lambda s: s.output_folder),
                put=lambda ctx, v: ctx.engine.set_output(folder=v)),
        Setting(TX.tr_later("Output"), TX.tr_later("Renders take over"), TX.tr_later("A render runs at full speed, never held while playing, rather than in the background."),
                "toggle", engine=("render_takeover",), script="SetOutput takeover", get=st(lambda s: s.render_takeover),
                put=lambda ctx, v: ctx.engine.set_output(takeover=v)),
        Setting(TX.tr_later("Output"), TX.tr_later("Send shots as"), TX.tr_later("How a shot's picture goes out to Nuke or as the plate alone, and how its result is expected back. A movie is the media's own frames, copied at once. "
                "An OpenEXR sequence is a file a frame, holding the picture's own coded values: slower to write. A shot for Fusion always goes as an OpenEXR sequence: Fusion reads no movies."),
                "choice", keys=("shots.plate",), default="movie", choices=[("movie", TX.tr_later("Movie")), ("exr", TX.tr_later("OpenEXR sequence"))],
                script="SetPreference shots.plate", words="shot plate exr openexr image sequence frames nuke fusion compositing vfx"),
        Setting(TX.tr_later("Output"), TX.tr_later("Open a shot's app after sending"), TX.tr_later("Send to Nuke and Send to Fusion open the shot's script in the app once the shot is written, "
                "where the app is on this machine. Off: the shot is written and nothing is opened."),
                "toggle", keys=("shots.open_after",), default=True, script="SetPreference shots.open_after",
                words="shot send nuke fusion open launch start app script automatically after compositing"),
        Setting(TX.tr_later("Output"), TX.tr_later("Nuke"), TX.tr_later("Where Nuke's program is, whole, to open a shot version's script in it. Empty: found where its installer puts it."),
                "text", keys=("shots.nuke",), default="", script="SetPreference shots.nuke", words="nuke program path shot script open compositing"),
        Setting(TX.tr_later("Output"), TX.tr_later("Fusion"), TX.tr_later("Where Fusion Studio's program is, whole, to open a shot version's composition in it. Empty: found where its installer puts it."),
                "text", keys=("shots.fusion",), default="", script="SetPreference shots.fusion", words="fusion studio program path shot composition comp open compositing"),
        Setting(TX.tr_later("Output"), TX.tr_later("Render presets"), TX.tr_later("Presets of your own are made and removed in the Output panel."), "buttons",
                script="SetRenderPreset", buttons=((TX.tr_later("Output panel…"), "output.window"),)),
        # Keyboard
        Setting(TX.tr_later("Keyboard"), TX.tr_later("Keymap"), TX.tr_later("Which key does what: change keys on the Keyboard panel; keep keymaps by name."), "buttons",
                keys=("shell.keymap", "shell.keymaps"), script="SetPreference shell.keymap",
                buttons=((TX.tr_later("Keymap editor…"), "shell.keyboard"), (TX.tr_later("Save keymap as…"), "shell.save_keymap_as"), (TX.tr_later("Put every key back"), "shell.default_keymap"))),
        Setting(TX.tr_later("Keyboard"), TX.tr_later("Starting keys"), TX.tr_later("The keys to start from: Avid's, or Premiere's or Resolve's as near as editbrain's commands allow. "
                "Keys you have changed are kept first as a named keymap."), "buttons", script="SetPreference shell.keymap",
                summary=lambda ctx: _keys_summary(ctx),
                buttons=((TX.tr_later("Avid-style"), "shell.keys_avid"), (TX.tr_later("Premiere-style"), "shell.keys_premiere"), (TX.tr_later("Resolve-style"), "shell.keys_resolve")),
                words="avid premiere resolve davinci preset default keyboard shortcuts layout"),
        Setting(TX.tr_later("Keyboard"), TX.tr_later("Keys in a file"), TX.tr_later("The keys alone in a small file, to take to another machine or give to someone: the preset, your changes "
                "and your saved keymaps. (Export… at the foot of this window carries the keys with every other setting.)"), "buttons",
                buttons=((TX.tr_later("Export keys…"), "shell.export_keymap"), (TX.tr_later("Import keys…"), "shell.import_keymap")),
                words="keyboard shortcuts export import file share backup"),
        # Appearance and scale
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Interface size"), TX.tr_later("The whole interface bigger: text, controls, track heights, icons and the pointer. The shell starts again at the new size; the monitors' pictures stay at the screen's own pixels."),
                "choice", keys=("shell.scale",), default=100, get=interface_size, choices=[(s, f"{s}%") for s in SCALES], words="scale dpi zoom 4k"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Warn about a scaled desktop"), TX.tr_later("At start, if the desktop is scaled to a fractional size (150%), say so: it slows the monitors. Keep the desktop at 100% and use Interface size instead."),
                "toggle", keys=(A.WARN_SCALED,), default=True, on_text=TX.tr_later("Warn"), words="fractional scaling 150% hidpi"),
        Setting(TX.tr_later("Interface colors"), TX.tr_later("Colors"), TX.tr_later("Every color of the interface: click a swatch to pick it (the interface follows as you pick; Cancel puts it back). Your changes are kept in a theme of your own; the picker's custom colors are kept too."),
                "colours", keys=(CO.CUSTOM_COLOURS,), script="SetPreference shell.theme (a theme's name, or a theme object of colors)",
                words="colour colours theme level pan waveform rubber band swatch"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Bins' text"), TX.tr_later("The bins' text size, beside the rest."), "choice", keys=("shell.text_size",),
                choices=lambda ctx: sizes, get=text_size("bins")[0], put=text_size("bins")[1], script="SetPreference shell.text_size {\"bins\"}", words="font"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Timeline's text"), TX.tr_later("The timeline's text size: its headers, ruler and usual track heights grow with it."), "choice",
                keys=("shell.text_size",), choices=lambda ctx: sizes, get=text_size("timeline")[0], put=text_size("timeline")[1],
                script="SetPreference shell.text_size {\"timeline\"}", words="font"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Timeline's pointer"), TX.tr_later("How big the mouse pointer is over the timeline, each tool's and trim's included: "
                "small is the desktop's size, medium half as big again, large twice it."),
                "choice", keys=("timeline.pointer_size",), default="small", choices=[("small", TX.tr_later("Small")), ("medium", TX.tr_later("Medium")), ("large", TX.tr_later("Large"))],
                words="pointer cursor mouse arrow size big bigger small medium large see find"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Help's text"), TX.tr_later("Help's text size."), "choice", keys=("shell.text_size",), choices=lambda ctx: sizes,
                get=text_size("help")[0], put=text_size("help")[1], script="SetPreference shell.text_size {\"help\"}", words="font"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Theme"), TX.tr_later("The interface's colors, fonts and sizes: a file in ~/.config/editbrain/themes, used again as it is saved."),
                "choice", keys=("shell.theme",), default="dark", choices=themes, words="colours dark"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Layout"), TX.tr_later("Where the panels are: keep the one showing by name, or go back to the default."), "buttons",
                keys=("shell.layout", "shell.layouts"), script="SetPreference shell.layout",
                buttons=((TX.tr_later("Save layout as…"), "shell.save_layout_as"), (TX.tr_later("Default layout"), "shell.default_layout"))),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Default layout"), TX.tr_later("The layout Default layout goes back to: yours, made from the one showing, "
                "or the factory one (Bins, the two monitors, their buttons and the timeline)."), "buttons",
                keys=("shell.default_layout",), script="SetPreference shell.default_layout",
                buttons=((TX.tr_later("Make this my default"), "shell.make_default_layout"), (TX.tr_later("Factory layout"), "shell.factory_layout"),
                         (TX.tr_later("Forget mine"), "shell.forget_default_layout")), words="workspace reset"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Scene grouping: shots taken in"), TX.tr_later("How many shots of another scene in a row, between two parts of one "
                "scene, become part of it (the timeline's Scene grouping and Flow's scenes); 0, never. They keep a mark, and a block's "
                "right-click, Keep the shots taken in as their own scene, undoes it there."), "number", keys=("scenes.absorb",), default=3.0,
                lo=0.0, hi=9.0, step=1.0, unit=TX.tr_later(" shots"), words="scene grouping intercut cutaway borrowed"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Scene grouping: suggest joins"), TX.tr_later("Scenes side by side named alike (A20, B20) are offered for joining in a "
                "notice under the timeline. They are never joined unless you join them."), "toggle", keys=("scenes.suggest",), default=True,
                words="scene grouping join bind"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Flow: after moving a scene"), TX.tr_later("When a scene moved in the Flow shell cuts sound that ran over its "
                "edges (a split edit): ask, with a notice naming each and offering to let them run over again; only point them out; "
                "or let them run over again at once, each extended back over the cut by as much as it ran before, where its track "
                "has room."), "choice", keys=("flow.scene_sounds",), default="ask",
                choices=[("ask", TX.tr_later("Ask")), ("point", TX.tr_later("Only point them out")), ("extend", TX.tr_later("Let them run over again"))], words="split edit sound scene"),
        Setting(TX.tr_later("Editing"), TX.tr_later("Flow: room for a card between cards"), TX.tr_later("Tidying the Flow canvas leaves room between one card and the "
                "next for another card to be put there; off, a lane's width. Also Arrange ▸ Leave room for a card between cards "
                "there, which tidies the cut so at once."), "toggle", keys=("flow.roomy",), default=False, words="spacing gap scene cards tidy"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Modern's rail"), TX.tr_later("Which side of the window the Modern shell's rail is on; its tabs "
                "(Inspector, Color, Audio) go down the other side. On the side next to a second screen, the rail's drawers come out "
                "onto that screen."), "choice", keys=("modern.rail_side",), default="left", choices=[("left", TX.tr_later("Left")), ("right", TX.tr_later("Right"))],
                put=lambda ctx, v: _modern().set_rail_side(ctx, v), words="drawer tools second screen"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Modern's drawers on a second screen"), TX.tr_later("How wide a drawer of the Modern shell is when it "
                "comes out onto a second screen: its own width, the whole screen, or as wide as you left it there."), "choice",
                keys=("modern.far_size",), default="own", choices=lambda ctx: [(v, TX.tr(label)) for v, label in _modern().FAR_CHOICES], words="drawer width monitor"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Toolbars and buttons"), TX.tr_later("Which buttons are on the top and side toolbars and under the monitors, "
                "kept in each layout: customize them in the Buttons panel, or right-click a bar for its slots, size and labels."), "buttons",
                keys=("shell.layout",), script="SetPreference shell.layout",
                buttons=((TX.tr_later("Customize buttons…"), "shell.buttons"), (TX.tr_later("Top toolbar"), "shell.toolbar_top"), (TX.tr_later("Side toolbar"), "shell.toolbar_side"),
                         (TX.tr_later("Monitor buttons"), "window.monitor_buttons"), (TX.tr_later("Tool strip"), "shell.tool_strip")), words="toolbar icons button bar"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Icons"), TX.tr_later("Your own icons: a file in ~/.config/editbrain/icons named as an icon is (mark_in.svg or "
                "mark_in.png) is drawn instead of it. Delete it, or have one that can't be read, and the built-in icon is drawn again."), "buttons",
                buttons=((TX.tr_later("Icons…"), "shell.icons"), (TX.tr_later("Open the icons folder"), "shell.icons_folder"), (TX.tr_later("Save the built-in icons to copy"), "shell.icons_save_builtin")),
                words="icon svg png replace own button picture"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Source monitor guides"), TX.tr_later("Safe areas, a center cross, an aspect's frame and a mask outside it, over the source monitor (never in a render)."),
                "guides", engine=("guides",), keys=("shell.guides",), script="SetMonitorGuides", get=guides("source")[0], put=guides("source")[1]),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Record monitor guides"), TX.tr_later("As the source's, over the record monitor."),
                "guides", engine=("guides",), keys=("shell.guides",), script="SetMonitorGuides", get=guides("record")[0], put=guides("record")[1]),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Source monitor waveform"), TX.tr_later("The source clip's sound, a lane per track, over the bottom of the source monitor's picture, "
                "scrolling past a playhead at its middle (never in a render). Ctrl+Shift+W shows or hides it."), "toggle", engine=("waveforms",),
                script="SetMonitorWaveform on", get=lambda ctx: waveform()[0](ctx)["on"], put=lambda ctx, v: waveform()[1](ctx, on=bool(v)), words="audio sound wave"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Waveform's time across"), TX.tr_later("The time across the source monitor's waveform: Alt+] closer, Alt+[ wider."), "number",
                engine=("waveforms",), lo=0.5, hi=600, step=0.5, unit=TX.tr_later(" s"), script="SetMonitorWaveform seconds",
                get=lambda ctx: waveform()[0](ctx)["seconds"], put=lambda ctx, v: waveform()[1](ctx, seconds=float(v)), words="audio sound wave zoom"),
        Setting(TX.tr_later("Appearance and scale"), TX.tr_later("Waveform's height"), TX.tr_later("The share of the source monitor's picture the waveform's lanes take, from its bottom."), "number",
                engine=("waveforms",), lo=10, hi=60, unit=TX.tr_later(" %"), script="SetMonitorWaveform height",
                get=lambda ctx: round(waveform()[0](ctx)["height"] * 100), put=lambda ctx, v: waveform()[1](ctx, height=float(v) / 100), words="audio sound wave"),
    ]


_SETTINGS = None


def settings():
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = _sett()
    return _SETTINGS


# Preferences and engine settings that are not settings: kept state, things published
# for others to read, things measured.
# Preferences only the engine reads (the file that reads each): rows of the window too.
ENGINE_PREFERENCES = {W.PAD_IN: "crates/engine/src/edit_list.rs", W.PAD_OUT: "crates/engine/src/edit_list.rs", "media.cache_gb": "crates/engine/src/controller.rs", "slates.default": "crates/engine/src/slates.rs",
                      "transcript.speakers_from_script": "crates/engine/src/script_glue.rs",
                      "gen.spend_limit_usd": "crates/engine/src/generate.rs", "gen.spent": "crates/engine/src/generate.rs", "gen.ask_offsite": "crates/engine/src/generate.rs",
                      "gen.took": "crates/engine/src/generate.rs",
                      "editing.still_seconds": "crates/engine/src/controller.rs", "media.long_gop_helper": "crates/engine/src/lghelper.rs",
                      "renders.background": "crates/engine/src/renders_glue.rs", "renders.background_delay": "crates/engine/src/renders_glue.rs",
                      "renders.cap_pct": "crates/engine/src/renders_glue.rs", "renders.recent_days": "crates/engine/src/renders_glue.rs",
                      "renders.lapse_days": "crates/engine/src/renders_glue.rs", "renders.stop_pct": "crates/engine/src/renders_glue.rs",
                      "renders.ask_gb": "crates/engine/src/renders_glue.rs", "transcribe.language": "crates/engine/src/controller.rs",
                      "shots.plate": "crates/engine/src/shots_glue.rs",
                      "faces.on_ingest": "crates/engine/src/faces.rs", "faces.workers": "crates/engine/src/faces.rs", "faces.waiting": "crates/engine/src/faces.rs",
                      "shell.unmarked_edit": "crates/engine/src/marks_edit.rs", "shell.unpatched": "crates/engine/src/marks_edit.rs",
                      "shell.match_first_clip": "crates/engine/src/marks_edit.rs", "transitions.defaults": "crates/engine/src/marks_edit.rs",
                      "speed.freeze_hold": "crates/engine/src/marks_edit.rs", "speed.freeze_how": "crates/engine/src/marks_edit.rs",
                      "audio.automation_reduce": "crates/engine/src/automation.rs",
                      "scenes.absorb": "crates/engine/src/scenes.rs", "flow.scene_sounds": "crates/engine/src/scenes_glue.rs",
                      "timeline.super_partial_cut": "crates/engine/src/super_tracks.rs"}
NOT_SETTINGS = {
    "shell.version_seen": "kept: the version this machine last started, so what changed is shown once after an update (whats_new.py)",  # not text
    "shell.update_told": "kept: the newest release already asked about at a start, so a start asks about each release once (updates.py)",  # not text
    "flow.map": "Flow's canvas map: shown or not (its Map, Alt+M), its corner and width as dragged (shells/flow/map.py)",  # not text
    "shell.face_layouts": "kept: each face of the shell's layout as last left, brought back when switched to (shells/)",  # not text
    "modern.drawer_sizes": "kept: each Modern drawer's width as last dragged, opened at it again (shells/modern/)",  # not text
    "modern.far_sizes": "kept: each Modern drawer's width on a second screen as last left there, for As wide as it was last there (shells/modern/)",  # not text
    "paper.cut_view": "kept: Paper's cut page as last shown, As said or Against the script (shells/paper/cut_page.py)",  # not text
    "paper.source_view": "kept: Paper's source page's view as last shown (shells/paper/source_page.py)",  # not text
    "timeline.scene_grouping": "kept: whether the timeline's Scene grouping is on, its header's switch as last left (timeline_scenes.py)",  # not text
    "timeline.scene_size": "kept: Scene grouping's blocks by length or the same size, its header's choice as last left (timeline_scenes.py)",  # not text
    "modern.menu_bar": "kept: whether Modern's menu bar is pinned showing, the first entry of its Menus button (shells/modern/)",  # not text
    "avid.convert": "kept: the Convert window's project, media folders, folder and choices as last used, offered again (avid_convert.py)",  # not text
    "paint.brush": "kept: the paint brush as last set (size, hardness, opacity, spacing, color), offered again (painting.py)",  # not text
    "speed.freeze_hold": "kept: the length the Freeze frame box last held for, offered again",  # not text
    "speed.freeze_how": "kept: whether the Freeze frame box last cut in over what follows or spliced in, offered again",  # not text
    "faces.waiting": "kept by the engine: the files still to read for faces, carried on after a restart",  # not text
    "inspector.sections": "kept: which of the Inspector's sections are open, as last left (kinds/inspector.py)",  # not text
    "performances.head": "the Performances panel's Handles (head), kept as it was left",  # not text
    "performances.tail": "the Performances panel's Handles (tail), kept as it was left",  # not text
    "performances.pre_roll": "the Performances panel's Hear (before): seconds of pre-roll when a reading is heard, kept as it was left",  # not text
    "performances.post_roll": "the Performances panel's Hear (after): seconds of post-roll, kept as it was left",  # not text
    "spelling.words": "the words added to the spelling list from a script box's right-click, kept",  # not text
    "shell.keys": "published: the keys in use, for anyone reading",  # not text
    "shell.actions": "published: every action, for the keymap editor and scripts",  # not text
    "shell.theme_values": "published: every theme value, for theme editors",  # not text
    "shell.help": "kept: Help has been opened",  # not text
    "ingest.recent_folders": "kept: folders ingested from lately, down the ingest chooser's side",  # not text
    "ingest.bookmarks": "kept: folders the user dragged onto the ingest chooser's side",  # not text
    "ai.connected": "published: the AI connections, for the status bar",  # not text
    "ai.preview": "handed over: the AI's preview showing, for the Keep/Drop bar",  # not text
    "ai.consent": "handed over: an AI's question to the person, for the Allow/Refuse banner (ai_consent.py)",  # not text
    "gen.making": "handed over: a shot being made on this machine, set by the engine's Generate, for the bar and editing's waiting (generating.py)",  # not text
    "gen.spent": "kept: what services elsewhere cost this month, against the limit (the engine's Generate and FixLine)",  # not text
    "gen.took": "kept: how long each model took here lately, for \"about how long\" (the engine's Generate)",  # not text
    "ai.interface_change": "handed over: the AI's interface change waiting to be kept or put back, for the Assistant's card",  # not text
    "shell.colour_layout": "kept: the layout to go back to from the Color layout",  # not text
    "shell.compare_layout": "kept: the layout to go back to from the Compare page",  # not text
    "shell.output": "kept: what was last rendered with, offered again",  # not text
    "shell.export_frames": "kept: the format, folder and size frames were last exported with, offered again",  # not text
    "shell.new_sequence": "kept: the format a sequence was last made in, offered again",  # not text
    "found.view": "kept: a search's results shown as a list or as frames (the results panel's header)",  # not text
    "characters.search": "kept: the Characters panel's search as last asked (scene, shots, seen or speaking, together or any, reframes)",  # not text
    "timeline.views": "kept: the saved timeline views, each track's height and color by its kind and number (Timeline ▸ Show)",  # not text
    "characters.everyone": "kept: whether the Characters panel lists those marked Not a character (its ⋯ menu)",  # not text
    "characters.fewer_takes": "kept: the number of takes last typed for the Characters panel's Mark those in fewer than so many takes",  # not text
    "performances.scope": "kept: where the Performances panel looked last (this setup, this scene, the whole project)",  # not text
    "performances.close": "kept: whether the Performances panel finds close readings too, as last left",  # not text
    "performances.what": "kept: picture and sound, picture or sound, as the Performances panel last cut in",  # not text
    "performances.shots": "kept: the kinds of shot the Performances panel last showed readings in",  # not text
    "performances.who": "kept: the character the Performances panel last showed readings with",  # not text
    "performances.camera": "kept: on camera, off camera or both, as the Performances panel last showed",  # not text
    "shell.captions": "kept: the standard, speaker, language and format the captions Make and Export boxes last used, offered again",  # not text
}
NOT_ENGINE_SETTINGS = {
    "keys": "the engine's own window's keys; the shell's are the keymap",  # not text
    "decode_us": "measured on this machine",  # not text
    "copy_mb_s": "measured on this machine",  # not text
    "other_machine": "what System analytics says when the figures came from another machine",  # not text
    "never_save": "the library worker's own engine: set when it starts, never written or shown",  # not text
}


def covered():
    """The preferences and engine settings the rows reach."""
    keys = {k for s in settings() for k in s.keys}
    engine = {k for s in settings() for k in s.engine}
    return keys, engine


# The window.

def dim(label, win):
    """A label in the theme's dim text."""
    pal = label.palette()
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, win.shell.theme.color("text_dim"))
    label.setPalette(pal)


class Row(QtWidgets.QWidget):
    """One setting: its title and help on the left, its control on the right."""

    def __init__(self, win, s):
        super().__init__()
        self.win, self.s = win, s
        self.error = None  # why its value could not be read, if it could not
        self.setting = False  # a change being made from here, not to be echoed back
        # The colors take the whole width, under their title.
        lay = QtWidgets.QVBoxLayout(self) if s.control in ("colours", "key") else QtWidgets.QHBoxLayout(self)
        self.lay = lay
        self.side_by_side = s.control not in ("colours", "key")  # else always one under the other
        lay.setContentsMargins(0, 6, 0, 6)
        left = QtWidgets.QVBoxLayout()
        title = QtWidgets.QLabel(s.title_shown())
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        help_ = QtWidgets.QLabel(s.help_shown())
        help_.setWordWrap(True)
        dim(help_, win)
        left.addWidget(title)
        if s.subtitle:
            sub = QtWidgets.QLabel(TX.tr(s.subtitle))
            sub.setWordWrap(True)
            left.addWidget(sub)
        left.addWidget(help_)
        # The state of what it turns on, under its help (a buttons row has it beside them).
        self.state_line = None
        if s.summary and s.control != "buttons":
            self.state_line = QtWidgets.QLabel()
            self.state_line.setWordWrap(True)
            dim(self.state_line, win)
            left.addWidget(self.state_line)
        lay.addLayout(left, 3)
        self.box = QtWidgets.QWidget()
        self.box_lay = QtWidgets.QHBoxLayout(self.box)
        self.box_lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.box, 2)
        script = s.script or " ".join(f"SetPreference {k}" for k in s.keys[:1])
        self.setToolTip(TX.tr("Scripts: {command}", command=script) if script else "")
        self.make()
        for cb in self.findChildren(QtWidgets.QComboBox):  # as wide as there is room, not as their longest choice
            cb.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(10)

    def ctx(self):
        return self.win.ctx()

    NARROW = 560  # under this width, a row's control goes under its title and help

    def resizeEvent(self, e):
        if self.side_by_side:
            want = QtWidgets.QBoxLayout.Direction.LeftToRight if e.size().width() >= self.NARROW else QtWidgets.QBoxLayout.Direction.TopToBottom
            if self.lay.direction() != want:
                self.lay.setDirection(want)
        super().resizeEvent(e)

    def test_speaker(self, role):
        """The speaker test from the speaker clicked (again: stopped)."""
        from . import actions as A
        A.run(self.ctx(), {"action": "audio.speaker_test", "args": {"channel": role}})
        self.w.show_place(self.s.value(self.ctx()), testing=getattr(self.win.shell, "speaker_testing", ""))

    def apply(self, v):
        """Change the setting; a problem is said, and the control shows what holds."""
        self.setting = True
        try:
            self.s.set(self.ctx(), v)
        except Exception as e:  # noqa: BLE001
            self.win.shell.say(TX.tr("{setting}: {problem}", setting=self.s.title_shown(), problem=e))
        finally:
            self.setting = False
        self.refresh()

    def make(self):
        s, lay = self.s, self.box_lay
        c = s.control
        if c == "toggle":
            self.w = QtWidgets.QCheckBox(TX.tr(s.on_text))
            self.w.toggled.connect(lambda on: self.setting or self.apply(on))
        elif c == "choice":
            self.w = QtWidgets.QComboBox()
            self.w.activated.connect(lambda i: self.apply(self.w.itemData(i)))
        elif c == "number":
            self.w = QtWidgets.QDoubleSpinBox() if s.step != int(s.step) else QtWidgets.QSpinBox()
            self.w.setRange(s.lo, s.hi)
            self.w.setSingleStep(s.step)
            self.w.setSuffix(TX.tr(s.unit) if s.unit.strip() else s.unit)
            self.w.setKeyboardTracking(False)  # typed: once Enter or focus leaves
            self.w.valueChanged.connect(lambda v: self.setting or self.apply(v))
        elif c in ("text", "folder"):
            self.w = QtWidgets.QLineEdit()
            self.w.editingFinished.connect(lambda: self.w.isModified() and self.apply(self.w.text().strip()))
            if c == "folder":
                b = QtWidgets.QPushButton(TX.tr("Choose…"))
                b.clicked.connect(self.choose_folder)
                lay.addWidget(self.w, 1)
                self.w2 = b
        elif c in ("folders", "paths", "storage", "location_proxies"):
            self.w = QtWidgets.QWidget()
            QtWidgets.QVBoxLayout(self.w).setContentsMargins(0, 0, 0, 0)
        elif c == "speakers":
            from . import surround as SR
            self.w = SR.Speakers(self.ctx(), on_click=self.test_speaker)
            self.w.setMaximumWidth(int(self.win.shell.theme.size("control_h")) * 13)
        elif c == "guides":
            from . import titles as TI  # noqa: F401
            self.w = QtWidgets.QWidget()
            g = QtWidgets.QHBoxLayout(self.w)
            g.setContentsMargins(0, 0, 0, 0)
            self.parts = {}
            for part, opts in (("safe", [("", TX.tr("No safe areas")), ("93/90", "93/90"), ("90/80", "90/80")]),
                               ("aspect", [("", TX.tr("No frame"))] + [(a, a) for a in ("2.39", "1.85", "4:3", "9:16", "4:5", "1:1")]),
                               ("mask", [("", TX.tr("No mask")), ("dim", TX.tr("Dim outside")), ("solid", TX.tr("Solid outside"))])):
                cb = QtWidgets.QComboBox()
                for v, label in opts:
                    cb.addItem(label, v)
                cb.activated.connect(lambda i, part=part, cb=cb: self.apply({**self.s.value(self.ctx()), part: cb.itemData(i)}))
                g.addWidget(cb)
                self.parts[part] = cb
            centre = QtWidgets.QCheckBox(TX.tr("Center"))
            centre.toggled.connect(lambda on: self.setting or self.apply({**self.s.value(self.ctx()), "centre": on}))
            g.addWidget(centre)
            self.parts["centre"] = centre
        elif c == "colours":
            self.w = CO.Editor(self.win.shell)
        elif c == "key":
            from .gen_setup import KeyRow
            self.w = KeyRow(self.win.shell, s.vendor)
        elif c == "buttons":
            self.w = QtWidgets.QWidget()
            g = QtWidgets.QHBoxLayout(self.w)
            g.setContentsMargins(0, 0, 0, 0)
            self.summary = QtWidgets.QLabel()
            self.summary.setWordWrap(True)
            dim(self.summary, self.win)
            if s.summary:
                g.addWidget(self.summary)
            for label, what in s.buttons:
                b = QtWidgets.QPushButton(TX.tr(label))
                b.clicked.connect(lambda _=False, what=what: self.press(what))
                g.addWidget(b)
        if c != "folder":
            lay.addWidget(self.w, 1)
        else:
            lay.addWidget(self.w2)

    def press(self, what):
        if callable(what):
            try:
                what(self.ctx())
            except Exception as e:  # noqa: BLE001
                self.win.shell.say(TX.tr("{setting}: {problem}", setting=self.s.title_shown(), problem=e))
        else:
            A.run(A.Context(self.win.shell, self.win.shell.focused_panel()), {"action": what, "args": {}})
        self.refresh()

    def choose_folder(self):
        from . import choosers as CH
        d = CH.folder(self.win.shell, self.s.title_shown(), self.w.text() or os.path.expanduser("~"), over=self)
        if d:
            self.apply(d)

    def refresh(self, ctx=None, only_changed=False):
        """Show the setting's value as it is now (with `only_changed`, only if it is not
        what is shown)."""
        s, c = self.s, self.s.control
        ctx = ctx or self.ctx()
        try:
            v = s.value(ctx)
        except Exception as e:  # noqa: BLE001
            self.error = TX.tr("{setting}: {problem}", setting=s.title_shown(), problem=e)
            self.setToolTip(self.error)
            return
        self.error = None
        if self.state_line is not None:
            self.state_line.setText(s.summary(ctx))
        if s.enabled is not None:
            self.w.setEnabled(bool(s.enabled(ctx)))
        if only_changed and v == getattr(self, "shown", object()):
            return
        self.shown = v
        self.setting = True
        try:
            if c == "key":
                self.w.show_state()
            elif c == "toggle":
                self.w.setChecked(bool(v))
            elif c == "choice":
                opts = s.options(ctx)
                if [self.w.itemData(i) for i in range(self.w.count())] != [o[0] for o in opts]:
                    self.w.clear()
                    for value, label in opts:
                        self.w.addItem(label, value)
                i = next((i for i, o in enumerate(opts) if o[0] == v), -1)
                if i < 0 and v not in (None, ""):
                    self.w.addItem(str(v), v)
                    i = self.w.count() - 1
                self.w.setCurrentIndex(i)
            elif c == "number":
                if not self.w.hasFocus():
                    self.w.setValue(v if isinstance(self.w, QtWidgets.QDoubleSpinBox) else int(round(v)))
            elif c in ("text", "folder"):
                if not self.w.hasFocus():
                    self.w.setText(str(v or ""))
                    self.w.setModified(False)
            elif c in ("folders", "paths"):
                self.fill_list(v)
            elif c == "speakers":
                self.w.show_place(v, testing=getattr(self.win.shell, "speaker_testing", ""))
            elif c == "storage":
                self.fill_storage(v)
            elif c == "location_proxies":
                self.fill_location_proxies(v)
            elif c == "guides":
                for part in ("safe", "aspect", "mask"):
                    cb = self.parts[part]
                    cb.setCurrentIndex(max(0, cb.findData(v.get(part, ""))))
                self.parts["centre"].setChecked(bool(v.get("centre")))
            elif c == "colours":
                self.w.refresh()
            elif c == "buttons" and s.summary:
                self.summary.setText(s.summary(ctx))
        finally:
            self.setting = False

    def fill_list(self, v):
        """Named folders (name -> path) or plain ones: a line each, to change or remove,
        and Add."""
        lay = self.w.layout()
        shown = getattr(self, "shown_list", None)
        if shown == v:
            return
        self.shown_list = v
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        named = self.s.control == "folders"
        items = sorted(v.items()) if named else [(None, p) for p in v]
        for name, path in items:
            line = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QtWidgets.QLabel(f"{name}: {path}" if named else path), 1)
            if self.s.title == "Media locations":
                # Only read from: media something else keeps, never written beside.
                ro = QtWidgets.QCheckBox(TX.tr("Read-only"))
                ro.setToolTip(TX.tr("Only read from: ingest never fills it, and no library, project, render or export is written inside it"))
                ro.setChecked(name in self.read_only_locations())
                ro.clicked.connect(lambda on, name=name, path=path: self.set_read_only(name, path, on))
                h.addWidget(ro)
            rm = QtWidgets.QPushButton(TX.tr("Remove"))
            rm.clicked.connect(lambda _=False, name=name, path=path: self.remove(name, path))
            h.addWidget(rm)
            lay.addWidget(line)
        add = QtWidgets.QPushButton(TX.tr("Add…"))
        add.clicked.connect(lambda _=False: self.add())  # clicked gives checked: never a name
        lay.addWidget(add, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    def fill_storage(self, rows):
        """The storage table: a line each in the order they fill (its drive's free space,
        the gigabytes kept free, up, down, remove), and a location to add."""
        lay = self.w.layout()
        if getattr(self, "shown_list", None) == rows:
            return
        self.shown_list = rows
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        table = [(n, gb) for n, gb, _free in rows]
        for i, (name, gb, free) in enumerate(rows):
            line = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QtWidgets.QLabel(TX.tr("{n}. {name} ({free} GB free)", n=i + 1, name=name, free=f"{free / 1e9:.0f}")), 1)
            keep = QtWidgets.QDoubleSpinBox()
            keep.setRange(0, 100000)
            keep.setDecimals(0)
            # translators: after a number, with the space before it: "20 GB kept"
            keep.setSuffix(TX.tr(" GB kept"))
            keep.setKeyboardTracking(False)
            keep.setValue(gb)
            keep.valueChanged.connect(lambda v, i=i: self.apply([(n, v if j == i else g) for j, (n, g) in enumerate(table)]))
            h.addWidget(keep)
            for label, step in ((TX.trc("move it", "Up"), -1), (TX.trc("move it", "Down"), 1)):
                b = QtWidgets.QPushButton(label)
                b.setEnabled(0 <= i + step < len(table))
                b.clicked.connect(lambda _=False, i=i, step=step: self.apply(self.moved(table, i, step)))
                h.addWidget(b)
            rm = QtWidgets.QPushButton(TX.tr("Remove"))
            rm.setEnabled(len(table) > 1)
            rm.clicked.connect(lambda _=False, i=i: self.apply([r for j, r in enumerate(table) if j != i]))
            h.addWidget(rm)
            lay.addWidget(line)
        others = sorted(set(self.ctx().status().media_locations) - {n for n, _ in table})
        if others:
            add = QtWidgets.QComboBox()
            add.addItem(TX.tr("Add a media location…"), None)
            for n in others:
                add.addItem(n, n)
            add.activated.connect(lambda i: add.itemData(i) and self.apply([*table, (add.itemData(i), 20.0)]))
            lay.addWidget(add, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    PLAYS = [("", TX.tr_later("This machine's choice")), ("auto", TX.tr_later("Auto")), ("proxies", TX.tr_later("Proxies where made")), ("half", TX.tr_later("Always half size")),
             ("quarter", TX.tr_later("Always quarter size")), ("eighth", TX.tr_later("Always eighth size")), ("originals", TX.tr_later("Originals"))]
    MADE = [("", TX.tr_later("No proxies at ingest")), ("half", TX.tr_later("Half made at ingest")), ("quarter", TX.tr_later("Quarter made at ingest")),
            ("eighth", TX.tr_later("Eighth made at ingest"))]

    def fill_location_proxies(self, rows):
        """A line for each media location: what plays from it, and what ingest makes."""
        lay = self.w.layout()
        if getattr(self, "shown_list", None) == rows:
            return
        self.shown_list = rows
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for name, mode, made, mb_s, measuring in rows:
            line = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            said = (TX.tr("{name} (measuring…)", name=name) if measuring else TX.tr("{name} (reads {speed} MB/s)", name=name, speed=f"{mb_s:,.0f}") if mb_s
                    else TX.tr("{name} (not measured)", name=name))
            h.addWidget(QtWidgets.QLabel(said), 1)
            m = QtWidgets.QPushButton(TX.tr("Measure"))
            m.setEnabled(not measuring)
            m.clicked.connect(lambda _=False, name=name: self.apply((name, "measure", None)))
            h.addWidget(m)
            for opts, now, field_ in ((self.PLAYS, mode.removesuffix("-lb"), "mode"), (self.MADE, made.removesuffix("-lb"), "ingest")):
                cb = QtWidgets.QComboBox()
                for v, label in opts:
                    cb.addItem(TX.tr(label), v)
                cb.setCurrentIndex(max(0, cb.findData(now)))
                cb.activated.connect(lambda i, cb=cb, name=name, field_=field_: self.apply((name, cb.itemData(i), None) if field_ == "mode" else (name, None, cb.itemData(i))))
                h.addWidget(cb)
            lay.addWidget(line)
        if not rows:
            lay.addWidget(QtWidgets.QLabel(TX.tr("No media locations yet (Media locations, above).")))

    @staticmethod
    def moved(table, i, step):
        t = list(table)
        t[i], t[i + step] = t[i + step], t[i]
        return t

    def read_only_locations(self):
        try:
            return set(self.ctx().engine.status().read_only_locations)
        except Exception:  # noqa: BLE001
            return set()

    def set_read_only(self, name, path, on):
        try:
            self.ctx().engine.set_media_location(name, path, read_only=bool(on))
        except Exception as ex:  # noqa: BLE001  (refused: said, the tick put back)
            self.win.shell.say(str(ex))
        self.shown_list = None
        self.refresh()

    def remove(self, name, path):
        if self.s.control == "folders":
            self.apply((name, ""))
        else:
            self.apply([p for p in self.s.value(self.ctx()) if p != path])

    def add(self, name=None, path=None):
        """Add a folder: asked for, or given (checks and scripts)."""
        if path is None:
            from . import choosers as CH
            path = CH.folder(self.win.shell, self.s.title_shown(), os.path.expanduser("~"), over=self)
            if not path:
                return
        if self.s.control == "folders":
            if name is None:
                name, ok = QtWidgets.QInputDialog.getText(self, self.s.title_shown(), TX.tr("Its name:"), text=os.path.basename(path.rstrip("/")))
                if not ok or not name:
                    return
            self.apply((name, path))
        else:
            self.apply([*self.s.value(self.ctx()), path])


class SettingsWindow(QtWidgets.QWidget):
    """Every setting: areas down the left, the area's settings on the right; Find
    searches them all."""

    def __init__(self, shell, embedded=False):
        # embedded: in the Settings panel (kinds/settings_panel.py), as it is shown now;
        # else a window of its own.
        super().__init__() if embedded else super().__init__(None, QtCore.Qt.WindowType.Window)
        self.shell = shell
        self.setWindowTitle(TX.tr("Settings"))
        if not embedded:
            self.resize(980, 640)
        outer = QtWidgets.QVBoxLayout(self)
        top = FlowLayout()  # wraps when the window is narrow
        heading = QtWidgets.QLabel(TX.tr("Settings"))
        f = heading.font()
        f.setPointSizeF(f.pointSizeF() * 1.4)
        f.setBold(True)
        heading.setFont(f)
        top.addWidget(heading)
        top.addStretch(1)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(TX.tr("Find a setting"))
        self.find.setClearButtonEnabled(True)
        self.find.setMinimumWidth(160)
        self.find.setMaximumWidth(320)
        self.find.textChanged.connect(self.show_matches)
        top.addWidget(self.find)
        for label, name in ((TX.tr("Export…"), "settings.export"), (TX.tr("Import…"), "settings.import")):
            b = QtWidgets.QPushButton(label)
            b.setToolTip(A.ACTIONS[name].title if name in A.ACTIONS else label)
            b.clicked.connect(lambda _=False, name=name: A.run(self.ctx(), {"action": name, "args": {}}))
            top.addWidget(b)
        outer.addLayout(top)
        body = QtWidgets.QHBoxLayout()
        self.areas = QtWidgets.QListWidget()
        self.areas.addItems([TX.tr(a) for a in AREAS])
        self.areas.setMinimumWidth(120)
        self.areas.setMaximumWidth(200)
        self.areas.currentRowChanged.connect(lambda _: self.find.text() or self.show_area())
        body.addWidget(self.areas)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        # Never sideways: the rows wrap to the width there is (a panel can be narrow).
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QtWidgets.QWidget()
        self.page = QtWidgets.QVBoxLayout(page)
        # An area's rows are made when it is first shown, the rest a little at a time
        # after (all 173 at once held the shell about a second as Settings first opened).
        self.heads, self.slots, self.made = {}, {}, {}
        for area in AREAS:
            h = QtWidgets.QLabel(TX.tr(area))
            hf = h.font()
            hf.setPointSizeF(hf.pointSizeF() * 1.2)
            hf.setBold(True)
            h.setFont(hf)
            self.heads[area] = h
            self.page.addWidget(h)
            slot = QtWidgets.QVBoxLayout()
            slot.setContentsMargins(0, 0, 0, 0)
            self.slots[area] = slot
            self.page.addLayout(slot)
        self.make(AREAS[0])
        self.making = QtCore.QTimer(self, interval=40, timeout=self.make_next)
        self.making.start()
        self.empty = QtWidgets.QLabel(TX.tr("No setting matches."))
        self.page.addWidget(self.empty)
        self.page.addStretch(1)
        self.scroll.setWidget(page)
        body.addWidget(self.scroll, 1)
        outer.addLayout(body, 1)
        foot = QtWidgets.QLabel(TX.tr("Changes apply at once. Every setting is also a command for scripts: each one's tooltip says which."))
        foot.setWordWrap(True)
        dim(foot, self)
        outer.addWidget(foot)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+F"), self, activated=self.find.setFocus)
        if not embedded:
            QtGui.QShortcut(QtGui.QKeySequence("Escape"), self, activated=self.close)  # not text
        self.areas.setCurrentRow(0)

    def ctx(self):
        return A.Context(self.shell, None)

    def make(self, area, read=False):
        """The rows of `area`, made if they are not yet (with `read`, showing their values)."""
        if area in self.made:
            return self.made[area]
        rows = self.made[area] = []
        for s in settings():
            if s.area == area:
                r = Row(self, s)
                r.hide()
                rows.append(r)
                self.slots[area].addWidget(r)
        if read:
            ctx = self.ctx()
            try:
                ctx.engine = PreferencesRead(ctx.engine)
            except Exception:  # noqa: BLE001  (the engine gone: each row says so)
                pass
            for r in rows:
                r.refresh(ctx)
        return rows

    def make_next(self):
        """One more area's rows, while the shell is free: all are there soon after opening."""
        area = next((a for a in AREAS if a not in self.made), None)
        if area is None:
            self.making.stop()
            return
        self.make(area, read=True)

    def rows_made(self):
        return [r for a in AREAS for r in self.made.get(a, ())]

    @property
    def rows(self):
        """Every row, in the areas' order (those not made yet are made now)."""
        for a in AREAS:
            self.make(a, read=True)
        return self.rows_made()

    def open(self, area=None, find=None):
        # Every row's value from one read of the preferences, not a call to the engine
        # each (119 rows took about 280 ms that way).
        # Opened as it is built (the panel's build says when, then Settings…'s own open
        # comes at once): read once.
        just_read = time.monotonic() - getattr(self, "built_at", -10.0) < 1.0
        self.built_at = -10.0  # that one open alone
        if not just_read:
            ctx = self.ctx()
            try:
                ctx.engine = PreferencesRead(ctx.engine)
            except Exception:  # noqa: BLE001  (the engine gone: each row says so)
                pass
            for r in self.rows_made():
                r.refresh(ctx)
        if find is not None:
            self.find.setText(find)
        if area in AREAS:
            self.find.clear()
            self.areas.setCurrentRow(AREAS.index(area))
        if self.isWindow():
            self.show()
            self.raise_()
            self.activateWindow()
            from editbrain_shell import hyprland
            hyprland.bring(self)  # on the workspace being worked on, not where it was first shown
        else:
            self.show()  # in its panel: shown again if it was hidden
        self.find.setFocus()

    def show_area(self):
        area = AREAS[max(self.areas.currentRow(), 0)]
        for i in range(self.areas.count()):
            self.areas.item(i).setForeground(self.palette().color(QtGui.QPalette.ColorRole.Text))
        self.make(area, read=True)
        for a, h in self.heads.items():
            h.setVisible(a == area)
        for r in self.rows_made():
            r.setVisible(r.s.area == area)
        self.empty.hide()
        self.scroll.verticalScrollBar().setValue(0)

    def show_matches(self, text):
        words = text.lower().split()
        if not words:
            return self.show_area()
        hit = set()
        for r in self.rows:
            on = all(w in r.s.text() for w in words)
            r.setVisible(on)
            if on:
                hit.add(r.s.area)
        for a, h in self.heads.items():
            h.setVisible(a in hit)
        for i, a in enumerate(AREAS):
            self.areas.item(i).setForeground(self.palette().color(QtGui.QPalette.ColorRole.Text if a in hit else QtGui.QPalette.ColorRole.PlaceholderText))
        self.empty.setVisible(not hit)

    def on_event(self, ev):
        """Follow changes made elsewhere: a preference's rows, or the engine's on status."""
        if not self.isVisible():
            return
        if ev.HasField("preference"):
            for r in self.rows_made():
                if ev.preference.key in r.s.keys and not r.setting:
                    r.refresh()
        elif ev.HasField("status"):
            ctx = self.ctx()
            ctx._status = ev.status  # one status for every row, not a query each
            for r in self.rows_made():
                if getattr(r.s.get, "from_status", False) and not r.setting:
                    r.refresh(ctx, only_changed=True)

    def closeEvent(self, e):
        self.hide()
        e.ignore()



@action("shell.settings", "Settings…")
def open_settings(ctx, area=None, find=None):
    """The Settings window: every setting in one place, by area (General, Editing,
    Timeline, Media and ingest, Playback, Sound, Color, Output, Keyboard, Appearance and
    scale), with Find, and Export… and Import… of them all in a settings file. Changes
    apply at once; each is also a command for scripts.
    area: the area to show; find: words to search for."""
    ctx.shell.show_settings(area=area, find=find)


def _gen_summary(ctx):
    """What this machine may make itself, in a line (the engine's GetGenerators)."""
    try:
        f = ctx.engine.generators()["local"]
    except Exception as e:  # noqa: BLE001
        return TX.tr("couldn't tell: {problem}", problem=e)
    card = f.get("card")
    has = TX.tr("{card}, {gb} GB", card=card["name"], gb=card["gb"]) if card else TX.tr("no NVIDIA card")
    if not f["ok"]:
        return TX.tr("{card}: makes nothing itself ({why})", card=has, why=f["why"])
    return TX.tr("{card}: makes {models}", card=has, models=", ".join(m["title"].split(":")[0] for m in f["models"]))


def _comfy_summary(ctx):
    """The ComfyUI install found, its PyTorch, whether it runs now."""
    try:
        from editbrain_gen import local as L
        from editbrain_gen.comfy import Comfy
        found = L.find()
    except Exception as e:  # noqa: BLE001
        return TX.tr("couldn't tell: {problem}", problem=e)
    if not found:
        return TX.tr("not installed: AI ▸ Set up ComfyUI…")
    running = Comfy("http://127.0.0.1:8188").alive(timeout=0.3) is not None
    try:
        torch = L.torch_version(found[0])
    except Exception:  # noqa: BLE001
        torch = None
    parts = [f"{found[0]}", *([TX.tr("PyTorch {version}", version=".".join(map(str, torch)))] if torch else []), TX.tr("running now") if running else TX.tr("stopped")]
    return " · ".join(parts)


def _services_summary(ctx):
    """Which services have a key kept, and this month's spending (the engine's GetGenerators)."""
    try:
        from editbrain_gen import services as SV
        g = ctx.engine.generators()
        keyed = [v["title"] for v in g["vendors"] if v["key_kept"]]
        lim, sp = g["limit"], g["spent"]
    except Exception as e:  # noqa: BLE001
        return TX.tr("couldn't tell: {problem}", problem=e)
    counts = {}
    for m in SV.MODELS.values():
        counts[m["vendor"]] = counts.get(m["vendor"], 0) + 1
    models = ", ".join(TX.trn("{service} {n} model", "{service} {n} models", n, service=SV.VENDORS[v].title) for v, n in counts.items())
    spent = (TX.tr("this month ${spent} of ${limit}", spent=f"{sp:.2f}", limit=f"{lim:.0f}") if lim is not None else TX.tr("this month ${spent}", spent=f"{sp:.2f}"))
    return " · ".join([TX.tr("Keys kept: {services}", services=", ".join(keyed)) if keyed else TX.tr("No key kept yet"), models, spent])


def _update_models(ctx):
    """Higgsfield's models read again from its documentation, in the background; the list
    taken up next time editbrain starts (or now, for the Generate panel's next look)."""
    import threading
    from editbrain.client import Engine
    sh = ctx.shell
    sh.say(TX.tr("Reading Higgsfield's model list…"))
    path = sh.engine.path

    def work():
        try:
            e = Engine(path)
            try:
                n = e.refresh_generate_models()["workflows"]
            finally:
                e.close()
            msg = TX.trn("Higgsfield's model list read: {n} workflow (the text-to-video ones are in the Generate panel)",
                         "Higgsfield's model list read: {n} workflows (the text-to-video ones are in the Generate panel)", n)
        except Exception as e:  # noqa: BLE001
            msg = TX.tr("Higgsfield's model list couldn't be read: {problem}", problem=e)
        _said.append(msg)
    _said = []
    t = threading.Thread(target=work, daemon=True, name="higgsfield models")
    t.start()

    def check():
        if t.is_alive():
            QtCore.QTimer.singleShot(500, check)
        elif _said:
            sh.say(_said[0])
    QtCore.QTimer.singleShot(500, check)


_tools_size = {}  # a tools folder's size, added up once (some 27,000 files): {folder: bytes}
TRANSCRIBER_ROW = "Transcriber"  # not text: the title of the row that says the size


LONG_GOP = "media.long_gop_helper"


def _long_gop_state(ctx):
    """The long-GOP helper as the engine says (GetLongGopHelper), once a refresh."""
    try:
        return ctx.engine.long_gop_helper()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "why": str(e)}


def _long_gop_summary(ctx):
    """Whether the long-GOP helper runs, could, or can't, and why."""
    h = _long_gop_state(ctx)
    if not h.get("available", False):
        return TX.tr("Not installed: {why}.", why=h.get("why") or TX.tr("editbrain-lghelper is not beside the engine"))
    if h.get("running"):
        return TX.tr("Running: editbrain-lghelper {version}, decoding on the processor.", version=h.get("version") or "")
    if h.get("on"):
        return TX.tr("Can't start: {why}", why=h.get("why"))
    return TX.tr("Ready: turned on, it starts when a long-GOP file is ingested.")


def _transcriber_summary(ctx):
    """Where the transcriber is, its size, and whether it is set up (or being)."""
    import os
    from . import transcribe_setup as TSU
    from . import words as W
    if TSU.STATE["state"] == "running":
        _tools_size.clear()
        return TX.tr("Being set up: {step}", step=TSU.STATE["step"])
    folder, why = W.transcription_tools(ctx.engine)
    if not folder:
        return TX.tr("Not set up: {why}", why=why)
    where = folder.replace(os.path.expanduser("~"), "~")
    size = _tools_size.get(folder)
    if size is None:
        # Added up on a thread, the row saying it when it is known: some 27,000 files,
        # over 100 ms of the shell standing still when Settings first opened.
        _tools_size[folder] = -1
        shell, app = ctx.shell, QtWidgets.QApplication.instance()

        def known():
            w = getattr(shell, "settings_window", None)
            for r in getattr(w, "rows", ()):
                if r.s.title == TRANSCRIBER_ROW:
                    r.refresh(only_changed=True)

        def add_up():
            size = 0
            for root, _, files in os.walk(folder):
                for f in files:
                    try:
                        size += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
            if _tools_size.get(folder) == -1:
                _tools_size[folder] = size
                if app is not None:
                    QtCore.QTimer.singleShot(0, app, known)
        import threading
        threading.Thread(target=add_up, name="tools size", daemon=True).start()
        return TX.tr("Ready: {folder}", folder=where)
    return TX.tr("Ready: {folder}", folder=where) if size < 0 else TX.tr("Ready: {folder} · {size} GB", folder=where, size=f"{size / 1e9:.1f}")


def _transcriber_setup(ctx):
    from . import transcribe_setup as TSU
    from . import words as W
    stops = TSU.blockers()
    if stops:
        ctx.shell.say(TX.tr("Transcription can't be set up here: {why}", why="; ".join(stops)))
        return
    TSU.start(ctx.shell, then=lambda: W.transcribe_ingested(ctx.engine))


def _transcriber_command(ctx):
    from . import transcribe_setup as TSU
    TSU.show_command(ctx.shell)


def _transcriber_open(ctx):
    import os
    from PySide6 import QtCore, QtGui
    from . import transcribe_setup as TSU
    from . import words as W
    folder = W.transcription_tools(ctx.engine)[0] or TSU.FOLDER
    os.makedirs(folder, exist_ok=True)
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))
