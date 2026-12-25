"""Help ▸ About editbrain: who designed it, its version, and its license (the GNU GPL,
version 3 or later, with the additional terms of its section 7: ADDITIONAL-TERMS), the
license's full text in the box itself (it works with no network) and a link to it on
gnu.org. These are editbrain's Appropriate Legal Notices: a work based on editbrain must
keep the attribution here (ADDITIONAL-TERMS, term 1)."""

import os
import subprocess

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import controls as C
from . import help as H
from .actions import action

DESIGNER = "Alan Edward Bell"  # not text
COPYRIGHT = f"Copyright © 2026 {DESIGNER}"
ATTRIBUTION = f"Based on editbrain, designed by {DESIGNER}."  # not text: the license's own words, kept as written
GPL_URL = "https://www.gnu.org/licenses/gpl-3.0.html"
VERSION = "0.1.5"  # the workspace's crates' version (Cargo.toml)
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NOTICE = ("editbrain is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License "  # not text: the license's notice, as written
          "as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version, "
          "with the additional terms of its section 7 below. It is distributed in the hope that it will be useful, but WITHOUT ANY "
          "WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.")
TERMS = ["Every work containing or based on editbrain must keep this notice, and its legal notices (such as an About page) must say: "  # not text: the license's terms, as written
         f"“{ATTRIBUTION}”",
         "A modified version must be marked as changed and not presented as editbrain or as the original work.",
         "The name “editbrain” is not licensed for modified versions: a version others receive must have a name of its own."]


def license_file(name):
    """The text of LICENSE or ADDITIONAL-TERMS (beside the code, or in an installed
    package's share folder), or ""."""
    for folder in (REPO, os.path.join(os.path.dirname(os.path.dirname(REPO)), "share", "editbrain")):
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return f.read()
    return ""


def build():
    """This copy's commit, where it runs from a git checkout ("" otherwise)."""
    try:
        r = subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


class AboutBox(QtWidgets.QDialog):
    """Who made editbrain and its license: the notice, then (Show the license) the full
    text, with a link to it on gnu.org."""

    def __init__(self, shell):
        super().__init__(getattr(shell, "window", None))
        self.shell = shell
        ctx = self.ctx = C.ShellCtx(shell)
        t = ctx.theme
        self.setWindowTitle(TX.tr("About editbrain"))
        pad = int(t.size("space_5"))
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(pad, pad, pad, pad)
        v.setSpacing(int(t.size("space_3")))
        name = QtWidgets.QLabel("editbrain")
        name.setFont(t.font("heading"))
        v.addWidget(name)
        commit = build()
        self.version = QtWidgets.QLabel(TX.tr("Version {version} ({commit})", version=VERSION, commit=commit) if commit else TX.tr("Version {version}", version=VERSION))
        C.dim(self.version)
        v.addWidget(self.version)
        self.designer = QtWidgets.QLabel(TX.tr("Designed by {DESIGNER}\n{COPYRIGHT}", DESIGNER=DESIGNER, COPYRIGHT=COPYRIGHT))
        C.strong(self.designer)
        v.addWidget(self.designer)
        self.notice = QtWidgets.QLabel(NOTICE)
        self.notice.setWordWrap(True)
        v.addWidget(self.notice)
        heading = QtWidgets.QLabel(TX.tr("Additional terms (section 7)"))
        C.heading(heading, t)
        v.addWidget(heading)
        self.terms = QtWidgets.QLabel("\n".join(f"{i}. {x}" for i, x in enumerate(TERMS, 1)))
        self.terms.setWordWrap(True)
        v.addWidget(self.terms)
        self.others = QtWidgets.QLabel(TX.tr("The libraries, fonts and models editbrain uses keep their own licenses (docs/dependencies.md)."))
        self.others.setWordWrap(True)
        C.dim(self.others)
        v.addWidget(self.others)
        # The full text: the GPL, then the additional terms, as they are in the files.
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(t.font("mono"))
        full = license_file("LICENSE")
        extra = license_file("ADDITIONAL-TERMS")
        self.text.setPlainText((extra + "\n\n" + "=" * 72 + "\n\n" + full) if full else
                               TX.tr("The license's text isn't beside this copy of editbrain. It is the GNU General Public License, version 3: {link}", link=GPL_URL))
        self.text.setMinimumHeight(260)
        self.text.hide()
        v.addWidget(self.text, 1)
        row = QtWidgets.QHBoxLayout()
        self.show_text = C.Button(ctx, TX.tr("Show the license"), kind="secondary", on_click=self.toggle_text, key=False)
        H.tag(self.show_text, "help.about")
        row.addWidget(self.show_text)
        self.web = C.Button(ctx, TX.tr("GPLv3 on gnu.org"), kind="ghost", on_click=lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(GPL_URL)), key=False)
        self.web.setToolTip(GPL_URL)
        H.tag(self.web, "help.about")
        row.addWidget(self.web)
        row.addStretch(1)
        close = C.Button(ctx, TX.tr("Close"), kind="primary", on_click=self.accept, key=False)
        close.setDefault(True)
        row.addWidget(close)
        v.addLayout(row)
        self.setMinimumWidth(560)

    def toggle_text(self):
        on = not self.text.isVisible()
        self.text.setVisible(on)
        self.show_text.setText(TX.tr("Hide the license") if on else TX.tr("Show the license"))
        self.adjustSize()


@action("help.about", "About editbrain")
def help_about(ctx):
    """Who designed editbrain (Alan Edward Bell), its version, and its license: the GNU
    General Public License, version 3 or later, with additional terms (a work based on
    editbrain keeps the attribution and takes another name). Show the license gives the
    full text; GPLv3 on gnu.org opens it on the web."""
    box = getattr(ctx.shell, "about_box", None)
    if box is None or not box.isVisible():
        # Not a question, so not modal: it can stay open beside the work.
        box = AboutBox(ctx.shell)
        box.setModal(False)
        ctx.shell.about_box = box  # kept while it shows (checks find it here)
    box.show()
    box.raise_()
    box.activateWindow()
    return box
