"""Copy one timeline item's settings and paste them onto others (Copy settings, Paste
settings, Paste settings…): its Transform and crop, its border and shadow, its opacity and blend,
its mask, its effects, its color correction and its sound level and pan, the groups chosen.

What is copied is the one item chosen in the timeline, else the picture under the
record monitor's playhead. Pasting goes onto every item chosen: a picture's groups onto
the picture items, the sound's onto the sound items; one undo step. Paste settings
pastes the groups chosen last (at first, all the copy has); Paste settings… asks."""

from PySide6 import QtWidgets

from editbrain import text as TX
from . import correction as C
from . import inspector as I
from .actions import action

# (key, what the dialog calls it, the kind of item it is on)
GROUPS = [("transform", "Transform and crop", "Video"), ("mask", "Mask", "Video"), ("frame", "Border and shadow", "Video"), ("effects", "Effects", "Video"),
          ("compositing", "Opacity and blend", "Video"),
          ("correction", "Color correction", "Video"), ("sound", "Sound level and pan", "Audio")]
NAMES = {k: n for k, n, _ in GROUPS}


def chosen_items(shell):
    """[(item, track kind)] chosen in the timeline showing the record monitor's sequence."""
    tl = C.timeline_panel(shell)
    if tl is None or tl.sequence != shell.monitor_states["record"].sequence or not tl.selected:
        return []
    return [(it, t["kind"]) for t in tl.tracks for it in t["items"] if it["id"] in tl.selected]


@action("inspector.copy_settings", "Copy settings")
def copy_settings(ctx):
    """Copy the settings of the one item chosen in the timeline (else the picture under
    the record monitor's playhead): its Transform and crop, mask, border and shadow,
    effects, opacity and blend and color correction, or its sound level and pan, to
    paste onto other items."""
    sh = ctx.shell
    picked = chosen_items(sh)
    if len(picked) > 1:
        # A picture and its linked sound chosen together: the picture's.
        pics = [p for p in picked if p[1] == "Video"]
        picked = pics if len(pics) == 1 else picked
    if len(picked) == 1:
        got = sh.engine.item_settings(picked[0][0]["id"])
        name = got["name"]
    elif not picked:
        p = C.place(sh)
        if p is None:
            raise RuntimeError(TX.tr("Nothing to copy: choose one item in the timeline, or park the record monitor on a picture"))
        got = sh.engine.item_settings(p["item"])
        name = p["name"]
    else:
        raise RuntimeError(TX.tr("Choose one item to copy its settings"))
    sh.copied_settings = {"name": name, "groups": got["groups"]}
    sh.say(TX.tr("Copied the settings of {name}", name=name))


def _copied(sh):
    cp = getattr(sh, "copied_settings", None)
    if not cp:
        raise RuntimeError(TX.tr("Nothing copied: Copy settings first (Ctrl+Alt+C)"))
    return cp


def _targets(sh):
    picked = chosen_items(sh)
    if picked:
        return picked
    p = C.place(sh)
    if p is None:
        raise RuntimeError(TX.tr("Nothing to paste onto: choose items in the timeline"))
    return [({"id": p["item"]}, "Video")]


def paste(sh, groups):
    """Paste the copied `groups` onto the chosen items, one undo step: the number of items
    changed and any problem said."""
    cp = _copied(sh)
    groups = [g for g in groups if g in cp["groups"]]
    got = sh.engine.paste_settings(cp["groups"], [it["id"] for it, _ in _targets(sh)], groups=groups) if groups else {"changed": 0, "notes": []}
    changed, notes = got["changed"], got["notes"]
    sh.last_paste_groups = groups
    what = ", ".join(NAMES[g].lower() for g in groups)
    sh.say(f"Pasted {what} of {cp['name']} onto {changed} item{'s' if changed != 1 else ''}" + (f" ({'; '.join(notes)})" if notes else ""))
    p = I.panel(sh)
    if p is not None:
        p.refresh()
    return changed


@action("inspector.paste_settings", "Paste settings")
def paste_settings(ctx):
    """Paste the copied settings onto the items chosen in the timeline (one undo step):
    the groups chosen last in Paste settings…, at first all the copy has."""
    sh = ctx.shell
    cp = _copied(sh)
    paste(sh, getattr(sh, "last_paste_groups", None) or list(cp["groups"]))


@action("inspector.paste_settings_choose", "Paste settings…")
def paste_settings_choose(ctx, groups=None):
    """Choose which of the copied settings to paste onto the items chosen in the
    timeline: Transform and crop, mask, border and shadow, effects, opacity and blend,
    color correction, sound level and pan. `groups` (their keys: transform, mask,
    frame, effects, compositing, correction, sound) skips asking."""
    sh = ctx.shell
    cp = _copied(sh)
    if groups is None:
        groups = ask_groups(sh, cp)
        if groups is None:
            return
    unknown = [g for g in groups if g not in NAMES]
    if unknown:
        raise RuntimeError(f"no settings {unknown}: {', '.join(NAMES)}")
    paste(sh, groups)


def ask_groups(sh, cp):
    """The groups to paste, from a box of them (a check answers through sh.answers)."""
    if sh.answers:
        return sh.answers.pop(0)
    last = getattr(sh, "last_paste_groups", None) or list(cp["groups"])
    d = QtWidgets.QDialog(QtWidgets.QApplication.activeWindow())
    d.setWindowTitle(TX.tr("Paste settings"))
    lay = QtWidgets.QVBoxLayout(d)
    n = len(_targets(sh))
    lay.addWidget(QtWidgets.QLabel(f"Paste the settings of <b>{cp['name']}</b> onto {n} item{'s' if n != 1 else ''}:"))
    boxes = {}
    for key, name, kind in GROUPS:
        b = QtWidgets.QCheckBox(name)
        b.setEnabled(key in cp["groups"])
        b.setChecked(key in cp["groups"] and key in last)
        if key not in cp["groups"]:
            b.setToolTip(f"The copy is of {'a picture' if kind == 'Audio' else 'sound'}: it has no {name.lower()}")
        boxes[key] = b
        lay.addWidget(b)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.addButton(TX.tr("Paste"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    lay.addWidget(buttons)
    if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    return [k for k, b in boxes.items() if b.isChecked()]
